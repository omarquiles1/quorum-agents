"""Measure Quorum against clauses that legal experts labelled as potentially unfair.

    uv run --env-file .env python -m benchmark.run --split validation --system quorum

Data: UNFAIR-ToS (Lippi et al., 2019) as distributed in LexGLUE (Chalkidis et al., 2022), CC BY 4.0. It is read from
Hugging Face and cached locally, not redistributed here. Tune on `validation`; keep `test` for the final measurement.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path

import httpx

from quorum import orchestrator
from quorum.llm import PROVIDERS, AgentError, Budget, HttpLLM, ask, server_keys
from quorum.memory import Memory
from quorum.orchestrator import GUARD, REVIEWER, REVIEWERS, _wrap, review
from quorum.schema import Findings
from quorum.tools import locate_quote

HERE = Path(__file__).parent
URL = "https://datasets-server.huggingface.co/rows"
LABELS = ["Limitation of liability", "Unilateral termination", "Unilateral change", "Content removal",
          "Contract by using", "Choice of law", "Jurisdiction", "Arbitration"]
SIZE = 60          # sentences per document
MIN_UNFAIR = 3     # skip stretches with almost nothing to find


async def sentences(client: httpx.AsyncClient, split: str, count: int) -> list[dict]:
    cache = HERE / ".cache" / f"{split}.json"
    rows = json.loads(cache.read_text()) if cache.exists() else []
    while len(rows) < count:
        r = await client.get(URL, params={"dataset": "coastalcph/lex_glue", "config": "unfair_tos", "split": split,
                                          "offset": len(rows), "length": 100})
        r.raise_for_status()
        batch = [x["row"] for x in r.json()["rows"]]
        if not batch:
            break
        rows += batch
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps(rows))
    return rows


def windows(rows: list[dict], amount: int, start: int = 0) -> list[list[dict]]:
    """Consecutive, non-overlapping stretches in file order. No cherry-picking beyond MIN_UNFAIR."""
    blocks = [rows[i:i + SIZE] for i in range(0, len(rows) - SIZE + 1, SIZE)]
    return [b for b in blocks if sum(bool(r["labels"]) for r in b) >= MIN_UNFAIR][start:start + amount]


async def single(document: str, llm: HttpLLM) -> dict:
    """Baseline: the first model reviews everything in one call, with the same instructions and no checks."""
    system = REVIEWER.format(name="general", role="the user of the service", kind="document", guard=GUARD,
                             scope="".join(REVIEWERS.values()), focus="your whole scope")
    found = (await ask(llm, 0, system, _wrap(document), Findings)).findings
    spans = [locate_quote(document, f.quote) for f in found]
    return {"flagged": [s for s in spans if s], "bad_quotes": spans.count(None), "quotes": len(found)}


async def quorum(document: str, llm: HttpLLM) -> dict:
    checks: list[bool] = []
    warnings: list[str] = []
    async for e in review(document, llm, Memory(":memory:"), "bench"):
        if e["type"] == "evidence":
            checks.append("does not appear literally" not in e["text"])
        elif e["type"] == "warning":
            warnings.append(f"{e['agent']}: {e['text']}")
    cases = e["cases"]
    spans = {s: [c["lines"] for c in cases if c["status"] == s] for s in ("confirmed", "needs_human", "refuted")}
    # Both halves of a joined case count as flagged.
    for c in cases:
        spans[c["status"]] += [s for q in c["related"] if (s := locate_quote(document, q))]
    return {"flagged": spans["confirmed"], "human": spans["needs_human"], "refuted": spans["refuted"],
            "bad_quotes": checks.count(False), "quotes": len(checks), "incomplete": e["incomplete"], "warnings": warnings}


def lines(spans) -> set[int]:
    return {n for a, b in spans for n in range(a, b + 1)}


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["validation", "test"], default="validation")
    p.add_argument("--system", choices=["single", "quorum"], default="quorum")
    p.add_argument("--documents", type=int, default=6)
    p.add_argument("--start", type=int, default=0, help="skip this many documents")
    p.add_argument("--section-chars", type=int, default=orchestrator.SECTION_CHARS)
    p.add_argument("--out", default="")
    a = p.parse_args()
    orchestrator.SECTION_CHARS = a.section_chars
    gate, started, results = asyncio.Semaphore(2), time.monotonic(), []
    async with httpx.AsyncClient(timeout=60) as client:
        rows = await sentences(client, a.split, 1600 if a.split == "test" else 2200)

        async def one(i: int, block: list[dict]) -> None:
            document = "\n".join(" ".join(r["text"].split()) for r in block)
            async with gate:
                budget, t = Budget(45), time.monotonic()
                llm = HttpLLM(server_keys(), budget, client)
                try:
                    out = await (single if a.system == "single" else quorum)(document, llm)
                except AgentError as e:
                    out = {"error": str(e)}
            gold = {n: r["labels"] for n, r in enumerate(block, 1) if r["labels"]}
            results.append(out | {"document": i, "gold": gold, "calls": budget.used,
                                  "down": sorted(m for _, m in llm.down), "seconds": round(time.monotonic() - t, 1)})

        await asyncio.gather(*(one(i, b) for i, b in enumerate(windows(rows, a.documents, a.start), a.start)))

    ok = sorted((r for r in results if "error" not in r), key=lambda r: r["document"])
    summary: dict = {"system": a.system, "split": a.split, "start": a.start, "documents": len(ok), "failed": [r["error"] for r in results if "error" in r],
                     "section_chars": a.section_chars}
    for name, keys in {"flagged": ["flagged"], "flagged_or_human": ["flagged", "human"]}.items():
        if a.system == "single" and name != "flagged":
            continue
        hit = total = right = marked = 0
        missed: Counter = Counter()
        for r in ok:
            marks = lines([s for k in keys for s in r[k]])
            gold = set(r["gold"])
            hit, total = hit + len(gold & marks), total + len(gold)
            right, marked = right + len(gold & marks), marked + len(marks)
            missed.update(LABELS[x] for n in gold - marks for x in r["gold"][n])
        summary[name] = {"recall": f"{hit}/{total} = {hit / max(total, 1):.0%}",
                         "precision": f"{right}/{marked} = {right / max(marked, 1):.0%}", "missed": dict(missed)}
    summary["bad_quotes"] = f"{sum(r['bad_quotes'] for r in ok)}/{sum(r['quotes'] for r in ok)}"
    summary["models"] = PROVIDERS["gemini"][2]
    summary["calls"] = sum(r["calls"] for r in ok)
    summary["models_dropped"] = dict(Counter(m for r in ok for m in r["down"]))
    summary["incomplete"] = sum(bool(r.get("incomplete")) for r in ok)
    summary["warnings"] = sum(len(r.get("warnings", [])) for r in ok)
    summary["seconds"] = round(time.monotonic() - started)
    print(json.dumps(summary, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "documents": ok}, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
