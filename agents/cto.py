"""AI CTO agent: locks the OpenAPI-style endpoint spec and Pydantic contract."""

from __future__ import annotations

from typing import Callable

from core.router import generate_text
from state import ForgeState

_CTO_SYSTEM = (
    "You are the AI CTO of ForgeMind. "
    "Given a PRD, lock a minimal, unambiguous API contract combining OpenAPI-style endpoints "
    "and Pydantic v2 model signatures. Do not invent unnecessary services, databases, or auth layers "
    "unless requested by the PRD. Output plain Markdown/JSON without emojis."
)


def run_cto(state: ForgeState, kill_check: Callable[[], bool] | None = None) -> ForgeState:
    """Generate a locked OpenAPI-style endpoint specification + Pydantic model contract."""
    prd_md = state.get("prd_md", "").strip()
    if not prd_md:
        raise ValueError("PRD is empty. Run CEO planning first.")

    prompt = (
        f"PRD.md:\n{prd_md}\n\n"
        "Produce a locked `OpenAPI.json` style API specification and Pydantic contract string for a "
        "lightweight 4-file FastAPI + vanilla HTML app (`models.py`, `schemas.py`, `routes.py`, `index.html`).\n"
        "Include:\n"
        "- File Ownership Summary (1 line per file)\n"
        "- Locked JSON OpenAPI-like contract with `openapi`, `info`, `paths` (methods, request/response schemas, status codes), and `components.schemas`\n"
        "- Keep models minimal (in-memory storage in `models.py`, Pydantic v2 `BaseModel` schemas in `schemas.py`, FastAPI `APIRouter` endpoints in `routes.py`).\n"
        "- Avoid `eval`, `exec`, `pickle`, `subprocess`, or hardcoded secrets.\n\n"
        "Return valid JSON only."
    )

    openapi_schema, _model = generate_text(
        role="cto",
        prompt=prompt,
        state=state,
        system_instruction=_CTO_SYSTEM,
        temperature=0.1,
        kill_check=kill_check,
    )
    state["openapi_schema"] = openapi_schema
    return state
