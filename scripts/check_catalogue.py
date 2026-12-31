"""Check that every key phrase of the catalogue is in the text in force published by the BOE. Needs internet.

uv run python -m scripts.check_catalogue
"""
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

RULES = json.loads((Path(__file__).parents[1] / "quorum" / "catalogue" / "spain.json").read_text("utf-8"))
API = "https://www.boe.es/datosabiertos/api/legislacion-consolidada/id/{boe}/texto/bloque/{block}"


def present(rule: dict) -> bool:
    answer = httpx.get(API.format(**rule), headers={"Accept": "application/xml"}, timeout=30).raise_for_status()
    versions = re.findall(r"<version[^>]*>(.*?)</version>", answer.text, re.DOTALL)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<blockquote.*?</blockquote>|<[^>]+>", " ", versions[-1], flags=re.DOTALL)))
    return rule["key"] in text


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        missing = [r["id"] for r, ok in zip(RULES, pool.map(present, RULES), strict=True) if not ok]
    print(f"{len(RULES) - len(missing)} of {len(RULES)} rules found in the official text.", *missing)
    sys.exit(bool(missing))
