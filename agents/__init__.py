"""ForgeMind AI agent implementations and shared utilities."""

from __future__ import annotations

import re


def strip_code_fences(text: str) -> str:
    """Remove a single outer Markdown code fence if present."""
    stripped = (text or "").strip()
    if not stripped.startswith("```"):
        return stripped
    match = re.match(r"^```[a-zA-Z0-9_+-]*\s*\n(.*?)\n?```\s*$", stripped, re.DOTALL)
    if match:
        return match.group(1).strip()
    return stripped
