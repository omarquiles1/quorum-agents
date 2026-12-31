"""What does Quorum's own code cost at scale? Replays saved-style answers, so the model's time is left out.

Run: PYTHONPATH=. python -m benchmark.load
"""
import asyncio
import json
import resource
import sys
import time
from pathlib import Path

from quorum.memory import Memory
from quorum.orchestrator import review

DOC = (Path(__file__).parents[1] / "samples" / "maintenance_contract.txt").read_text(encoding="utf-8")
FINDING = {"title": "Lock-in", "severity": "high", "kind": "present", "quote": "This agreement lasts for 5 years",
           "why": "Long", "ask": "One year", "calculation": "", "claimed_result": None}
WAIT = 1.0  # seconds a model would take


class Fake:
    def model_name(self, slot: int) -> str:
        return "fake"

    async def complete(self, slot: int, system: str, user: str) -> str:
        await asyncio.sleep(WAIT)
        if system.startswith("You plan"):
            return json.dumps({"document_type": "contract", "reader_role": "client", "focus": {}})
        if "challenger" in system[:30]:
            return json.dumps({"challenges": [{"id": 1, "stance": "uphold", "reason": "ok"}]})
        return json.dumps({"findings": [FINDING]} if "reviewer" in system[:40] else {"terms": []})


async def one() -> bool:
    last = [e async for e in review(DOC, Fake(), Memory(":memory:"), "load")][-1]
    return last["type"] == "result" and not last["incomplete"]


async def main() -> None:
    for n in (1, 100, 500):
        cpu, start = time.process_time(), time.monotonic()
        good = sum(await asyncio.gather(*[one() for _ in range(n)]))
        memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 if sys.platform != "darwin" else 1024) / 1024
        print(f"{n} reviews at once: {good} complete, {time.monotonic() - start:.1f} s "
              f"({(time.process_time() - cpu) / n * 1000:.1f} ms of CPU each), {memory:.0f} MB")


asyncio.run(main())
