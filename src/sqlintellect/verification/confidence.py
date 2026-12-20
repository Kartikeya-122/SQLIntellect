"""Combine independent signals into ONE confidence score, keeping the breakdown.

    composite = min( weighted mean of the APPLICABLE signals,  every finding's cap )

Two rules carry the design:
  * Not-applicable signals are dropped and the remaining weights renormalised. A check
    that had nothing to look at must neither raise nor lower confidence.
  * Caps. A weighted mean is an "on average" number: four clean signals can outvote one
    finding that proves the answer wrong (e.g. `state = 'open'` matches no row). The cap
    makes the single worst finding bound the score: the weakest-link rule.

The weights are PRIORS, set by hand from how much each signal is worth in principle
(independent agreement > back-translation > deterministic grounding > coverage > shape of
the result). They are not yet CALIBRATED: "0.8" does not yet mean "right 80% of the time".
Phase 5 measures that on the golden set with `calibration.py` and adjusts. Until then the
bands are the honest output, and the number is for ranking.
"""

from __future__ import annotations

from sqlintellect.verification.models import Band, ConfidenceReport, Signal

DEFAULT_WEIGHTS: dict[str, float] = {
    "agreement": 0.30,
    "back_translation": 0.25,
    "grounding": 0.20,
    "coverage": 0.15,
    "sanity": 0.10,
}
HIGH, MEDIUM = 0.8, 0.5
# "High" confidence needs enough independent evidence: if the checks that actually ran carry
# less than this share of the total weight (e.g. only `sanity` could run on user-typed SQL),
# the score is capped just below HIGH. Absence of evidence is not evidence of correctness.
MIN_EVIDENCE = 0.5
THIN_EVIDENCE_CAP = 0.79
# Corroboration: when two or more INDEPENDENT checks each find a major problem, that agreement
# is itself strong evidence (the same logic as multi-query agreement, applied to the doubts).
CORROBORATED_CAP = 0.45


def band_for(score: float | None) -> Band:
    if score is None:
        return "unverified"
    return "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def combine(signals: list[Signal], weights: dict[str, float] | None = None,
            model_self_confidence: float | None = None) -> ConfidenceReport:
    w = weights or DEFAULT_WEIGHTS
    used = [s for s in signals if s.applicable and s.score is not None and w.get(s.name, 0) > 0]
    used_ids = {id(s) for s in used}
    total = sum(w[s.name] for s in used)
    for s in signals:
        s.weight = round(w.get(s.name, 0) / total, 3) if id(s) in used_ids and total else 0.0
    if not used:
        return ConfidenceReport(score=None, band="unverified", signals=signals,
                                model_self_confidence=model_self_confidence)

    mean = sum(w[s.name] * s.score for s in used) / total
    caps = [(f.cap, f.code) for s in signals for f in s.findings if f.cap is not None]
    if total < MIN_EVIDENCE * sum(w.values()):
        caps.append((THIN_EVIDENCE_CAP, "insufficient_evidence"))
    flagged = {s.name for s in signals if any(f.severity in ("major", "critical") for f in s.findings)}
    if len(flagged) >= 2:
        caps.append((CORROBORATED_CAP, "corroborated_problems"))
    score = min([mean, *(c for c, _ in caps)])
    capped_by = sorted({code for c, code in caps if c <= score + 1e-9}) if score < mean else []
    score = round(score, 3)
    return ConfidenceReport(score=score, band=band_for(score), signals=signals, weighted_mean=round(mean, 3),
                            capped_by=capped_by, model_self_confidence=model_self_confidence)
