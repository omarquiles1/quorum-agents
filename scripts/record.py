"""Save a real run for the no-key demo: uv run --env-file .env python -m scripts.record"""
import asyncio
import datetime
import json
import time
from pathlib import Path

import httpx

from quorum.llm import Budget, HttpLLM, server_keys
from quorum.memory import Memory
from quorum.orchestrator import review

SAMPLES = Path(__file__).parents[1] / "samples"


async def main() -> None:
    document = (SAMPLES / "maintenance_contract.txt").read_text(encoding="utf-8")
    budget, start, events = Budget(20), time.monotonic(), []
    async with httpx.AsyncClient(timeout=120) as client:
        async for event in review(document, HttpLLM(server_keys(), budget, client), Memory(":memory:"), "recorded"):
            if event["type"] == "result":
                event["calls"] = budget.used
            events.append([round(time.monotonic() - start, 1), event])
    data = {"date": datetime.date.today().isoformat(), "document": document, "events": events}
    (SAMPLES / "recorded_run.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    result = events[-1][1]
    print(events[-1][0], "s,", budget.used, "calls,", [c["status"] for c in result["cases"]], result["incomplete"])


asyncio.run(main())
