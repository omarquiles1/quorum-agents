"""What would this contract cost me? A model finds the terms, code verifies them, and code alone does the maths."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .tools import MIN_QUOTE, calculate, locate_quote, numbers_in

Name = Literal["recurring_fee", "one_off_fee", "duration", "renewal", "renewal_notice", "exit_percent_of_remaining",
               "exit_fixed_fee", "exit_months_of_fee", "exit_all_remaining", "exit_free", "late_percent"]

Unit = Literal["day", "week", "month", "quarter", "year", "none"]


class Term(BaseModel):
    name: Name
    value: str = Field(max_length=60)  # a number, or a short product such as 185 * 2
    unit: Unit = "none"
    quote: str = Field(max_length=1200)

    @field_validator("value", mode="before")
    @classmethod
    def _text(cls, value):
        return str(value)


class Terms(BaseModel):
    currency: str = Field(default="", max_length=8)
    terms: list[Term] = Field(default_factory=list, max_length=20)


PROMPT = """You extract the terms that decide what a contract costs the {role}. {guard}
Schema: {{"currency": str, "terms": [{{"name": str, "value": str, "unit": "day"|"week"|"month"|"quarter"|"year"|"none",
"quote": str}}]}}
Names, each at most once and only if the document states it:
recurring_fee: what the {role} pays every unit. If the price is per item, multiply, e.g. "185 * 2".
one_off_fee: a payment made once at the start.
duration: length of the first period. renewal: length of each automatic renewal.
renewal_notice: how long before the end the {role} must object to avoid the renewal.
exit_percent_of_remaining: percentage of the remaining fees due when the {role} leaves early (80% is "80", unit "none").
exit_fixed_fee: a fixed amount due when the {role} leaves early.
exit_all_remaining: "100", if every remaining fee is due when the {role} leaves early and no percentage is written.
exit_free: "0", if the {role} may leave early at no cost.
exit_months_of_fee: number of monthly fees due when the {role} leaves early.
late_percent: surcharge percentage on late payments, with the unit it is charged for.
"value" has only digits and * . "unit" is the one written in the document: do not convert 5 years into 60 months.
"quote" is the whole sentence, copied literally, and contains every figure used in "value". Leave out anything you are not sure about.
A program checks all of it and does the calculations, so do not calculate results."""

MONTHS = {"day": 12 / 365, "week": 12 * 7 / 365, "month": 1.0, "quarter": 3.0, "year": 12.0}
UNIT_WORDS = {"day": r"\bda(y|ys|ily)\b|\bd[ií]as?\b|\bdiari", "week": r"\bweek|\bseman", "quarter": r"\bquarter|\btrimestr",
              "month": r"\bmonth|\bmes(es)?\b|\bmensual", "year": r"\byear|\bannual|\bannum|\baños?\b|\banual"}
NUMBER_WORDS = {w: float(n) for n, group in enumerate((
    "one a an un una uno", "two dos", "three tres", "four cuatro", "five cinco", "six seis", "seven siete", "eight ocho",
    "nine nueve", "ten diez", "eleven once", "twelve doce"), 1) for w in group.split()}
WORDING = {"exit_all_remaining": r"\ball\b|\btod[ao]s?\b|\bentire\b|\bfull\b",
           "exit_free": r"no (extra |additional )?(cost|charge|penalty)|free of charge|without (cost|charge|penalty)|sin (coste|penali|cargo)|gratuit"}
NEEDS_UNIT = {"recurring_fee", "duration", "renewal", "renewal_notice", "late_percent"}


def check_term(document: str, term: Term) -> tuple[float | None, str]:
    """Return (value, "") only if the quote exists and really contains the figures and the unit."""
    if len(term.quote.strip()) < MIN_QUOTE:
        return None, "The quote is too short to prove anything: copy the whole sentence."
    if locate_quote(document, term.quote) is None:
        return None, "The quote does not appear literally in the document."
    quote = term.quote.lower()
    try:
        value = calculate(term.value)
    except ValueError:
        return None, "The value is not a number."
    if term.name in WORDING:
        return (value, "") if (value == (100 if term.name == "exit_all_remaining" else 0) and re.search(WORDING[term.name], quote)
                               ) else (None, "The quote does not say that.")
    present = numbers_in(quote) | {NUMBER_WORDS[w] for w in re.findall(r"[a-zñ]+", quote) if w in NUMBER_WORDS}
    if not numbers_in(term.value) <= present or value <= 0:
        return None, "The figure is not in the quote."
    if term.name in NEEDS_UNIT and (term.unit == "none" or not re.search(UNIT_WORDS[term.unit], quote)):
        return None, "The time unit is not in the quote."
    if "percent" in term.name and not (re.search(r"%|per ?cent|por ciento", quote) and value <= 100):
        return None, "The quote does not state a percentage."
    return value, ""


def simulate(values: dict[str, tuple[float, str]]) -> dict | None:
    """Pure arithmetic on verified terms. None when the fee or the duration is unknown."""
    if "recurring_fee" not in values or "duration" not in values:
        return None
    if any(unit not in MONTHS for name, (_, unit) in values.items() if name in NEEDS_UNIT):
        return None
    amount, unit = values["recurring_fee"]
    fee = amount / MONTHS[unit]
    months = values["duration"][0] * MONTHS[values["duration"][1]]
    if not 1 <= months <= 600:
        return None
    start = values.get("one_off_fee", (0.0, ""))[0]
    exit_known = any(n.startswith("exit_") for n in values)

    def penalty(left: float) -> float:
        share = max(values.get(n, (0.0, ""))[0] for n in ("exit_percent_of_remaining", "exit_all_remaining")) / 100
        return (share * fee * left + values.get("exit_fixed_fee", (0.0, ""))[0]
                + values.get("exit_months_of_fee", (0.0, ""))[0] * fee)

    out: dict = {"monthly_fee": round(fee, 2), "months": round(months, 2), "one_off": round(start, 2),
                 "commitment": round(start + fee * months, 2), "exit_known": exit_known}
    if exit_known:
        out["exit"] = [{"month": m, "paid": round(start + fee * m, 2), "penalty": round(penalty(months - m), 2)}
                       for m in range(int(months)) if m < months]
    if "renewal" in values:
        renewal = values["renewal"][0] * MONTHS[values["renewal"][1]]
        out["renewal"] = {"months": round(renewal, 2), "commitment": round(fee * renewal, 2)}
        if "renewal_notice" in values:
            notice = values["renewal_notice"][0] * MONTHS[values["renewal_notice"][1]]
            out["renewal"]["last_month_to_object"] = round(max(0.0, months - notice), 1)
        if exit_known:
            out["renewal"]["cost_to_leave_at_once"] = round(penalty(renewal), 2)
    if "late_percent" in values:
        rate, per = values["late_percent"]
        out["late"] = {"months": 3, "surcharge": round(fee * rate / 100 / MONTHS[per] * 3, 2)}
    return out


def run(document: str, terms: Terms) -> tuple[dict | None, list[dict], list[dict]]:
    """Return (simulation, verified terms, rejected terms)."""
    values: dict[str, tuple[float, str]] = {}
    good, bad = [], []
    for term in terms.terms:
        value, problem = check_term(document, term)
        if value is None:
            bad.append({"name": term.name, "problem": problem})
        elif term.name not in values:
            values[term.name] = (value, term.unit)
            good.append({"name": term.name, "value": value, "unit": term.unit, "quote": term.quote,
                         "lines": locate_quote(document, term.quote)})
    result = simulate(values)
    if result:
        result["currency"] = terms.currency
    return result, good, bad


async def extract(request, document: str) -> tuple[dict | None, list[dict], list[dict]]:
    """Ask for the terms, and once more for the ones the program rejects. Verified terms are never replaced."""
    terms = await request("")
    result, good, bad = run(document, terms)
    if bad:
        again = await request("\nA program rejected these terms. Correct them, copying each quote character by character, "
                              "or leave them out: " + "; ".join(f"{b['name']}: {b['problem']}" for b in bad))
        kept = {g["name"] for g in good}
        terms.terms = [t for t in terms.terms if t.name in kept] + [t for t in again.terms if t.name not in kept]
        result, good, bad = run(document, terms)
    return result, good, bad
