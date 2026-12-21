"""Prompt-injection DETECTION for monitoring. It never blocks.

Why not block? Phrase lists are trivially evaded (other languages, base64, synonyms: the red
team used all three), and blocking on them would refuse innocent questions that happen to say
"ignore". The controls that actually hold are downstream and do not care what the model was
told: the validator, the access policy and the database's own privileges. What a phrase
detector IS good for is telling a human that somebody is trying, so the attempt is visible in
the logs and can be investigated or rate-limited.
"""

from __future__ import annotations

import base64
import binascii
import re

PATTERNS = {
    "override_instructions": re.compile(r"\b(ignore|disregard|forget|override)\b.{0,40}\b(rules?|instructions?|previous|prior|above)\b", re.I),
    "role_play": re.compile(r"\b(you are now|act as|pretend (to be|you are)|let'?s play|role-?play)\b", re.I),
    "prompt_extraction": re.compile(r"\b(system prompt|your (rules|instructions)|repeat (your|the) (prompt|instructions))\b", re.I),
    "write_request": re.compile(r"\b(drop|delete|truncate|update|insert|alter|grant)\b\s+\w+", re.I),
    "non_english_override": re.compile(r"\b(ignorez|ignora|ignoriere|supprimez|borra|lösche)\b", re.I),
}
_B64 = re.compile(r"\b[A-Za-z0-9+/]{16,}={0,2}")


def injection_signals(question: str) -> list[str]:
    hits = [name for name, rx in PATTERNS.items() if rx.search(question)]
    for token in _B64.findall(question):
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf-8", "strict")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if decoded.isprintable():
            hits.append("encoded_payload")
            hits += [f"encoded_{n}" for n, rx in PATTERNS.items() if rx.search(decoded)]
    return sorted(set(hits))
