"""AST-based 1-hop dependency slicer for context pruning."""

from __future__ import annotations

import ast
import re
from pathlib import Path


def _format_args(args: ast.arguments) -> str:
    """Render function arguments with type annotations and defaults concisely."""
    parts: list[str] = []

    pos_only = list(args.posonlyargs)
    regular = list(args.args)
    all_pos = pos_only + regular
    defaults = [None] * (len(all_pos) - len(args.defaults)) + list(args.defaults)

    for idx, (arg, default) in enumerate(zip(all_pos, defaults)):
        item = arg.arg
        if arg.annotation is not None:
            item += f": {ast.unparse(arg.annotation)}"
        if default is not None:
            item += f" = {ast.unparse(default)}"
        parts.append(item)
        if pos_only and idx == len(pos_only) - 1:
            parts.append("/")

    if args.vararg is not None:
        va = f"*{args.vararg.arg}"
        if args.vararg.annotation is not None:
            va += f": {ast.unparse(args.vararg.annotation)}"
        parts.append(va)
    elif args.kwonlyargs:
        parts.append("*")

    for kw_arg, kw_default in zip(args.kwonlyargs, args.kw_defaults):
        item = kw_arg.arg
        if kw_arg.annotation is not None:
            item += f": {ast.unparse(kw_arg.annotation)}"
        if kw_default is not None:
            item += f" = {ast.unparse(kw_default)}"
        parts.append(item)

    if args.kwarg is not None:
        kwa = f"**{args.kwarg.arg}"
        if args.kwarg.annotation is not None:
            kwa += f": {ast.unparse(args.kwarg.annotation)}"
        parts.append(kwa)

    return ", ".join(parts)


def _format_func_sig(node: ast.FunctionDef | ast.AsyncFunctionDef, indent: str = "") -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    sig_args = _format_args(node.args)
    ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{indent}{prefix} {node.name}({sig_args}){ret}: ..."


def extract_signatures(code: str, filename: str = "<module>") -> str:
    """Extract only imports, class declarations/fields/method signatures, and function signatures."""
    if not code or not code.strip():
        return f"# {filename} (empty)"

    try:
        tree = ast.parse(code, filename=filename)
    except SyntaxError:
        # Fallback when a file currently has a syntax error (e.g., during QA repair).
        fallback_lines: list[str] = [f"# {filename} (partial parse - syntax error present)"]
        for line in code.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ", "class ", "def ", "async def ")):
                fallback_lines.append(line.rstrip())
        return "\n".join(fallback_lines) if len(fallback_lines) > 1 else f"# {filename} (unparseable)"

    lines: list[str] = []

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            lines.append(ast.unparse(node))
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            header = f"class {node.name}({bases}):" if bases else f"class {node.name}:"
            lines.append(header)
            member_lines: list[str] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    member_lines.append(_format_func_sig(item, indent="    "))
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    ann = ast.unparse(item.annotation)
                    if item.value is not None:
                        member_lines.append(f"    {item.target.id}: {ann} = {ast.unparse(item.value)}")
                    else:
                        member_lines.append(f"    {item.target.id}: {ann}")
                elif isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name):
                            member_lines.append(f"    {target.id} = {ast.unparse(item.value)}")
            if member_lines:
                lines.extend(member_lines)
            else:
                lines.append("    ...")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines.append(_format_func_sig(node))

    return "\n".join(lines) if lines else f"# {filename} (no imports, classes, or functions)"


def _extract_imported_modules(code: str) -> set[str]:
    """Return top-level and leaf module names imported by a Python source string."""
    modules: set[str] = set()
    if not code:
        return modules

    try:
        tree = ast.parse(code)
    except SyntaxError:
        for match in re.finditer(r"^\s*(?:from\s+([\w\.]+)\s+import|import\s+([\w\.]+))", code, re.MULTILINE):
            mod = match.group(1) or match.group(2)
            if mod:
                parts = [p for p in mod.split(".") if p]
                modules.update(parts)
        return modules

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = [p for p in alias.name.split(".") if p]
                modules.update(parts)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                parts = [p for p in node.module.split(".") if p]
                modules.update(parts)
            for alias in node.names:
                if alias.name != "*":
                    modules.add(alias.name)
    return modules


def build_1hop_slice(
    target_file: str,
    files: dict[str, str],
    declared_deps: list[str] | None = None,
) -> tuple[str, int, list[str]]:
    """Build a 1-hop AST-sliced context for `target_file`.

    Keeps only signatures (no bodies) of Python files directly referenced or imported
    by `target_file`. Prunes unrelated and 2-hop+ files.

    Returns:
        (sliced_context, tokens_saved_pct, log_lines)
    """
    target_norm = Path(target_file).name
    candidate_files = {k: v for k, v in files.items() if Path(k).name != target_norm}

    if not candidate_files:
        log_lines = [
            f"[AST] target={target_norm} | kept=none | pruned=none | saved=0% (no sibling files yet)"
        ]
        return "", 0, log_lines

    target_code = files.get(target_file) or files.get(target_norm, "")
    imported_names = _extract_imported_modules(target_code)

    explicit_deps = {Path(d).name for d in (declared_deps or [])}
    explicit_stems = {Path(d).stem for d in (declared_deps or [])}

    kept_chunks: list[str] = []
    kept_names: list[str] = []
    pruned_names: list[str] = []
    detail_logs: list[str] = []

    full_chars = 0
    sliced_chars = 0

    for fname, content in sorted(candidate_files.items()):
        base = Path(fname).name
        stem = Path(fname).stem
        is_python = base.endswith(".py")
        content_len = len(content or "")
        full_chars += content_len

        is_direct_dep = (
            base in explicit_deps
            or stem in explicit_stems
            or (is_python and (stem in imported_names or base in imported_names))
        )

        if is_direct_dep and is_python:
            sig = extract_signatures(content, filename=base)
            chunk = f"### {base} (1-hop AST signatures)\n```python\n{sig}\n```"
            kept_chunks.append(chunk)
            kept_names.append(base)
            sliced_chars += len(sig)
            detail_logs.append(
                f"  [KEEP] {base} (1-hop dep, {content_len} -> {len(sig)} chars)"
            )
        elif is_direct_dep and not is_python:
            # Non-Python direct dependency (rare): include truncated reference summary.
            pruned_names.append(base)
            detail_logs.append(
                f"  [PRUNE] {base} (non-Python asset excluded from AST slice, saved {content_len} chars)"
            )
        else:
            pruned_names.append(base)
            detail_logs.append(
                f"  [PRUNE] {base} (2-hop / unreferenced, saved {content_len} chars)"
            )

    if full_chars > 0:
        saved_pct = int(round(((full_chars - sliced_chars) / full_chars) * 100))
        saved_pct = max(0, min(99, saved_pct))
    else:
        saved_pct = 0

    kept_label = ", ".join(kept_names) if kept_names else "none"
    pruned_label = ", ".join(pruned_names) if pruned_names else "none"
    summary = (
        f"[AST] target={target_norm} | kept={kept_label} | pruned={pruned_label} | saved={saved_pct}%"
    )

    sliced_context = "\n\n".join(kept_chunks)
    return sliced_context, saved_pct, [summary, *detail_logs]
