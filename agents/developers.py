"""AI Developers agent: generates application files using 1-hop AST slicing."""

from __future__ import annotations

from typing import Callable

from agents import strip_code_fences
from core.ast_slicer import build_1hop_slice
from core.router import generate_text
from state import ForgeState

_DEV_SYSTEM = (
    "You are an expert Python & frontend engineer at ForgeMind. "
    "Generate clean, runnable, secure code that strictly follows the locked contract. "
    "Never use eval, exec, pickle, os.system, subprocess with shell=True, or hardcoded secrets. "
    "Avoid SQL string concatenation. Output ONLY the raw code for the requested file (no explanations)."
)

# Generation order with declared 1-hop dependencies for files not yet created.
_BUILD_PLAN: list[dict[str, object]] = [
    {
        "filename": "models.py",
        "deps": [],
        "instructions": (
            "Generate `models.py` using Python 3.11+ dataclasses and an in-memory store (list/dict) "
            "plus helper CRUD functions matching the contract. Do not import schemas or routes. "
            "Keep code clean, typed, and self-contained."
        ),
    },
    {
        "filename": "schemas.py",
        "deps": ["models.py"],
        "instructions": (
            "Generate `schemas.py` using Pydantic v2 (`BaseModel`, `Field`, `ConfigDict`). "
            "Define all request/response models matching the locked OpenAPI contract. "
            "Import from `models` only if strictly needed for shared enums/constants."
        ),
    },
    {
        "filename": "routes.py",
        "deps": ["models.py", "schemas.py"],
        "instructions": (
            "Generate `routes.py` using FastAPI `APIRouter` and `HTTPException`, importing from `models` "
            "and `schemas`. Implement every endpoint in the locked contract with proper status codes, "
            "validation, and CSV export support if applicable (using stdlib `csv` + `io.StringIO`). "
            "Include safe security practices (no eval/exec/shell/raw HTML injection)."
        ),
    },
    {
        "filename": "index.html",
        "deps": [],
        "instructions": (
            "Generate a complete, standalone single-file `index.html` with embedded CSS and vanilla JS "
            "that implements a working interactive UI matching the product goal (works purely client-side "
            "in an isolated opaque-origin iframe with localStorage wrapped in try/catch and CSV download "
            "if relevant, without requiring external CDN scripts, network calls, or a live backend). "
            "Design style: crisp white and slate palette, sharp borders, subtle blue/amber accents, "
            "clean typography, zero purple gradients, zero emojis, zero pill buttons."
        ),
    },
    {
        "filename": "test_smoke.py",
        "deps": ["models.py"],
        "instructions": (
            "Generate a minimal, safe `test_smoke.py` using ONLY Python's built-in `unittest` module "
            "and imports from `models`. Write 1-2 fast unit tests verifying core CRUD functions in `models.py`. "
            "Do NOT import subprocess, socket, shutil, urllib, requests, httpx, ctypes, or os.system."
        ),
    },
]


def run_developers(state: ForgeState, kill_check: Callable[[], bool] | None = None) -> ForgeState:
    """Generate models.py, schemas.py, routes.py, and index.html with 1-hop AST slicing."""
    contract = state.get("openapi_schema", "").strip()
    goal = state.get("goal", "").strip()
    if not contract:
        raise ValueError("Locked OpenAPI contract is missing. Run CEO/CTO planning first.")

    files: dict[str, str] = dict(state.get("files") or {})
    ast_logs: list[str] = list(state.get("ast_logs") or [])

    saved_samples: list[int] = []

    for step in _BUILD_PLAN:
        if state.get("status") == "halted" or (kill_check and kill_check()):
            raise RuntimeError("KILLED: Kill-switch active; aborted during build phase.")

        filename = str(step["filename"])
        declared_deps = list(step["deps"])  # type: ignore[arg-type]
        instructions = str(step["instructions"])

        sliced_ctx, saved_pct, log_lines = build_1hop_slice(
            target_file=filename,
            files=files,
            declared_deps=declared_deps,
        )
        ast_logs.extend(log_lines)
        if files:
            saved_samples.append(saved_pct)

        ctx_block = sliced_ctx if sliced_ctx else "(No 1-hop Python dependencies required for this file.)"

        prompt = (
            f"Product Goal:\n{goal}\n\n"
            f"Locked OpenAPI / Pydantic Contract:\n{contract}\n\n"
            f"1-Hop AST Dependency Context:\n{ctx_block}\n\n"
            f"Task:\n{instructions}\n\n"
            f"Output ONLY the complete contents of `{filename}`."
        )

        raw_code, _model = generate_text(
            role="dev",
            prompt=prompt,
            state=state,
            system_instruction=_DEV_SYSTEM,
            temperature=0.15,
            kill_check=kill_check,
        )
        files[filename] = strip_code_fences(raw_code)

        # Persist incrementally so live polling and kill-switch see progress.
        state["files"] = dict(files)
        state["ast_logs"] = list(ast_logs)
        if saved_samples:
            state["tokens_saved_pct"] = int(round(sum(saved_samples) / len(saved_samples)))

    return state
