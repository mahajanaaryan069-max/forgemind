"""ML, Software Quality, and Computational Intelligence engine (pure Python stdlib)."""

from __future__ import annotations

import ast
import json
import math
import re
from collections import Counter
from typing import Any

from core.ast_slicer import extract_signatures

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{1,}")
_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "line", "file", "none",
    "true", "false", "return", "import", "def", "class", "error", "traceback",
}
_HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


# ---------------------------------------------------------------------------
# 1. ML: Pure-stdlib TF-IDF Cosine Similarity Playbook Retrieval
# ---------------------------------------------------------------------------
def _tokenize(text: str) -> list[str]:
    tokens = [t.lower() for t in _TOKEN_RE.findall(text or "")]
    return [t for t in tokens if t not in _STOPWORDS and len(t) >= 2]


def retrieve_similar_fixes(
    query: str,
    entries: list[dict[str, Any]],
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Rank playbook entries against `query` using TF-IDF cosine similarity."""
    if not entries or not (query or "").strip():
        return []

    docs = [
        _tokenize(f"{e.get('error_snippet', '')} {e.get('fix_note', '')}")
        for e in entries
    ]
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []

    all_docs = [*docs, q_tokens]
    n_docs = len(all_docs)
    df: Counter[str] = Counter()
    for doc in all_docs:
        for tok in set(doc):
            df[tok] += 1

    idf = {tok: math.log((n_docs + 1) / (freq + 1)) + 1.0 for tok, freq in df.items()}

    def vectorize(tokens: list[str]) -> dict[str, float]:
        tf = Counter(tokens)
        total = max(1, len(tokens))
        return {tok: (cnt / total) * idf.get(tok, 1.0) for tok, cnt in tf.items()}

    def cosine(v1: dict[str, float], v2: dict[str, float]) -> float:
        common = set(v1.keys()) & set(v2.keys())
        if not common:
            return 0.0
        dot = sum(v1[k] * v2[k] for k in common)
        n1 = math.sqrt(sum(val * val for val in v1.values()))
        n2 = math.sqrt(sum(val * val for val in v2.values()))
        if n1 == 0.0 or n2 == 0.0:
            return 0.0
        return dot / (n1 * n2)

    q_vec = vectorize(q_tokens)
    scored: list[dict[str, Any]] = []
    for entry, doc_tokens in zip(entries, docs):
        sim = round(cosine(q_vec, vectorize(doc_tokens)), 4)
        enriched = dict(entry)
        enriched["similarity"] = sim
        scored.append(enriched)

    scored.sort(key=lambda x: x["similarity"], reverse=True)
    return [item for item in scored[:top_k] if item["similarity"] > 0.0]


# ---------------------------------------------------------------------------
# 2. Software Engineering: AST Complexity & Spec-to-Code Drift Checker
# ---------------------------------------------------------------------------
def _cyclomatic_complexity(tree: ast.AST) -> int:
    """Estimate McCabe cyclomatic complexity from AST decision points."""
    score = 1
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp)):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += max(0, len(node.values) - 1)
    return score


def _extract_route_paths(routes_code: str) -> set[tuple[str, str]]:
    """Extract (METHOD, /path) tuples from FastAPI @router.<method>(...) decorators."""
    found: set[tuple[str, str]] = set()
    if not routes_code:
        return found
    try:
        tree = ast.parse(routes_code)
    except SyntaxError:
        return found

    prefix = ""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func
            fn_name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if fn_name == "APIRouter":
                for kw in node.value.keywords:
                    if kw.arg == "prefix" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        prefix = kw.value.value.rstrip("/")

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                    method = dec.func.attr.lower()
                    if method in _HTTP_METHODS:
                        subpath = ""
                        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                            subpath = dec.args[0].value
                        full = (prefix + "/" + subpath.lstrip("/")).rstrip("/") or "/"
                        full = full.replace("//", "/")
                        found.add((method.upper(), full))
    return found


def _normalize_path(path: str) -> str:
    cleaned = (path or "/").strip().rstrip("/") or "/"
    return re.sub(r"\{[^}]+\}", "{id}", cleaned)


def check_spec_drift(openapi_schema: str, files: dict[str, str]) -> dict[str, Any]:
    """Compare locked OpenAPI.json paths against implemented decorators in routes.py."""
    spec_endpoints: list[str] = []
    try:
        parsed = json.loads(openapi_schema or "{}")
        paths = parsed.get("paths") or {}
        if isinstance(paths, dict):
            for path, methods in paths.items():
                if isinstance(methods, dict):
                    for method in methods:
                        if method.lower() in _HTTP_METHODS:
                            spec_endpoints.append(f"{method.upper()} {path}")
    except (json.JSONDecodeError, TypeError):
        return {
            "spec_count": 0,
            "implemented_count": 0,
            "coverage_pct": 0,
            "matched": [],
            "missing": [],
            "note": "OpenAPI.json could not be parsed as JSON.",
        }

    routes_code = (files or {}).get("routes.py", "")
    impl_raw = _extract_route_paths(routes_code)
    impl_norm = {(m, _normalize_path(p)) for m, p in impl_raw}

    matched: list[str] = []
    missing: list[str] = []
    for ep in spec_endpoints:
        method, path = ep.split(" ", 1)
        if (method, _normalize_path(path)) in impl_norm:
            matched.append(ep)
        else:
            missing.append(ep)

    coverage_pct = int(round((len(matched) / len(spec_endpoints)) * 100)) if spec_endpoints else 100
    return {
        "spec_count": len(spec_endpoints),
        "implemented_count": len(impl_raw),
        "coverage_pct": coverage_pct,
        "matched": matched,
        "missing": missing,
        "note": "100% contract coverage" if not missing else f"{len(missing)} spec endpoint(s) missing in routes.py",
    }


def analyze_code_complexity(files: dict[str, str]) -> list[dict[str, Any]]:
    """Compute lightweight ML risk & AST complexity metrics for every Python file."""
    metrics: list[dict[str, Any]] = []
    for fname, content in sorted((files or {}).items()):
        if not fname.endswith(".py"):
            continue
        lines = len((content or "").splitlines())
        try:
            tree = ast.parse(content or "", filename=fname)
            cc = _cyclomatic_complexity(tree)
            funcs = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(tree))
            classes = sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))
            imports = sum(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(tree))
            parse_ok = True
        except SyntaxError:
            cc, funcs, classes, imports, parse_ok = 99, 0, 0, 0, False

        # Heuristic failure-risk score (0-100)
        risk = min(100, int(cc * 4 + imports * 3 + lines * 0.25)) if parse_ok else 100
        level = "HIGH" if risk >= 55 else ("MEDIUM" if risk >= 28 else "LOW")
        metrics.append(
            {
                "file": fname,
                "loc": lines,
                "complexity": cc,
                "functions": funcs,
                "classes": classes,
                "imports": imports,
                "risk_score": risk,
                "risk_level": level,
            }
        )
    return metrics


# ---------------------------------------------------------------------------
# 3. Computational Intelligence: 0/1 Knapsack Context Packer
# ---------------------------------------------------------------------------
def pack_context_knapsack(
    target_file: str,
    files: dict[str, str],
    budget_tokens: int = 350,
) -> dict[str, Any]:
    """Select the highest-value subset of AST slices fitting inside `budget_tokens` via 0/1 Knapsack."""
    items: list[dict[str, Any]] = []
    target_code = (files or {}).get(target_file, "")

    for fname, content in sorted((files or {}).items()):
        if fname == target_file or not fname.endswith(".py"):
            continue
        sig = extract_signatures(content, filename=fname)
        cost = max(1, (len(sig) + 3) // 4)
        stem = fname.rsplit(".", 1)[0]
        is_imported = bool(re.search(rf"\b(from|import)\s+{re.escape(stem)}\b", target_code))
        # Value = import relevance bonus + structural density (classes/defs)
        sig_density = len(re.findall(r"^\s*(class|def|async def)\b", sig, flags=re.MULTILINE))
        value = (100 if is_imported else 20) + sig_density * 8
        items.append({"file": fname, "cost_tokens": cost, "value": value, "imported": is_imported})

    if not items or budget_tokens <= 0:
        return {
            "target_file": target_file,
            "budget_tokens": budget_tokens,
            "used_tokens": 0,
            "total_value": 0,
            "selected": [],
            "dropped": [i["file"] for i in items],
        }

    # Exact 0/1 Knapsack dynamic programming
    n = len(items)
    cap = int(budget_tokens)
    dp = [[0] * (cap + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        w = items[i - 1]["cost_tokens"]
        v = items[i - 1]["value"]
        for c in range(cap + 1):
            dp[i][c] = dp[i - 1][c]
            if w <= c:
                cand = dp[i - 1][c - w] + v
                if cand > dp[i][c]:
                    dp[i][c] = cand

    selected: list[dict[str, Any]] = []
    dropped: list[str] = []
    rem = cap
    for i in range(n, 0, -1):
        if dp[i][rem] != dp[i - 1][rem]:
            selected.append(items[i - 1])
            rem -= items[i - 1]["cost_tokens"]
        else:
            dropped.append(items[i - 1]["file"])

    selected.reverse()
    used_tokens = sum(i["cost_tokens"] for i in selected)
    full_tokens = sum(max(1, (len((files or {}).get(i["file"], "")) + 3) // 4) for i in items)
    savings_vs_full_pct = max(0, min(99, int(round(((full_tokens - used_tokens) / full_tokens) * 100)))) if full_tokens > 0 else 0
    return {
        "target_file": target_file,
        "budget_tokens": budget_tokens,
        "full_tokens": full_tokens,
        "used_tokens": used_tokens,
        "savings_vs_full_pct": savings_vs_full_pct,
        "total_value": dp[n][cap],
        "selected": selected,
        "dropped": sorted(dropped),
    }


# ---------------------------------------------------------------------------
# 4. Fuzzy ForgeMind Trust Index (0-100)
# ---------------------------------------------------------------------------
def compute_trust_score(
    qa_status: str,
    retry_count: int,
    tokens_saved_pct: int,
    drift: dict[str, Any],
    complexity: list[dict[str, Any]],
    secret_findings_count: int,
    prompt_risk_score: int,
) -> dict[str, Any]:
    """Compute an interpretable 0-100 Trust Index combining QA, CI, ML, and Security signals."""
    score = 0.0
    # Verification outcome (40 pts)
    if qa_status == "done":
        score += 40.0
    elif qa_status == "verifying":
        score += 20.0

    # Spec-to-code contract coverage (20 pts)
    score += (float(drift.get("coverage_pct", 0)) / 100.0) * 20.0

    # Security cleanliness (20 pts)
    sec_pts = 20.0
    sec_pts -= min(15.0, secret_findings_count * 10.0)
    sec_pts -= min(10.0, prompt_risk_score * 0.2)
    score += max(0.0, sec_pts)

    # AST efficiency + low complexity (15 pts)
    eff_pts = min(10.0, float(tokens_saved_pct) * 0.12)
    avg_risk = (sum(c["risk_score"] for c in complexity) / len(complexity)) if complexity else 0.0
    mod_pts = max(0.0, 5.0 - (avg_risk * 0.05))
    score += eff_pts + mod_pts

    # Self-healing convergence bonus/penalty (5 pts)
    if qa_status == "done":
        score += max(1.0, 5.0 - float(retry_count) * 1.0)

    final_score = max(0, min(100, int(round(score))))
    grade = "A" if final_score >= 88 else ("B" if final_score >= 74 else ("C" if final_score >= 58 else "D"))
    return {"score": final_score, "grade": grade, "avg_file_risk": round(avg_risk, 1)}


def build_intelligence_report(
    files: dict[str, str],
    openapi_schema: str,
    qa_status: str,
    retry_count: int,
    tokens_saved_pct: int,
    secret_findings_count: int,
    prompt_risk_score: int,
) -> dict[str, Any]:
    """Assemble full ML + Software Quality + CI intelligence report."""
    drift = check_spec_drift(openapi_schema, files)
    complexity = analyze_code_complexity(files)
    knapsack_target = "routes.py" if "routes.py" in (files or {}) else (next(iter(files or {}), ""))
    knapsack = pack_context_knapsack(knapsack_target, files, budget_tokens=350)
    trust = compute_trust_score(
        qa_status=qa_status,
        retry_count=retry_count,
        tokens_saved_pct=tokens_saved_pct,
        drift=drift,
        complexity=complexity,
        secret_findings_count=secret_findings_count,
        prompt_risk_score=prompt_risk_score,
    )
    return {
        "trust": trust,
        "spec_drift": drift,
        "complexity": complexity,
        "knapsack": knapsack,
    }
