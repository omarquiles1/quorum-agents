"""Checks against the law. A model may only point at articles of a closed catalogue, whose key phrases were found in
the official text (scripts/check_catalogue.py). Quotes are verified and numeric limits are compared by code."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .simulate import NUMBER_WORDS, UNIT_WORDS
from .tools import MIN_QUOTE, locate_quote, numbers_in

CATALOGUE = {r["id"]: r for r in json.loads((Path(__file__).parent / "catalogue" / "spain.json").read_text("utf-8"))}
Pack = Literal["inclusion", "tender", "heating", "contract"]


class Check(BaseModel):
    rule: str = Field(max_length=60)
    status: Literal["differs", "silent", "meets", "not_applicable"]
    quote: str = Field(default="", max_length=1200)
    value: float | None = None
    why: str = Field(default="", max_length=600)
    ask: str = Field(default="", max_length=400)


class Checks(BaseModel):
    checks: list[Check] = Field(default_factory=list, max_length=40)


PROMPT = """You compare a document with a closed list of legal rules, to protect the {role}. {guard}
Schema: {{"checks": [{{"rule": str, "status": "differs"|"silent"|"meets"|"not_applicable", "quote": str, "value": number|null,
"why": str, "ask": str}}]}}
Return one entry for every rule in the list, without skipping any.
"differs": the document says something that does not fit the rule. "meets": it says something that fits it.
"silent": the rule applies and the document says nothing about it; then quote is "".
"not_applicable": the rule clearly does not concern this kind of document; explain it in "why".
Mentioning the subject is not enough for "meets": the sentence itself must show that the rule is respected.
"quote" is the whole sentence, copied literally. If the rule has a limit, "value" is the number in that sentence, in the
unit of the limit; a program makes the comparison. "why" is one short sentence. "ask" is what the {role} should request.
Never mention any other law or article. Rules:
{rules}"""


def prompt(role: str, guard: str, packs: list[str]) -> str:
    lines = [f"- {r['id']}: {r['check']}" + (f" (limit: {r['limit']['op']} {r['limit']['value']} {r['limit']['unit']})"
                                            if "limit" in r else "") for r in CATALOGUE.values() if r["pack"] in packs]
    return PROMPT.format(role=role, guard=guard, rules="\n".join(lines))


def _figure_is_quoted(check: Check, unit: str) -> bool:
    quote = check.quote.lower()
    words = {NUMBER_WORDS.get(w) for w in re.findall(r"[a-zñ]+", quote)}
    return check.value in numbers_in(quote) | words and (unit not in UNIT_WORDS or bool(re.search(UNIT_WORDS[unit], quote)))


def verify(document: str, checks: Checks, packs: list[str]) -> tuple[list[dict], int]:
    """Return (rows ready to show, number rejected)."""
    rows: dict[str, dict] = {}
    rejected = 0
    for check in checks.checks:
        rule = CATALOGUE.get(check.rule)
        lines = locate_quote(document, check.quote) if len(check.quote.strip()) >= MIN_QUOTE else None
        if rule is None or rule["pack"] not in packs or check.rule in rows or (check.status in ("differs", "meets") and lines is None):
            rejected += 1
            continue
        status, compared = check.status, ""
        limit = rule.get("limit")
        if status == "not_applicable":
            continue
        if status == "meets" and not limit and not re.search(rule["evidence"], check.quote, re.IGNORECASE):
            status = "silent"  # the quoted sentence does not show it, and a false "meets" is the worst mistake
        if limit and status != "silent":
            if check.value is None or not _figure_is_quoted(check, limit["unit"]):
                status = "unclear"
            else:
                fits = check.value <= limit["value"] if limit["op"] == "max" else check.value >= limit["value"]
                status = "meets" if fits else "differs"
                compared = f"{check.value:g} in the document, {limit['op']}imum {limit['value']:g} in the rule"
        rows[check.rule] = {**{k: rule[k] for k in ("topic", "law", "article", "pack")}, "rule": check.rule, "status": status,
                            "url": f"https://www.boe.es/buscar/act.php?id={rule['boe']}#{rule['block']}",
                            "quote": check.quote if status != "silent" else "", "lines": lines if status != "silent" else None,
                            "compared": compared, "why": check.why, "ask": "" if check.ask.strip().lower() in ("n/a", "none", "-") else check.ask}
    return _sorted(rows), rejected


def unanswered(checks: Checks, rows: list[dict], packs: list[str]) -> list[str]:
    """Rules without a valid answer, so that nothing is skipped in silence."""
    done = {r["rule"] for r in rows} | {c.rule for c in checks.checks if c.status == "not_applicable"}
    return [r["id"] for r in CATALOGUE.values() if r["pack"] in packs and r["id"] not in done]


def _sorted(rows: dict[str, dict]) -> list[dict]:
    order = ["differs", "unclear", "silent", "meets"]
    return sorted(rows.values(), key=lambda r: order.index(r["status"]))
