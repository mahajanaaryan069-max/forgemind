"""Model router, token budget kill-switch, and Gemini API client wrapper."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types

from state import ForgeState

# Load .env from project root if present.
_ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=_ROOT_DIR / ".env")

_PRIMARY_MODELS: dict[str, list[str]] = {
    "ceo": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"],
    "cto": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"],
    "dev": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
    "qa": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"],
}

_CLIENT: genai.Client | None = None
_CLIENT_API_KEY: str | None = None


def _get_api_key() -> str:
    """Read and validate GEMINI_API_KEY from environment (reloading .env if needed)."""
    load_dotenv(dotenv_path=_ROOT_DIR / ".env", override=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_google_ai_studio_key_here":
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Copy .env.example to .env and set your Google AI Studio key."
        )
    return api_key


def get_client() -> genai.Client:
    """Return a cached google.genai.Client initialized with GEMINI_API_KEY and a 30s timeout."""
    global _CLIENT, _CLIENT_API_KEY
    api_key = _get_api_key()
    if _CLIENT is None or _CLIENT_API_KEY != api_key:
        _CLIENT = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=30000),
        )
        _CLIENT_API_KEY = api_key
    return _CLIENT


def estimate_tokens(text: str) -> int:
    """Conservative heuristic (~4 chars per token) for pre-call budget gating."""
    if not text:
        return 1
    return max(1, (len(text) + 3) // 4)


def _is_model_unavailable_error(exc: Exception) -> bool:
    """Detect errors where falling back from gemini-2.5-pro to gemini-2.5-flash helps."""
    msg = str(exc).lower()
    markers = (
        "not found",
        "404",
        "unavailable",
        "503",
        "500",
        "overloaded",
        "high demand",
        "timeout",
        "timed out",
        "deadline",
        "does not exist",
        "permission denied",
        "not supported",
        "model",
        "quota",
        "429",
        "resource_exhausted",
    )
    return any(m in msg for m in markers)


def generate_text(
    role: str,
    prompt: str,
    state: ForgeState,
    system_instruction: str | None = None,
    temperature: float = 0.2,
    kill_check: Callable[[], bool] | None = None,
) -> tuple[str, str]:
    """Call Gemini routed by agent role with strict token-ceiling enforcement.

    Returns (response_text, model_used).
    """
    role_key = role.lower().strip()
    if role_key not in _PRIMARY_MODELS:
        raise ValueError(f"Unknown agent role: {role!r}")

    if state.get("status") == "halted" or (kill_check and kill_check()):
        raise RuntimeError("KILLED: Kill-switch active; aborted before model call.")

    est_tokens = estimate_tokens((system_instruction or "") + "\n" + prompt)
    token_used = int(state.get("token_used", 0))
    token_ceiling = int(state.get("token_ceiling", 25000))

    if token_used + est_tokens > token_ceiling:
        raise RuntimeError("BUDGET EXCEEDED: Token ceiling kill-switch triggered.")

    client = get_client()
    config = types.GenerateContentConfig(
        temperature=temperature,
        system_instruction=system_instruction,
    )

    candidate_models = list(_PRIMARY_MODELS[role_key])
    # Adaptive model escalation: on repeated QA failures (retry >= 2), try stronger reasoning first.
    if role_key == "qa" and int(state.get("retry_count", 0)) >= 2:
        candidate_models = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    last_error: Exception | None = None

    for idx, model_name in enumerate(candidate_models):
        try:
            t0 = time.perf_counter()
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            )
            duration_s = round(time.perf_counter() - t0, 2)
            text = (getattr(response, "text", None) or "").strip()

            actual_tokens = None
            usage = getattr(response, "usage_metadata", None)
            if usage is not None:
                actual_tokens = getattr(usage, "total_token_count", None)
                if actual_tokens is None:
                    p_tok = getattr(usage, "prompt_token_count", 0) or 0
                    c_tok = getattr(usage, "candidates_token_count", 0) or 0
                    if p_tok or c_tok:
                        actual_tokens = int(p_tok) + int(c_tok)

            spent = int(actual_tokens) if actual_tokens is not None else (est_tokens + estimate_tokens(text))
            state["token_used"] = token_used + spent

            metrics = list(state.get("agent_metrics") or [])
            metrics.append(
                {
                    "role": role_key,
                    "model": model_name,
                    "duration_s": duration_s,
                    "tokens": spent,
                    "status": "ok",
                }
            )
            state["agent_metrics"] = metrics

            if state["token_used"] > token_ceiling:
                raise RuntimeError("BUDGET EXCEEDED: Token ceiling kill-switch triggered.")

            return text, model_name

        except RuntimeError:
            raise
        except Exception as exc:
            last_error = exc
            can_fallback = idx < len(candidate_models) - 1 and _is_model_unavailable_error(exc)
            if can_fallback:
                continue
            raise RuntimeError(f"Gemini call failed for role '{role_key}' ({model_name}): {exc}") from exc

    raise RuntimeError(f"No available model for role '{role_key}': {last_error}")


def get_model_label(role: str) -> str:
    """Return the configured primary model name for display."""
    models = _PRIMARY_MODELS.get(role.lower().strip())
    return models[0] if models else "unknown"
