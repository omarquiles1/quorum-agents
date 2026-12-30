from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .llm import PROVIDERS, AgentError, Budget, HttpLLM, server_keys
from .memory import Memory
from .orchestrator import REVIEWERS, review

ROOT = Path(__file__).parent
MAX_CHARS = 40_000
MAX_CALLS = 20

app = FastAPI(title="Quorum", docs_url="/docs")
memory = Memory(os.environ.get("QUORUM_DB") or ("/tmp/quorum.db" if os.environ.get("VERCEL") else "quorum.db"))


class ReviewIn(BaseModel):
    document: str = Field(min_length=80, max_length=MAX_CHARS)
    provider: str = ""
    api_key: str = Field(default="", max_length=300, repr=False)


class VoteIn(BaseModel):
    run: str = Field(max_length=64)
    case_id: int
    useful: bool


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/status")
def status() -> dict:
    return {"server_providers": list(server_keys()), "providers": list(PROVIDERS), "max_chars": MAX_CHARS,
            "track_record": {r: memory.track_record(r) for r in REVIEWERS}}


@app.get("/api/sample")
def sample() -> dict:
    return {"document": (ROOT.parent / "samples" / "maintenance_contract.txt").read_text(encoding="utf-8")}


@app.get("/api/recorded")
def recorded() -> dict:
    """A real run saved by scripts/record.py, so the agents can be seen working without a key."""
    return json.loads((ROOT.parent / "samples" / "recorded_run.json").read_text(encoding="utf-8"))


@app.post("/api/review")
async def start_review(data: ReviewIn) -> StreamingResponse:
    keys = server_keys()
    if data.api_key.strip():
        if data.provider not in PROVIDERS:
            raise HTTPException(422, "Unknown provider")
        keys = {data.provider: data.api_key.strip()}
    if not keys:
        raise HTTPException(400, "Add an API key: this server does not provide one.")

    async def stream():
        budget = Budget(MAX_CALLS)
        async with httpx.AsyncClient(timeout=120) as client:
            try:
                async for event in review(data.document, HttpLLM(keys, budget, client), memory, uuid.uuid4().hex):
                    if event["type"] == "result":
                        event["calls"] = budget.used
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            except AgentError as e:
                yield json.dumps({"type": "error", "text": str(e)}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/vote")
def vote(data: VoteIn) -> dict:
    if not memory.vote(data.run, data.case_id, data.useful):
        raise HTTPException(404, "Unknown finding")
    return {"ok": True}
