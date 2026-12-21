"""ForgeMind FastAPI server orchestrating LangGraph agent workflows."""

from __future__ import annotations

import asyncio
import copy
import io
import json
import logging
import os
import re
import tempfile
import threading
import time
import uuid
import zipfile
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from agents.ceo import run_ceo
from agents.cto import run_cto
from agents.developers import run_developers
from agents.qa import run_qa
from core.demo_provider import run_demo_build, run_demo_plan
from core.intelligence import build_intelligence_report, retrieve_similar_fixes
from core.playbook import _atomic_write_text, load_playbook
from core.router import _get_api_key
from core.security import build_security_report, check_prompt_injection
from core.storage import storage_backend_name
from state import ForgeState, create_initial_state

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
STATIC_DIR = BASE_DIR / "static"
STATIC_INDEX = STATIC_DIR / "index.html"
WORKSPACE_DIR = (
    Path(tempfile.gettempdir()) / "forgemind_workspace"
    if os.getenv("VERCEL")
    else BASE_DIR / "workspace"
)
RUNS_DIR = WORKSPACE_DIR / "runs"
REPLAY_TRACE_PATH = WORKSPACE_DIR / "replay_trace.json"
ACTIVE_STATE_PATH = WORKSPACE_DIR / "active_state.json"
PUBLIC_MODE = bool(os.getenv("VERCEL")) or os.getenv("FORGEMIND_PUBLIC_MODE", "").strip().lower() in (
    "1",
    "true",
    "yes",
)

app = FastAPI(title="ForgeMind: Autonomous AI Software Company", version="0.1.0")
_req_logger = logging.getLogger("forgemind.http")
if not _req_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _req_logger.addHandler(_handler)
    _req_logger.setLevel(logging.INFO)

_lock = threading.Lock()
_kill_event = threading.Event()
_job_running: bool = False
_active_state: ForgeState = create_initial_state()
_active_demo_mode: bool = False
_trace_snapshots: list[dict[str, Any]] = []
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_RATE_LIMIT_PER_MIN = 20


def _enforce_rate_limit(request: Request) -> None:
    """Lightweight sliding-window rate limit for mutating AI endpoints."""
    client_ip = (request.client.host if request.client else "unknown")
    now = time.monotonic()
    with _lock:
        bucket = _rate_buckets[client_ip]
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= _RATE_LIMIT_PER_MIN:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded (max 20 plan/build calls per minute).",
            )
        bucket.append(now)


def _require_localhost(request: Request) -> None:
    """Restrict sensitive local configuration routes to loopback clients in non-public mode."""
    if PUBLIC_MODE:
        raise HTTPException(
            status_code=403,
            detail="Updating GEMINI_API_KEY via HTTP is disabled when FORGEMIND_PUBLIC_MODE=true.",
        )
    host = (request.client.host if request.client else "").strip().lower()
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(
            status_code=403,
            detail="Updating GEMINI_API_KEY via HTTP is restricted to localhost.",
        )


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Attach security headers, X-Request-ID, timing header, and structured JSON access logs."""
    req_id = (request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12])[:32]
    t0 = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - t0) * 1000, 1)

    response.headers["X-Request-ID"] = req_id
    response.headers["X-Response-Time-Ms"] = str(duration_ms)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if PUBLIC_MODE:
        response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload")
    if request.url.path == "/api/preview":
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; "
            "base-uri 'none'; frame-ancestors 'self';"
        )
    if request.url.path not in ("/api/stream", "/health", "/favicon.ico"):
        _req_logger.info(
            json.dumps(
                {
                    "req_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                }
            )
        )
    return response


class PlanRequest(BaseModel):
    goal: str = Field(..., min_length=3, max_length=2000)
    token_ceiling: int = Field(default=25000, ge=500, le=500000)
    demo_mode: bool = Field(default=False)


class ApiKeyRequest(BaseModel):
    api_key: str = Field(..., min_length=10, max_length=300)


class PlanUpdateRequest(BaseModel):
    prd_md: str | None = None
    openapi_schema: str | None = None


class BuildRequest(BaseModel):
    inject_qa_bug: bool = Field(default=False)
    goal: str | None = None
    prd_md: str | None = None
    openapi_schema: str | None = None
    token_ceiling: int | None = Field(default=None, ge=500, le=500000)
    demo_mode: bool | None = None


def _is_killed() -> bool:
    return _kill_event.is_set()


def _sync_state(state: ForgeState) -> None:
    """Thread-safely copy working state into _active_state and persist to /tmp on Vercel."""
    global _active_state
    with _lock:
        if _kill_event.is_set():
            state["status"] = "halted"
        _active_state = copy.deepcopy(state)
        demo_flag = _active_demo_mode
        snap = copy.deepcopy(_active_state)
    if PUBLIC_MODE:
        try:
            _atomic_write_text(
                ACTIVE_STATE_PATH,
                json.dumps({"demo_mode": demo_flag, "state": snap}),
            )
        except OSError:
            pass


def _hydrate_active_state_if_idle() -> None:
    """Restore persisted active state from /tmp on serverless warm/cold transitions."""
    global _active_state, _active_demo_mode
    if not PUBLIC_MODE or not ACTIVE_STATE_PATH.exists():
        return
    with _lock:
        if _active_state.get("status") != "idle" or _active_state.get("prd_md"):
            return
    try:
        data = json.loads(ACTIVE_STATE_PATH.read_text(encoding="utf-8"))
        saved_state = data.get("state")
        if isinstance(saved_state, dict) and saved_state.get("goal"):
            with _lock:
                _active_state = saved_state  # type: ignore[assignment]
                _active_demo_mode = bool(data.get("demo_mode", False))
    except (OSError, json.JSONDecodeError):
        pass


def _snapshot_state(label: str, state: ForgeState) -> None:
    """Capture a lightweight snapshot for Offline Replay step-through."""
    with _lock:
        _trace_snapshots.append(
            {
                "label": label,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "state": copy.deepcopy(state),
            }
        )


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "run").lower()).strip("-")
    return (slug[:32] or "run")


def _attach_reports(state: ForgeState, prompt_check: dict[str, Any] | None = None) -> ForgeState:
    """Compute and attach security, ML complexity, spec drift, knapsack, and Trust Index."""
    sec = build_security_report(
        goal=state.get("goal", ""),
        files=state.get("files") or {},
        qa_status=state.get("status", "idle"),
        retry_count=int(state.get("retry_count", 0)),
        diffs=state.get("diffs") or [],
        prompt_check=prompt_check,
    )
    intel = build_intelligence_report(
        files=state.get("files") or {},
        openapi_schema=state.get("openapi_schema", ""),
        qa_status=state.get("status", "idle"),
        retry_count=int(state.get("retry_count", 0)),
        tokens_saved_pct=int(state.get("tokens_saved_pct", 0)),
        secret_findings_count=int(sec.get("secret_findings_count", 0)),
        prompt_risk_score=int(sec.get("prompt_check", {}).get("risk_score", 0)),
    )
    state["security_report"] = sec
    state["intelligence_report"] = intel
    state["trust_score"] = int(intel.get("trust", {}).get("score", 0))
    return state


def _save_replay_trace(state: ForgeState) -> None:
    """Persist completed ForgeState to workspace/replay_trace.json and workspace/runs/."""
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    with _lock:
        payload: dict[str, Any] = dict(copy.deepcopy(state))
        payload["saved_at"] = now.isoformat()
        payload["steps"] = copy.deepcopy(_trace_snapshots)
    raw = json.dumps(payload, indent=2)
    _atomic_write_text(REPLAY_TRACE_PATH, raw)

    run_id = f"{now.strftime('%Y%m%d_%H%M%S')}_{_slugify(state.get('goal', ''))}"
    _atomic_write_text(RUNS_DIR / f"{run_id}.json", raw)


def _build_plan_graph():
    """Compile LangGraph StateGraph for planning: CEO -> CTO."""

    def ceo_node(state: ForgeState) -> ForgeState:
        if _is_killed():
            state["status"] = "halted"
            return state
        state["status"] = "planning"
        _sync_state(state)
        try:
            state = run_ceo(state, kill_check=_is_killed)
        except Exception:
            _sync_state(state)
            raise
        _sync_state(state)
        _snapshot_state("AI CEO generated PRD.md", state)
        return state

    def cto_node(state: ForgeState) -> ForgeState:
        if _is_killed() or state.get("status") == "halted":
            state["status"] = "halted"
            return state
        try:
            state = run_cto(state, kill_check=_is_killed)
        except Exception:
            _sync_state(state)
            raise
        if _is_killed():
            state["status"] = "halted"
        else:
            state["status"] = "awaiting_approval"
        _sync_state(state)
        _snapshot_state("AI CTO locked OpenAPI.json contract", state)
        return state

    def after_ceo(state: ForgeState) -> str:
        return END if state.get("status") == "halted" or _is_killed() else "cto"

    graph = StateGraph(ForgeState)
    graph.add_node("ceo", ceo_node)
    graph.add_node("cto", cto_node)
    graph.add_edge(START, "ceo")
    graph.add_conditional_edges("ceo", after_ceo, {"cto": "cto", END: END})
    graph.add_edge("cto", END)
    return graph.compile()


def _build_execution_graph():
    """Compile LangGraph StateGraph for build & verify: Developers -> QA."""

    def developers_node(state: ForgeState) -> ForgeState:
        if _is_killed() or state.get("status") == "halted":
            state["status"] = "halted"
            return state
        state["status"] = "building"
        state["approved"] = True
        _sync_state(state)
        try:
            state = run_developers(state, kill_check=_is_killed)
        except Exception:
            _sync_state(state)
            raise
        _sync_state(state)
        _snapshot_state("AI Developers generated application files (1-hop AST sliced)", state)
        return state

    def qa_node(state: ForgeState) -> ForgeState:
        if _is_killed() or state.get("status") == "halted":
            state["status"] = "halted"
            return state
        state["status"] = "verifying"
        _sync_state(state)
        try:
            state = run_qa(state, kill_check=_is_killed)
        except Exception:
            _sync_state(state)
            raise
        _sync_state(state)
        _snapshot_state(
            f"Sandbox QA finished (status={state.get('status')}, retries={state.get('retry_count', 0)})",
            state,
        )
        return state

    def after_developers(state: ForgeState) -> str:
        return END if state.get("status") == "halted" or _is_killed() else "qa"

    graph = StateGraph(ForgeState)
    graph.add_node("developers", developers_node)
    graph.add_node("qa", qa_node)
    graph.add_edge(START, "developers")
    graph.add_conditional_edges("developers", after_developers, {"qa": "qa", END: END})
    graph.add_edge("qa", END)
    return graph.compile()


_plan_graph = _build_plan_graph()
_build_graph = _build_execution_graph()


@app.get("/", response_class=HTMLResponse)
def serve_index() -> HTMLResponse:
    """Serve the single-file ForgeMind 3-zone control interface."""
    if not STATIC_INDEX.exists():
        return HTMLResponse("<h1>static/index.html not found</h1>", status_code=404)
    return HTMLResponse(STATIC_INDEX.read_text(encoding="utf-8"))


@app.get("/health")
def health() -> dict[str, Any]:
    """Health check endpoint with runtime storage & mode diagnostics."""
    return {
        "ok": True,
        "public_mode": PUBLIC_MODE,
        "storage": storage_backend_name(),
    }


@app.get("/manifest.json")
def pwa_manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/icon.svg")
def pwa_icon_svg() -> FileResponse:
    return FileResponse(STATIC_DIR / "icon.svg", media_type="image/svg+xml")


@app.get("/icon-192.png")
def pwa_icon_192() -> FileResponse:
    return FileResponse(STATIC_DIR / "icon-192.png", media_type="image/png")


@app.get("/icon-512.png")
def pwa_icon_512() -> FileResponse:
    return FileResponse(STATIC_DIR / "icon-512.png", media_type="image/png")


@app.get("/sw.js")
def pwa_service_worker() -> FileResponse:
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


@app.get("/favicon.ico")
def favicon() -> Response:
    """Return empty response for favicon requests to keep server logs clean."""
    return Response(status_code=204)


@app.get("/api/config/status")
def api_config_status() -> dict[str, Any]:
    """Report whether GEMINI_API_KEY is configured without exposing the secret."""
    try:
        key = _get_api_key()
        return {
            "configured": True,
            "length": len(key),
            "public_mode": PUBLIC_MODE,
            "storage": storage_backend_name(),
        }
    except RuntimeError:
        return {
            "configured": False,
            "length": 0,
            "public_mode": PUBLIC_MODE,
            "storage": storage_backend_name(),
        }


@app.post("/api/config/key")
def api_config_set_key(req: ApiKeyRequest, request: Request) -> dict[str, Any]:
    """Save GEMINI_API_KEY locally to .env (localhost only, never returned in response)."""
    _require_localhost(request)
    clean = req.api_key.strip()
    if clean == "your_google_ai_studio_key_here":
        raise HTTPException(status_code=400, detail="Please enter a real Google AI Studio API key.")

    lines: list[str] = []
    found = False
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                lines.append(f"GEMINI_API_KEY={clean}")
                found = True
            else:
                lines.append(line)
    if not found:
        lines.append(f"GEMINI_API_KEY={clean}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Clear prior missing-key error if present
    with _lock:
        if "GEMINI_API_KEY" in (_active_state.get("error") or ""):
            _active_state["error"] = ""
            if _active_state.get("status") == "error":
                _active_state["status"] = "idle"

    return {"configured": True, "length": len(clean)}


@app.get("/api/playbook")
def api_playbook(q: str = "") -> dict[str, Any]:
    """Return locally persisted QA fixes; if ?q= is provided, rank by TF-IDF cosine similarity."""
    entries = load_playbook()
    if q and q.strip():
        matches = retrieve_similar_fixes(q.strip(), entries, top_k=5)
        return {"count": len(entries), "query": q.strip(), "matches": matches, "entries": entries}
    return {"count": len(entries), "entries": entries}


@app.get("/api/report")
def api_report() -> dict[str, Any]:
    """Return computed cybersecurity, ML complexity, spec drift, knapsack, and Trust Index."""
    _hydrate_active_state_if_idle()
    with _lock:
        return {
            "trust_score": int(_active_state.get("trust_score", 0)),
            "security_report": copy.deepcopy(_active_state.get("security_report") or {}),
            "intelligence_report": copy.deepcopy(_active_state.get("intelligence_report") or {}),
        }


@app.get("/api/stream")
async def api_stream(request: Request) -> StreamingResponse:
    """Server-Sent Events stream pushing ForgeState changes in real time."""

    async def event_gen():
        last_payload = ""
        started = time.monotonic()
        max_stream_s = 25.0 if os.getenv("VERCEL") else float("inf")
        while True:
            if await request.is_disconnected():
                break
            if time.monotonic() - started > max_stream_s:
                break
            with _lock:
                payload = json.dumps(_active_state)
            if payload != last_payload:
                last_payload = payload
                yield f"data: {payload}\n\n"
            await asyncio.sleep(0.35)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.post("/api/plan/update")
def api_plan_update(req: PlanUpdateRequest) -> dict[str, Any]:
    """Allow human-in-the-loop editing of PRD.md and OpenAPI.json before approval."""
    if req.openapi_schema is not None:
        try:
            json.loads(req.openapi_schema)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid OpenAPI.json syntax (line {exc.lineno}, col {exc.colno}): {exc.msg}",
            ) from exc

    with _lock:
        if _active_state.get("status") != "awaiting_approval":
            raise HTTPException(
                status_code=400,
                detail="Plan edits are only allowed while status='awaiting_approval'.",
            )
        if req.prd_md is not None:
            _active_state["prd_md"] = req.prd_md
        if req.openapi_schema is not None:
            _active_state["openapi_schema"] = req.openapi_schema
        _attach_reports(_active_state)
        snapshot = copy.deepcopy(_active_state)
    _snapshot_state("Human edited PRD.md / OpenAPI.json contract", snapshot)
    return snapshot


@app.get("/api/state")
def get_state() -> dict[str, Any]:
    """Return the current active ForgeState (used for live UI polling)."""
    _hydrate_active_state_if_idle()
    with _lock:
        return copy.deepcopy(_active_state)


@app.post("/api/plan")
def api_plan(req: PlanRequest, request: Request) -> dict[str, Any]:
    """Run CEO -> CTO planning pipeline and pause at awaiting_approval."""
    _enforce_rate_limit(request)
    global _active_state, _trace_snapshots, _active_demo_mode, _job_running

    prompt_check = check_prompt_injection(req.goal)
    if not prompt_check["safe"]:
        raise HTTPException(
            status_code=400,
            detail=f"Security guardrail blocked goal (risk={prompt_check['risk_score']}/100): {', '.join(prompt_check['flags'])}",
        )

    with _lock:
        if _job_running:
            raise HTTPException(
                status_code=409,
                detail="Another plan or build job is already running. Wait or trigger Kill-Switch.",
            )
        _job_running = True

    _kill_event.clear()

    initial = create_initial_state(goal=req.goal.strip(), token_ceiling=int(req.token_ceiling))
    initial["status"] = "planning"
    initial["security_report"] = {"prompt_check": prompt_check}
    with _lock:
        _active_state = copy.deepcopy(initial)
        _active_demo_mode = bool(req.demo_mode)
        _trace_snapshots = []
    _snapshot_state(
        f"Goal submitted ({'DEMO MODE' if req.demo_mode else 'LIVE GEMINI'})",
        initial,
    )

    try:
        if req.demo_mode:
            result = run_demo_plan(initial, kill_check=_is_killed, on_update=_sync_state)
            _snapshot_state("Demo CEO/CTO locked PRD.md and OpenAPI.json", result)
        else:
            result = _plan_graph.invoke(initial)
        _attach_reports(result, prompt_check=prompt_check)
        _sync_state(result)
        return copy.deepcopy(_active_state)
    except RuntimeError as exc:
        err_msg = str(exc)
        with _lock:
            _active_state["error"] = err_msg
            if _kill_event.is_set() or "KILLED" in err_msg or "BUDGET EXCEEDED" in err_msg:
                _active_state["status"] = "halted"
            else:
                _active_state["status"] = "error"
            return copy.deepcopy(_active_state)
    except Exception as exc:
        with _lock:
            _active_state["error"] = str(exc)
            _active_state["status"] = "error"
            return copy.deepcopy(_active_state)
    finally:
        with _lock:
            _job_running = False


@app.post("/api/eval")
def api_eval(request: Request) -> dict[str, Any]:
    """Run an automated 3-goal evaluation benchmark without mutating active state."""
    _enforce_rate_limit(request)
    benchmark_goals = [
        "Build a Student Attendance Tracker with present/absent toggles and CSV export.",
        "Build a Roommate Expense Splitter with shared balances and CSV export.",
        "Build a Pomodoro Study Timer with session log and CSV export.",
    ]
    results: list[dict[str, Any]] = []
    t_total = time.perf_counter()

    for goal in benchmark_goals:
        t0 = time.perf_counter()
        s = create_initial_state(goal=goal, token_ceiling=25000)
        p_check = check_prompt_injection(goal)
        s = run_demo_plan(s)
        s = run_demo_build(s)
        _attach_reports(s, prompt_check=p_check)
        results.append(
            {
                "goal": goal,
                "status": s.get("status"),
                "duration_s": round(time.perf_counter() - t0, 2),
                "ast_saved_pct": int(s.get("tokens_saved_pct", 0)),
                "spec_coverage_pct": int(s.get("intelligence_report", {}).get("spec_drift", {}).get("coverage_pct", 0)),
                "trust_score": int(s.get("trust_score", 0)),
                "retries": int(s.get("retry_count", 0)),
                "files_count": len(s.get("files") or {}),
            }
        )

    n = max(1, len(results))
    passed = sum(1 for r in results if r["status"] == "done")
    return {
        "benchmark_count": len(results),
        "pass_rate_pct": int(round((passed / n) * 100)),
        "avg_ast_saved_pct": round(sum(r["ast_saved_pct"] for r in results) / n, 1),
        "avg_spec_coverage_pct": round(sum(r["spec_coverage_pct"] for r in results) / n, 1),
        "avg_trust_score": round(sum(r["trust_score"] for r in results) / n, 1),
        "total_duration_s": round(time.perf_counter() - t_total, 2),
        "results": results,
    }


@app.post("/api/build")
def api_build(request: Request, req: BuildRequest | None = None) -> dict[str, Any]:
    """Run Developers -> QA (bounded <= 3 retries) with stateless Vercel fallback."""
    _enforce_rate_limit(request)
    _hydrate_active_state_if_idle()
    global _job_running, _active_demo_mode
    inject_bug = bool(req.inject_qa_bug) if req else False
    with _lock:
        if _job_running:
            raise HTTPException(
                status_code=409,
                detail="Another plan or build job is already running. Wait or trigger Kill-Switch.",
            )
        current = copy.deepcopy(_active_state)
        use_demo = _active_demo_mode

        # Stateless serverless fallback: hydrate from client-provided approved plan if cold instance is idle
        if (
            current.get("status") != "awaiting_approval"
            and req is not None
            and req.openapi_schema
            and req.prd_md
            and req.goal
        ):
            p_check = check_prompt_injection(req.goal)
            if not p_check["safe"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Security guardrail blocked goal (risk={p_check['risk_score']}/100).",
                )
            try:
                json.loads(req.openapi_schema)
            except json.JSONDecodeError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid OpenAPI.json: {exc.msg}") from exc
            current = create_initial_state(
                goal=req.goal.strip(),
                token_ceiling=int(req.token_ceiling or 25000),
            )
            current["prd_md"] = req.prd_md
            current["openapi_schema"] = req.openapi_schema
            current["status"] = "awaiting_approval"
            if req.demo_mode is not None:
                use_demo = bool(req.demo_mode)
                _active_demo_mode = use_demo

        if current.get("status") != "awaiting_approval":
            raise HTTPException(
                status_code=400,
                detail=f"Build requires status='awaiting_approval' (current='{current.get('status')}').",
            )
        if not current.get("openapi_schema"):
            raise HTTPException(status_code=400, detail="Missing OpenAPI contract. Run /api/plan first.")
        _job_running = True

    _kill_event.clear()
    current["status"] = "building"
    current["approved"] = True
    current["error"] = ""
    _sync_state(current)

    try:
        if use_demo:
            result = run_demo_build(current, kill_check=_is_killed, on_update=_sync_state)
            _snapshot_state(
                f"Demo build + real Bandit/unittest QA finished (status={result.get('status')}, retries={result.get('retry_count', 0)})",
                result,
            )
        else:
            def _live_dev_then_optional_bug(state: ForgeState) -> ForgeState:
                state = run_developers(state, kill_check=_is_killed)
                if inject_bug and "routes.py" in state.get("files", {}):
                    state["files"]["routes.py"] = (
                        state["files"]["routes.py"].rstrip()
                        + '\n\n\ndef _forgemind_security_probe(expr: str = "1+1"):\n'
                        + "    return eval(expr)  # injected for QA Bandit self-heal test\n"
                    )
                    logs = list(state.get("ast_logs") or [])
                    logs.append("[QA] Injected intentional eval() defect into routes.py for live Bandit self-heal demo")
                    state["ast_logs"] = logs
                _sync_state(state)
                return state

            if inject_bug:
                current = _live_dev_then_optional_bug(current)
                _snapshot_state("AI Developers generated files + injected QA test defect", current)
                current = run_qa(current, kill_check=_is_killed)
                _snapshot_state(
                    f"Sandbox QA finished (status={current.get('status')}, retries={current.get('retry_count', 0)})",
                    current,
                )
                result = current
            else:
                result = _build_graph.invoke(current)
        _attach_reports(result)
        _sync_state(result)
        if result.get("status") in ("done", "error", "halted"):
            _save_replay_trace(result)
        return copy.deepcopy(_active_state)
    except RuntimeError as exc:
        err_msg = str(exc)
        with _lock:
            _active_state["error"] = err_msg
            if _kill_event.is_set() or "KILLED" in err_msg or "BUDGET EXCEEDED" in err_msg:
                _active_state["status"] = "halted"
            else:
                _active_state["status"] = "error"
            snapshot = copy.deepcopy(_active_state)
        _save_replay_trace(snapshot)
        return snapshot
    except Exception as exc:
        with _lock:
            _active_state["error"] = str(exc)
            _active_state["status"] = "error"
            snapshot = copy.deepcopy(_active_state)
        _save_replay_trace(snapshot)
        return snapshot
    finally:
        with _lock:
            _job_running = False


@app.post("/api/kill")
def api_kill() -> dict[str, Any]:
    """Immediately engage the kill-switch and halt active execution."""
    _kill_event.set()
    with _lock:
        _active_state["status"] = "halted"
        if not _active_state.get("error"):
            _active_state["error"] = "Kill-switch engaged by operator."
        return copy.deepcopy(_active_state)


@app.get("/api/replay")
def api_replay() -> JSONResponse:
    """Return workspace/replay_trace.json for Offline Replay mode."""
    if not REPLAY_TRACE_PATH.exists():
        return JSONResponse(
            status_code=404,
            content={"detail": "No saved replay trace found at workspace/replay_trace.json."},
        )
    try:
        data = json.loads(REPLAY_TRACE_PATH.read_text(encoding="utf-8"))
        return JSONResponse(content=data)
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read replay trace: {exc}") from exc


@app.get("/api/runs")
def api_list_runs() -> dict[str, Any]:
    """List saved historical runs in workspace/runs/ (newest first)."""
    if not RUNS_DIR.exists():
        return {"runs": []}
    items: list[dict[str, Any]] = []
    for path in sorted(RUNS_DIR.glob("*.json"), reverse=True)[:30]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            items.append(
                {
                    "id": path.stem,
                    "goal": (data.get("goal") or "")[:80],
                    "status": data.get("status", "unknown"),
                    "saved_at": data.get("saved_at", ""),
                    "tokens_saved_pct": int(data.get("tokens_saved_pct", 0)),
                    "token_used": int(data.get("token_used", 0)),
                    "file_count": len(data.get("files") or {}),
                }
            )
        except (json.JSONDecodeError, OSError):
            continue
    return {"runs": items}


@app.get("/api/runs/{run_id}")
def api_get_run(run_id: str) -> JSONResponse:
    """Load a specific saved run trace from workspace/runs/ safely."""
    safe_id = Path(run_id).name
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,80}", safe_id):
        raise HTTPException(status_code=400, detail="Invalid run ID.")
    target = (RUNS_DIR / f"{safe_id}.json").resolve()
    if RUNS_DIR.resolve() not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail="Saved run not found.")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return JSONResponse(content=data)
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read run trace: {exc}") from exc


@app.get("/api/preview", response_class=HTMLResponse)
def api_preview() -> HTMLResponse:
    """Serve the generated index.html or a clean placeholder page."""
    _hydrate_active_state_if_idle()
    with _lock:
        html = _active_state.get("files", {}).get("index.html", "")
        status = _active_state.get("status", "idle")
        goal = _active_state.get("goal", "")

    if html and html.strip():
        return HTMLResponse(content=html)

    placeholder = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>ForgeMind Preview</title>
<style>
  body {{
    margin: 0;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    background: #f8fafc;
    color: #334155;
    display: flex;
    align-items: center;
    justify-content: center;
    height: 100vh;
    padding: 24px;
    box-sizing: border-box;
  }}
  .box {{
    max-width: 340px;
    background: #ffffff;
    border: 1px solid #cbd5e1;
    padding: 20px;
  }}
  .tag {{
    display: inline-block;
    font-size: 11px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #1d4ed8;
    border: 1px solid #bfdbfe;
    background: #eff6ff;
    padding: 2px 6px;
    margin-bottom: 10px;
  }}
  h2 {{
    font-size: 14px;
    margin: 0 0 8px 0;
    color: #0f172a;
  }}
  p {{
    font-size: 12px;
    line-height: 1.5;
    margin: 0;
    color: #64748b;
  }}
</style>
</head>
<body>
  <div class="box">
    <div class="tag">STATUS: {status}</div>
    <h2>No build preview yet</h2>
    <p>{'Current goal queued. Approve the plan and build to render index.html here.' if goal else 'Submit a product goal in Zone 1, generate the plan, then click Approve &amp; Build.'}</p>
  </div>
</body>
</html>"""
    return HTMLResponse(content=placeholder)


@app.get("/api/export")
def api_export() -> Response:
    """Package PRD.md, OpenAPI.json, generated files, README.md, and requirements.txt."""
    _hydrate_active_state_if_idle()
    with _lock:
        goal = _active_state.get("goal", "")
        prd_md = _active_state.get("prd_md", "")
        openapi_schema = _active_state.get("openapi_schema", "")
        files = dict(_active_state.get("files") or {})
        status = _active_state.get("status", "idle")
        tokens_used = int(_active_state.get("token_used", 0))
        saved_pct = int(_active_state.get("tokens_saved_pct", 0))
        retries = int(_active_state.get("retry_count", 0))
        sec_report = copy.deepcopy(_active_state.get("security_report") or {})
        intel_report = copy.deepcopy(_active_state.get("intelligence_report") or {})
        trust_score = int(_active_state.get("trust_score", 0))

    if not prd_md and not openapi_schema and not files:
        raise HTTPException(status_code=400, detail="Nothing to export yet. Generate a plan or build first.")

    if not sec_report:
        sec_report = build_security_report(goal, files, status, retries, [])

    generated_list = "\n".join(f"- `{name}`" for name in sorted(files.keys())) or "- (none)"
    bundle_readme = (
        "# ForgeMind Generated Project\n\n"
        f"**Goal:** {goal}\n\n"
        "## Build Summary\n"
        f"- **QA Status:** `{status}` (`py_compile` + `bandit` + `unittest`)\n"
        f"- **ForgeMind Trust Index:** `{trust_score} / 100`\n"
        f"- **AST Context Saved:** `{saved_pct}%`\n"
        f"- **Tokens Used:** `{tokens_used}`\n"
        f"- **QA Self-Heal Retries:** `{retries} / 3`\n\n"
        "## Included Files\n"
        f"{generated_list}\n"
        "- `PRD.md`\n"
        "- `OpenAPI.json`\n"
        "- `SECURITY_REPORT.json`\n"
        "- `requirements.txt`\n\n"
        "## Quick Run\n"
        "1. Open `index.html` directly in your browser for the standalone UI preview.\n"
        "2. To run the backend router: `pip install -r requirements.txt` and mount `router` from `routes.py` in a FastAPI app.\n"
    )
    bundle_reqs = "fastapi\nuvicorn\npydantic\n"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.md", bundle_readme)
        zf.writestr(
            "SECURITY_REPORT.json",
            json.dumps({"trust_score": trust_score, "security": sec_report, "intelligence": intel_report}, indent=2),
        )
        if "requirements.txt" not in files:
            zf.writestr("requirements.txt", bundle_reqs)
        if prd_md:
            zf.writestr("PRD.md", prd_md)
        if openapi_schema:
            zf.writestr("OpenAPI.json", openapi_schema)
        for filename, content in sorted(files.items()):
            safe_name = filename.replace("\\", "/").lstrip("/")
            if ".." in Path(safe_name).parts:
                safe_name = Path(safe_name).name
            zf.writestr(safe_name, content or "")

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="forgemind_bundle.zip"'},
    )
