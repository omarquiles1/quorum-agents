"""Deterministic tools. No model is involved here, so no model can talk its way past them."""
from __future__ import annotations

import ast
import operator
import re

MIN_QUOTE = 12
_CHARS = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "\u00a0": " "})


def _normalise(text: str) -> tuple[str, list[int]]:
    """Lower-case, unify quotes/dashes and collapse spaces, keeping each character's original offset."""
    out: list[str] = []
    offsets: list[int] = []
    for i, ch in enumerate(text.translate(_CHARS)):
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                offsets.append(i)
            continue
        low = ch.lower()
        out.append(low if len(low) == 1 else ch)
        offsets.append(i)
    return "".join(out), offsets


def quote_span(document: str, quote: str) -> tuple[int, int] | None:
    """Return the (first, last) character offsets where the quote literally appears, or None."""
    needle = _normalise(quote)[0].strip()
    if len(needle) < MIN_QUOTE:
        return None
    haystack, offsets = _normalise(document)
    pos = haystack.find(needle)
    return None if pos < 0 else (offsets[pos], offsets[pos + len(needle) - 1])


def locate_quote(document: str, quote: str) -> tuple[int, int] | None:
    """Same, as 1-based (first, last) line numbers."""
    span = quote_span(document, quote)
    return span and (document.count("\n", 0, span[0]) + 1, document.count("\n", 0, span[1]) + 1)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def calculate(expression: str) -> float:
    """Evaluate + - * / and parentheses only. Raises ValueError on anything else."""
    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.operand))
        raise ValueError("only numbers and + - * / ( ) are allowed")

    if len(expression) > 200:
        raise ValueError("expression too long")
    try:
        return walk(ast.parse(expression.strip(), mode="eval").body)
    except (SyntaxError, ZeroDivisionError, OverflowError, RecursionError) as e:
        raise ValueError(f"cannot evaluate: {type(e).__name__}") from e


def numbers_in(text: str) -> set[float]:
    """Numbers in the text, reading both 1,234.50 and 1.234,50."""
    found: set[float] = set()
    for raw in re.findall(r"\d[\d.,]*\d|\d", text):
        if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", raw):
            found.add(float(raw.replace(",", "")))
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", raw):
            found.add(float(raw.replace(".", "").replace(",", ".")))
        else:
            try:
                found.add(float(raw.replace(",", ".")))
            except ValueError:
                pass
    return found


def check_finding(document: str, finding) -> tuple[tuple[int, int] | None, str]:
    """Return (lines, "") if the evidence holds, or (None, reason) so the agent can repair it."""
    lines = locate_quote(document, finding.quote)
    if lines is None:
        return None, "The quote does not appear literally in the document. Copy it character by character."
    if finding.calculation:
        try:
            real = calculate(finding.calculation)
        except ValueError as e:
            return None, f"Invalid calculation: {e}."
        if finding.claimed_result is None or abs(real - finding.claimed_result) > max(0.01, abs(real) * 1e-4):
            return None, f"The arithmetic is wrong: {finding.calculation} = {real:g}, not {finding.claimed_result}."
        # 1, 12, 100 and 365 are unit conversions, and "80%" may be written 0.8 (or 0.2 for the rest).
        percents = {n / 100 for raw in re.findall(r"([\d.,]*\d)\s?%", document) for n in numbers_in(raw)}
        allowed = numbers_in(document) | {1.0, 12.0, 100.0, 365.0} | percents
        allowed |= {round(1 + p, 6) for p in percents} | {round(1 - p, 6) for p in percents}
        unknown = {n for n in numbers_in(finding.calculation) if not any(abs(n - a) < 1e-9 for a in allowed)}
        if unknown:
            return None, f"These operands are not in the document: {sorted(unknown)}."
    return lines, ""
