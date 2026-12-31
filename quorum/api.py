from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from pypdf import PdfReader
from starlette.concurrency import run_in_threadpool

from . import simulate
from .llm import PROVIDERS, AgentError, Budget, HttpLLM, is_public, server_keys
from .memory import Memory, VisitorMemory
from .orchestrator import REVIEWERS, review
from .rules import Pack

ROOT = Path(__file__).parent
MAX_CHARS = 40_000
MAX_CALLS = 45
MAX_BODY = 4_000_000
MAX_PAGES = 60

PAGE = (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def _hash(tag: str) -> str:
    """CSP hash of the page's only inline <script> or <style>, so injected ones never run."""
    code = re.search(rf"<{tag}>(.*?)</{tag}>", PAGE, re.DOTALL).group(1)
    return "'sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode() + "'"


HEADERS = {
    "Content-Security-Policy": f"default-src 'none'; script-src {_hash('script')}; style-src {_hash('style')}; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Strict-Transport-Security": "max-age=63072000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

app = FastAPI(title="Quorum", docs_url=None, redoc_url=None, openapi_url=None)
memory = Memory(os.environ.get("QUORUM_DB") or ("/tmp/quorum.db" if os.environ.get("VERCEL") else "quorum.db"))


@app.middleware("http")
async def protect(request: Request, call_next):
    size = request.headers.get("content-length", "0")
    if request.method == "POST" and not (size.isdigit() and 0 < int(size) <= MAX_BODY):
        response = JSONResponse({"detail": "The request is empty or larger than 4 MB."}, 413)
    else:
        response = await call_next(request)
    response.headers.update(HEADERS)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's default answer repeats the input, which here could be a contract or an API key."""
    return JSONResponse({"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in error.errors()]}, 422)


class ReviewIn(BaseModel):
    document: str = Field(min_length=80, max_length=MAX_CHARS)
    provider: str = ""
    api_key: str = Field(default="", max_length=300, repr=False)
    votes: dict[str, tuple[int, int]] = Field(default_factory=dict, max_length=10)
    rules: list[Pack] = Field(default_factory=list, max_length=4)


Example = Literal["contract", "tender"]


class VoteIn(BaseModel):
    run: str = Field(max_length=64)
    case_id: int
    useful: bool


@app.get("/")
def index() -> HTMLResponse:
    return HTMLResponse(PAGE)


@app.get("/api/status")
def status() -> dict:
    return {"server_providers": list(server_keys()), "providers": list(PROVIDERS), "max_chars": MAX_CHARS,
            "public": is_public(),
            "track_record": {r: memory.track_record(r) for r in REVIEWERS}}


@app.get("/api/sample")
def sample(name: Example = "contract") -> dict:
    file = {"contract": "maintenance_contract.txt", "tender": "pliego_ficticio_es.txt"}[name]
    return {"document": (ROOT.parent / "samples" / file).read_text(encoding="utf-8")}


@app.get("/api/recorded")
def recorded(name: Example = "contract") -> dict:
    """A real run saved by scripts/record.py, so the agents can be seen working without a key."""
    file = {"contract": "recorded_run.json", "tender": "recorded_tender.json"}[name]
    return json.loads((ROOT.parent / "samples" / file).read_text(encoding="utf-8"))


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("The PDF is password protected.")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError(f"The PDF has more than {MAX_PAGES} pages.")
    text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if len(text) < 80:
        raise ValueError("No text found. Scanned PDFs are not supported.")
    return text


@app.post("/api/extract")
async def extract(request: Request) -> dict:
    """Text of a PDF sent as the request body. The file is read in memory and never saved."""
    data = await request.body()
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "That file is not a PDF.")
    try:
        text = await asyncio.wait_for(run_in_threadpool(_pdf_text, data), 30)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except Exception:  # noqa: BLE001 - pypdf raises many types on broken files
        raise HTTPException(422, "The PDF could not be read.") from None
    return {"document": text[:MAX_CHARS], "truncated": len(text) > MAX_CHARS}


@app.post("/api/review")
async def start_review(data: ReviewIn) -> StreamingResponse:
    keys = server_keys()
    if data.api_key.strip():
        if data.provider not in PROVIDERS:
            raise HTTPException(422, "Unknown provider")
        if not re.fullmatch(r"[\x21-\x7e]+", data.api_key.strip()):
            raise HTTPException(422, "That does not look like an API key.")
        keys = {data.provider: data.api_key.strip()}
    if not keys:
        raise HTTPException(400, "Add an API key: this server does not provide one.")

    # On a public site a shared track record could be poisoned by strangers, so each browser brings its own.
    used = VisitorMemory(data.votes) if is_public() else memory

    async def stream():
        budget = Budget(MAX_CALLS)
        async with httpx.AsyncClient(timeout=120) as client:
            try:
                async for event in review(data.document, HttpLLM(keys, budget, client), used, uuid.uuid4().hex,
                                          data.rules):
                    if event["type"] == "result":
                        event["calls"] = budget.used
                        event["tokens"] = [sum(t[i] for t in budget.tokens.values()) for i in (0, 1)]
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            except AgentError as e:
                yield json.dumps({"type": "error", "text": str(e)}) + "\n"
            except Exception as e:  # noqa: BLE001 - never show internals, and never log content
                logging.getLogger("quorum").error("review failed: %s", type(e).__name__)
                yield json.dumps({"type": "error", "text": "Something failed on our side. Try again."}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


class SimulateIn(BaseModel):
    values: dict[simulate.Name, tuple[Annotated[float, Field(ge=0, le=1e9)], simulate.Unit]] = Field(max_length=12)


@app.post("/api/simulate")
def what_if(data: SimulateIn) -> dict:
    """Recalculate with terms the reader would like to negotiate. Arithmetic only: no model, nothing stored."""
    result = simulate.simulate(dict(data.values))
    if result is None:
        raise HTTPException(422, "A fee and a duration between 1 and 600 months are needed.")
    return result


@app.post("/api/vote")
def vote(data: VoteIn) -> dict:
    if is_public():
        raise HTTPException(404, "Votes stay in your browser here.")
    if not memory.vote(data.run, data.case_id, data.useful):
        raise HTTPException(404, "Unknown finding")
    return {"ok": True}
