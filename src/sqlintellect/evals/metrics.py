"""Small statistics helpers for the eval reports."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion k/n.

    With ~60 cases an accuracy of 0.80 is really "somewhere between about 0.68 and 0.88".
    Reporting the interval stops us over-reading a small benchmark."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def pct(k: int, n: int) -> str:
    """'45/60 = 75.0% (95% CI 62.8-84.2)'; never rounds a miss up to a hit."""
    if n == 0:
        return "n/a (0 cases)"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100*k/n:.1f}% (95% CI {100*lo:.1f}-{100*hi:.1f})"


def file_sha256(path: Path) -> str:
    """Hash of a file's content with CRLF folded to LF, so the same file hashes the same on
    Windows and Linux (git rewrites line endings on checkout; the approval must survive that)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
