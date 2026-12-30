"""Data exchanged between agents. Anything a model returns is validated here before it is used."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_FINDINGS = 12
Severity = Literal["high", "medium", "low"]


class Plan(BaseModel):
    document_type: str = Field(max_length=120)
    reader_role: str = Field(max_length=120)
    focus: dict[str, str] = Field(default_factory=dict)


class Finding(BaseModel):
    title: str = Field(max_length=160)
    severity: Severity
    kind: Literal["present", "missing"] = "present"
    quote: str = Field(max_length=1200)
    why: str = Field(max_length=900)
    ask: str = Field(default="", max_length=500)
    calculation: str = Field(default="", max_length=200)
    claimed_result: float | None = None


class Findings(BaseModel):
    findings: list[Finding] = Field(default_factory=list)

    @field_validator("findings", mode="before")
    @classmethod
    def _cap(cls, value):
        return value[:MAX_FINDINGS] if isinstance(value, list) else value


class Challenge(BaseModel):
    id: int
    stance: Literal["uphold", "refute", "uncertain"]
    reason: str = Field(max_length=700)
    counter_quote: str = Field(default="", max_length=1200)
    same_as: int | None = None


class Challenges(BaseModel):
    challenges: list[Challenge] = Field(default_factory=list)


class Case(BaseModel):
    """Findings from one or more reviewers about the same passage, plus how it was decided."""

    id: int
    finding: Finding
    lines: tuple[int, int]
    supporters: list[str]
    related: list[str] = Field(default_factory=list)
    status: Literal["confirmed", "needs_human", "refuted"] = "needs_human"
    rationale: str = ""
