"""Sandbox QA agent: verifies generated code and performs bounded self-healing."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Callable

from agents import strip_code_fences
from core.ast_slicer import build_1hop_slice
from core.intelligence import retrieve_similar_fixes
from core.playbook import load_playbook, record_fix
from core.router import generate_text
from core.sandbox import run_sandbox_checks
from state import ForgeState

MAX_RETRIES = 3

_QA_SYSTEM = (
    "You are the Sandbox QA & Security Remediation engineer at ForgeMind. "
    "Fix the exact syntax, compilation, or Bandit security issue reported in the target file. "
    "Keep the file's public signatures and API contract intact. "
    "Output ONLY the complete corrected code for the target file (no commentary)."
)


def _identify_broken_file(error_text: str, files: dict[str, str]) -> str:
    """Locate the Python filename referenced in a py_compile or Bandit traceback."""
    py_files = [name for name in files if name.endswith(".py")]
    if not py_files:
        return next(iter(files.keys()))

    lower_err = (error_text or "").lower()
    for name in py_files:
        if Path(name).name.lower() in lower_err:
            return name

    # Default fallback to routes.py (most frequent source of errors), else last Python file.
    if "routes.py" in py_files:
        return "routes.py"
    return py_files[-1]


def _make_diff_summary(filename: str, old_code: str, new_code: str, attempt: int, stage: str) -> str:
    """Build a concise unified diff summary for UI inspection."""
    diff_lines = list(
        difflib.unified_diff(
            (old_code or "").splitlines(),
            (new_code or "").splitlines(),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
            lineterm="",
            n=2,
        )
    )
    header = f"[QA Retry {attempt}/{MAX_RETRIES} | stage={stage} | file={filename}]"
    if not diff_lines:
        return f"{header}\n(No textual change produced.)"
    if len(diff_lines) > 60:
        diff_lines = [*diff_lines[:55], f"... ({len(diff_lines) - 55} more diff lines truncated)"]
    return header + "\n" + "\n".join(diff_lines)


def run_qa(state: ForgeState, kill_check: Callable[[], bool] | None = None) -> ForgeState:
    """Verify files in the Windows sandbox and self-heal up to MAX_RETRIES times."""
    state["status"] = "verifying"
    files: dict[str, str] = dict(state.get("files") or {})
    ast_logs: list[str] = list(state.get("ast_logs") or [])
    diffs: list[str] = list(state.get("diffs") or [])
    retry_count = int(state.get("retry_count", 0))

    playbook_all = load_playbook()
    hits = int(state.get("playbook_hits", 0))

    while True:
        if state.get("status") == "halted" or (kill_check and kill_check()):
            raise RuntimeError("KILLED: Kill-switch active; aborted during QA verification.")

        result = run_sandbox_checks(files)
        if result["ok"]:
            state["files"] = files
            state["ast_logs"] = ast_logs
            state["diffs"] = diffs
            state["retry_count"] = retry_count
            state["playbook_hits"] = hits
            state["error"] = ""
            state["status"] = "done"
            return state

        stage = str(result.get("stage", "sandbox"))
        err_text = str(result.get("error", "Unknown verification error."))

        if retry_count >= MAX_RETRIES:
            state["files"] = files
            state["ast_logs"] = ast_logs
            state["diffs"] = diffs
            state["retry_count"] = retry_count
            state["playbook_hits"] = hits
            state["error"] = f"QA failed after {MAX_RETRIES} retries ({stage}): {err_text}"
            state["status"] = "error"
            return state

        retry_count += 1
        state["retry_count"] = retry_count

        broken_file = _identify_broken_file(err_text, files)
        old_code = files.get(broken_file, "")

        # ML: Retrieve most similar prior fixes via pure-stdlib TF-IDF cosine similarity
        similar = retrieve_similar_fixes(f"{stage} {broken_file} {err_text}", playbook_all, top_k=3)
        playbook_hint = ""
        if similar:
            hits += 1
            state["playbook_hits"] = hits
            top_sim = similar[0]["similarity"]
            ast_logs.append(
                f"[QA] TF-IDF Playbook hit #{hits} for [{stage}] {broken_file} (top similarity={top_sim:.2f})"
            )
            formatted = [
                f"- (sim={item['similarity']:.2f}) Error: {item.get('error_snippet', '')[:160]} | Fix: {item.get('fix_note', '')[:160]}"
                for item in similar
            ]
            playbook_hint = "Similar Past Playbook Fixes (TF-IDF ranked):\n" + "\n".join(formatted) + "\n\n"

        sliced_ctx, _saved_pct, log_lines = build_1hop_slice(broken_file, files)
        ast_logs.append(f"[QA] Repair attempt {retry_count}/{MAX_RETRIES} targeting {broken_file} ({stage})")
        ast_logs.extend(log_lines)
        state["ast_logs"] = list(ast_logs)

        prompt = (
            f"Verification Stage Failed: {stage}\n"
            f"Error Output:\n{err_text}\n\n"
            f"{playbook_hint}"
            f"1-Hop AST Dependencies:\n{sliced_ctx or '(none)'}\n\n"
            f"Current `{broken_file}`:\n```python\n{old_code}\n```\n\n"
            f"Return ONLY the complete fixed source code for `{broken_file}`."
        )

        raw_fixed, _model = generate_text(
            role="qa",
            prompt=prompt,
            state=state,
            system_instruction=_QA_SYSTEM,
            temperature=0.1,
            kill_check=kill_check,
        )
        fixed_code = strip_code_fences(raw_fixed)

        diff_summary = _make_diff_summary(broken_file, old_code, fixed_code, retry_count, stage)
        diffs.append(diff_summary)
        state["diffs"] = list(diffs)

        files[broken_file] = fixed_code
        state["files"] = dict(files)

        record_fix(
            error_snippet=f"[{stage}] {broken_file}: {err_text}",
            fix_note=f"QA retry {retry_count} patched {broken_file} ({len(fixed_code)} chars).",
        )
