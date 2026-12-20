"""Data types for hallucination detection and confidence scoring.

Deliberately imports nothing from the rest of the package, so `guardrails.models.QueryResult`
can embed a `ConfidenceReport` without creating an import cycle.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "minor", "major", "critical"]
Band = Literal["high", "medium", "low", "unverified"]

# How much one finding of each severity subtracts from its signal's score (signal starts at 1.0).
PENALTY: dict[str, float] = {"info": 0.0, "minor": 0.15, "major": 0.4, "critical": 0.7}


class Finding(BaseModel):
    """One concrete problem a check found, in words a user can act on."""

    code: str                      # stable machine name, e.g. "invented_value"
    severity: Severity
    message: str
    # Upper bound on the COMPOSITE score while this finding stands. A weighted average lets
    # four good signals hide one fatal problem; a cap makes the worst finding count.
    cap: float | None = None


class Signal(BaseModel):
    """The result of one independent check."""

    name: str
    applicable: bool = True        # False = the check had nothing to look at; it must not count
    score: float | None = None     # 0..1; None when not applicable
    weight: float = 0.0            # filled in by the combiner
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)  # raw material, for the UI and for debugging
    elapsed_ms: float = 0.0

    @property
    def cap(self) -> float | None:
        caps = [f.cap for f in self.findings if f.cap is not None]
        return min(caps) if caps else None


def score_from_findings(findings: list[Finding]) -> float:
    return max(0.0, 1.0 - sum(PENALTY[f.severity] for f in findings))


class ConfidenceReport(BaseModel):
    """What the user sees next to every answer: one number, a band, and WHY."""

    score: float | None            # None = nothing could be verified
    band: Band
    signals: list[Signal]
    weighted_mean: float | None = None   # before caps, so the effect of a cap is visible
    capped_by: list[str] = Field(default_factory=list)  # finding codes that lowered the score
    model_self_confidence: float | None = None  # shown for contrast, never counted

    @property
    def findings(self) -> list[Finding]:
        return [f for s in self.signals for f in s.findings]


# ---- structured LLM outputs used by back-translation -------------------------------------

class BackTranslation(BaseModel):
    """What a model says the SQL does, written WITHOUT seeing the user's question."""

    question: str = Field(description="The plain-English question this SQL answers, as precisely as possible.")
    filters: list[str] = Field(default_factory=list,
                               description="Every condition that restricts rows, in plain English (include time windows).")
    aggregation: str = Field(default="", description="What is counted, summed or averaged; empty if rows are listed.")
    grouping: str = Field(default="", description="What the result is broken down by; empty if not grouped.")


class Judgement(BaseModel):
    """A comparison of the user's question with the back-translated one."""

    differences: list[str] = Field(default_factory=list,
                                   description="Each material difference in meaning. Empty if none.")
    verdict: Literal["match", "partial", "mismatch"] = Field(
        description="match: same meaning; partial: same topic but a filter/grouping/aggregation differs; "
                    "mismatch: answers a different question.")
