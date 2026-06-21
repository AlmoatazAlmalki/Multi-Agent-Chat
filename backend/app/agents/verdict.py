"""QA verdict detection.

Anchors on an explicit `Verdict: APPROVE|REJECT` convention (what the QA system prompt asks for),
falling back to the last non-empty line. Substring-matching alone is fragile for a real LLM
("I cannot approve…") — the convention anchor mitigates that; revisit when wiring real Claude.
"""
from __future__ import annotations

import re

_VERDICT_RE = re.compile(r"verdict\s*:\s*(approve|reject)", re.IGNORECASE)


def detect_verdict(text: str) -> str | None:
    if not text:
        return None
    m = _VERDICT_RE.search(text)
    if m:
        return m.group(1).lower()
    lines = [ln.strip().lower() for ln in text.splitlines() if ln.strip()]
    last = lines[-1] if lines else ""
    if "approve" in last:
        return "approve"
    if "reject" in last:
        return "reject"
    return None
