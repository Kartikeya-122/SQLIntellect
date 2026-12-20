"""Calibration: does "confidence 0.8" actually mean "correct about 80% of the time"?

A score is CALIBRATED when, among all answers given confidence ~p, a fraction ~p is
correct. You can only find out by scoring answers whose correctness you know (a labelled
set) and comparing. These helpers do the comparison; Phase 5 runs them on the golden set.

  * reliability_bins: bucket the scores, compare average confidence with actual accuracy
    per bucket (this is the table behind a "reliability diagram").
  * expected_calibration_error (ECE): the size-weighted average gap between confidence
    and accuracy across the buckets. 0 = perfectly calibrated.
  * brier_score: mean squared error between confidence and the 0/1 outcome. Rewards both
    calibration and sharpness (being confidently right). Lower is better; always saying
    0.5 scores 0.25.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Bin:
    low: float
    high: float
    count: int
    mean_confidence: float | None
    accuracy: float | None


def _check(scores: list[float], correct: list[bool]) -> None:
    if len(scores) != len(correct):
        raise ValueError("scores and labels must have the same length")
    if any(not 0.0 <= s <= 1.0 for s in scores):
        raise ValueError("scores must be in [0, 1]")


def reliability_bins(scores: list[float], correct: list[bool], n_bins: int = 5) -> list[Bin]:
    _check(scores, correct)
    bins = []
    for i in range(n_bins):
        lo, hi = i / n_bins, (i + 1) / n_bins
        idx = [j for j, s in enumerate(scores) if lo <= s < hi or (i == n_bins - 1 and s == 1.0)]
        if idx:
            bins.append(Bin(lo, hi, len(idx), sum(scores[j] for j in idx) / len(idx),
                            sum(correct[j] for j in idx) / len(idx)))
        else:
            bins.append(Bin(lo, hi, 0, None, None))
    return bins


def expected_calibration_error(scores: list[float], correct: list[bool], n_bins: int = 5) -> float:
    n = len(scores)
    if n == 0:
        return 0.0
    return sum(b.count / n * abs(b.mean_confidence - b.accuracy)
               for b in reliability_bins(scores, correct, n_bins) if b.count)


def brier_score(scores: list[float], correct: list[bool]) -> float:
    _check(scores, correct)
    if not scores:
        return 0.0
    return sum((s - float(c)) ** 2 for s, c in zip(scores, correct)) / len(scores)
