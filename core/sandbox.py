"""Windows-compatible isolated syntax, security, and unittest verification sandbox."""

from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

_BLOCKED_TEST_MODULES = {
    "subprocess",
    "socket",
    "shutil",
    "urllib",
    "requests",
    "httpx",
    "ctypes",
    "multiprocessing",
    "winreg",
}
_BLOCKED_TEST_ATTRS = {"system", "popen", "remove", "unlink", "rmdir", "rmtree", "execv", "execl"}


def _check_unittest_safety(test_paths: list[str]) -> str | None:
    """Reject dangerous imports/calls inside AI-generated test files before executing them."""
    for tp in test_paths:
        src = Path(tp).read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(src, filename=Path(tp).name)
        except SyntaxError as exc:
            return f"Syntax error in {Path(tp).name}: {exc}"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in _BLOCKED_TEST_MODULES:
                        return f"Blocked import '{top}' in {Path(tp).name} before unittest execution."
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in _BLOCKED_TEST_MODULES:
                    return f"Blocked import '{top}' in {Path(tp).name} before unittest execution."
            elif isinstance(node, ast.Attribute) and node.attr in _BLOCKED_TEST_ATTRS:
                return f"Blocked call '.{node.attr}' in {Path(tp).name} before unittest execution."
    return None


def _safe_target_path(root: Path, filename: str) -> Path:
    """Resolve a generated filename safely inside the temporary sandbox directory."""
    clean = filename.replace("\\", "/").lstrip("/")
    rel = Path(clean)
    if rel.is_absolute() or ".." in rel.parts:
        rel = Path(rel.name)
    target = (root / rel).resolve()
    root_resolved = root.resolve()
    if root_resolved not in target.parents and target != root_resolved:
        target = root_resolved / rel.name
    return target


def run_sandbox_checks(files: dict[str, str], timeout_seconds: int = 10) -> dict[str, Any]:
    """Write generated files to a temp directory and run py_compile + bandit + unittest.

    Uses only Windows-safe stdlib modules (no `resource` or `ulimit`).
    Returns {"ok": bool, "stage": "sandbox"|"bandit"|"unittest"|"passed", "error": str}.
    """
    if not files:
        return {"ok": False, "stage": "sandbox", "error": "No generated files to verify."}

    with tempfile.TemporaryDirectory(prefix="forgemind_") as tmpdir:
        tmp_path = Path(tmpdir)
        py_files: list[str] = []
        test_files: list[str] = []

        for filename, content in files.items():
            dest = _safe_target_path(tmp_path, filename)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content or "", encoding="utf-8")
            if dest.suffix == ".py":
                py_files.append(str(dest))
                if dest.name.startswith("test_") or dest.name.endswith("_test.py"):
                    test_files.append(str(dest))

        if not py_files:
            return {"ok": False, "stage": "sandbox", "error": "No Python files found to compile."}

        # Step A: Syntax & bytecode compilation check via py_compile
        try:
            compile_proc = subprocess.run(
                [sys.executable, "-m", "py_compile", *py_files],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=tmpdir,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "stage": "sandbox",
                "error": f"py_compile timed out after {timeout_seconds}s.",
            }
        except OSError as exc:
            return {
                "ok": False,
                "stage": "sandbox",
                "error": f"Failed to execute py_compile: {exc}",
            }

        if compile_proc.returncode != 0:
            err_text = (compile_proc.stderr or compile_proc.stdout or "Compilation failed.").strip()
            err_text = err_text.replace(tmpdir, "<sandbox>")
            return {"ok": False, "stage": "sandbox", "error": err_text}

        # Step B: Static security scan via bandit (-ll: medium/high severity, -q: quiet)
        try:
            bandit_proc = subprocess.run(
                [sys.executable, "-m", "bandit", "-r", tmpdir, "-ll", "-q"],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=tmpdir,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "stage": "bandit",
                "error": f"Bandit scan timed out after {timeout_seconds}s.",
            }
        except OSError as exc:
            return {
                "ok": False,
                "stage": "bandit",
                "error": f"Failed to execute bandit: {exc}",
            }

        if bandit_proc.returncode != 0:
            output = (bandit_proc.stdout or bandit_proc.stderr or "Bandit reported security issues.").strip()
            output = output.replace(tmpdir, "<sandbox>")
            return {"ok": False, "stage": "bandit", "error": output}

        # Step C: Run unittest smoke tests if any test_*.py files are present
        if test_files:
            unsafe_reason = _check_unittest_safety(test_files)
            if unsafe_reason:
                return {"ok": False, "stage": "bandit", "error": unsafe_reason}
            try:
                test_proc = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", tmpdir, "-p", "test_*.py", "-v"],
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    cwd=tmpdir,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return {
                    "ok": False,
                    "stage": "unittest",
                    "error": f"unittest timed out after {timeout_seconds}s.",
                }
            except OSError as exc:
                return {
                    "ok": False,
                    "stage": "unittest",
                    "error": f"Failed to execute unittest: {exc}",
                }

            if test_proc.returncode != 0:
                err_out = (test_proc.stderr or test_proc.stdout or "Unit tests failed.").strip()
                err_out = err_out.replace(tmpdir, "<sandbox>")
                return {"ok": False, "stage": "unittest", "error": err_out}

    return {"ok": True, "stage": "passed", "error": ""}
