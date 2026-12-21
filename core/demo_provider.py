"""Explicit Demo Mode pipeline (used ONLY when operator selects Demo Mode without an API key).

Runs ForgeMind's real AST slicer, real Windows py_compile + Bandit sandbox,
real unified-diff QA self-healing loop, real playbook memory, and real replay trace.
"""

from __future__ import annotations

import difflib
import html as html_lib
import json
import time
from typing import Callable

from core.ast_slicer import build_1hop_slice
from core.intelligence import retrieve_similar_fixes
from core.playbook import load_playbook, record_fix
from core.sandbox import run_sandbox_checks
from state import ForgeState


def _derive_title(goal: str) -> str:
    clean = " ".join((goal or "").strip().split())
    if not clean:
        return "Student Attendance Tracker"
    lower = clean.lower()
    if "attendance" in lower:
        return "Student Attendance Tracker"
    words = clean.split()[:6]
    return " ".join(words).rstrip(".,;:")


def _charge_tokens(state: ForgeState, est: int) -> None:
    ceiling = int(state.get("token_ceiling", 25000))
    used = int(state.get("token_used", 0))
    if used + est > ceiling:
        raise RuntimeError("BUDGET EXCEEDED: Token ceiling kill-switch triggered.")
    state["token_used"] = used + est


def run_demo_plan(
    state: ForgeState,
    kill_check: Callable[[], bool] | None = None,
    on_update: Callable[[ForgeState], None] | None = None,
) -> ForgeState:
    """Simulate CEO -> CTO planning while enforcing the token ceiling and kill-switch."""
    goal = state.get("goal", "").strip()
    title = _derive_title(goal)

    if kill_check and kill_check():
        raise RuntimeError("KILLED: Kill-switch active; aborted before Demo CEO.")

    state["status"] = "planning"
    if on_update:
        on_update(state)
    time.sleep(0.25)

    _charge_tokens(state, 420)
    metrics = list(state.get("agent_metrics") or [])
    metrics.append({"role": "ceo", "model": "demo-simulated", "duration_s": 0.25, "tokens": 420, "status": "ok"})
    state["agent_metrics"] = metrics
    state["prd_md"] = (
        f"# {title} — PRD (DEMO MODE)\n\n"
        f"> Note: Generated in explicit **Demo Mode** (no Gemini API key configured).\n\n"
        f"## Overview\n"
        f"{title} addresses the goal: *{goal}*. "
        f"It ships as a clean 4-file FastAPI + standalone vanilla HTML prototype with zero external dependencies.\n\n"
        f"## User Stories\n"
        f"- **US-1:** As an operator, I want to add and manage records quickly so that data stays accurate.\n"
        f"  - AC1: Adding a record validates non-empty fields.\n"
        f"  - AC2: Updates immediately refresh summary counts.\n"
        f"- **US-2:** As an operator, I want to toggle item status so that daily progress is tracked live.\n"
        f"  - AC1: Status switches persist in local state.\n"
        f"  - AC2: Totals recalculate without page reload.\n"
        f"- **US-3:** As an operator, I want to export records as CSV so that I can share reports offline.\n"
        f"  - AC1: CSV download includes headers and escaped cells.\n"
        f"  - AC2: Works purely client-side and via backend `/api/records/export`.\n\n"
        f"## Non-Functional Requirements\n"
        f"- Security: No `eval`, `exec`, `pickle`, or `subprocess` with `shell=True`.\n"
        f"- Validation: Pydantic v2 models enforce request/response contracts.\n"
        f"- Responsiveness: Works cleanly in narrow side-by-side preview frames.\n\n"
        f"## Out of Scope\n"
        f"- Multi-tenant user authentication.\n"
        f"- External cloud database provisioning.\n"
    )
    if on_update:
        on_update(state)
    time.sleep(0.25)

    if kill_check and kill_check():
        raise RuntimeError("KILLED: Kill-switch active; aborted before Demo CTO.")

    _charge_tokens(state, 610)
    metrics = list(state.get("agent_metrics") or [])
    metrics.append({"role": "cto", "model": "demo-simulated", "duration_s": 0.25, "tokens": 610, "status": "ok"})
    state["agent_metrics"] = metrics
    contract = {
        "openapi": "3.1.0",
        "info": {"title": f"{title} API (DEMO MODE)", "version": "0.1.0"},
        "x_file_ownership": {
            "models.py": "Dataclass records + in-memory CRUD store",
            "schemas.py": "Pydantic v2 request/response contracts",
            "routes.py": "FastAPI APIRouter endpoints + CSV export",
            "index.html": "Standalone interactive UI with localStorage + CSV download",
        },
        "paths": {
            "/api/records": {
                "get": {"summary": "List all records", "responses": {"200": {"description": "Array of records"}}},
                "post": {"summary": "Create a record", "responses": {"201": {"description": "Created record"}}},
            },
            "/api/records/{record_id}/toggle": {
                "patch": {"summary": "Toggle record status", "responses": {"200": {"description": "Updated record"}}}
            },
            "/api/records/export": {
                "get": {"summary": "Export records as CSV", "responses": {"200": {"description": "text/csv download"}}}
            },
        },
        "components": {
            "schemas": {
                "RecordCreate": {"name": "str", "group": "str", "present": "bool = True"},
                "RecordResponse": {"id": "int", "name": "str", "group": "str", "present": "bool"},
            }
        },
    }
    state["openapi_schema"] = json.dumps(contract, indent=2)
    state["status"] = "awaiting_approval"
    if on_update:
        on_update(state)
    return state


def _demo_models_py() -> str:
    return '''"""In-memory data model and CRUD helpers for ForgeMind Demo App."""

from dataclasses import dataclass, asdict


@dataclass
class AttendanceRecord:
    id: int
    name: str
    group: str
    present: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


_STORE: list[AttendanceRecord] = [
    AttendanceRecord(id=1, name="Aarav Sharma", group="CS-101", present=True),
    AttendanceRecord(id=2, name="Diya Patel", group="CS-101", present=True),
    AttendanceRecord(id=3, name="Rohan Nair", group="CS-101", present=False),
]
_NEXT_ID = 4


def list_records() -> list[AttendanceRecord]:
    return list(_STORE)


def add_record(name: str, group: str, present: bool = True) -> AttendanceRecord:
    global _NEXT_ID
    rec = AttendanceRecord(id=_NEXT_ID, name=name.strip(), group=group.strip() or "CS-101", present=present)
    _NEXT_ID += 1
    _STORE.append(rec)
    return rec


def toggle_record(record_id: int) -> AttendanceRecord | None:
    for rec in _STORE:
        if rec.id == record_id:
            rec.present = not rec.present
            return rec
    return None
'''


def _demo_schemas_py() -> str:
    return '''"""Pydantic v2 request and response schemas."""

from pydantic import BaseModel, Field


class RecordCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    group: str = Field(default="CS-101", max_length=40)
    present: bool = Field(default=True)


class RecordResponse(BaseModel):
    id: int
    name: str
    group: str
    present: bool
'''


def _demo_routes_py_buggy() -> str:
    # Intentional Bandit B307 issue (eval) to demonstrate real sandbox detection + QA self-healing!
    return '''"""FastAPI routes for records and CSV export."""

import csv
import io

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from models import add_record, list_records, toggle_record
from schemas import RecordCreate, RecordResponse

router = APIRouter(prefix="/api/records", tags=["records"])


@router.get("", response_model=list[RecordResponse])
def get_records() -> list[RecordResponse]:
    return [RecordResponse(**r.to_dict()) for r in list_records()]


@router.post("", response_model=RecordResponse, status_code=201)
def create_record(payload: RecordCreate) -> RecordResponse:
    rec = add_record(name=payload.name, group=payload.group, present=payload.present)
    return RecordResponse(**rec.to_dict())


@router.patch("/{record_id}/toggle", response_model=RecordResponse)
def flip_status(record_id: int) -> RecordResponse:
    rec = toggle_record(record_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Record not found")
    return RecordResponse(**rec.to_dict())


@router.get("/export")
def export_csv(limit_expr: str = "1000") -> StreamingResponse:
    max_rows = int(eval(limit_expr))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Name", "Group", "Status"])
    for r in list_records()[:max_rows]:
        writer.writerow([r.id, r.name, r.group, "Present" if r.present else "Absent"])
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=attendance.csv"},
    )
'''


def _demo_routes_py_fixed() -> str:
    return '''"""FastAPI routes for records and CSV export."""

import csv
import io

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from models import add_record, list_records, toggle_record
from schemas import RecordCreate, RecordResponse

router = APIRouter(prefix="/api/records", tags=["records"])


@router.get("", response_model=list[RecordResponse])
def get_records() -> list[RecordResponse]:
    return [RecordResponse(**r.to_dict()) for r in list_records()]


@router.post("", response_model=RecordResponse, status_code=201)
def create_record(payload: RecordCreate) -> RecordResponse:
    rec = add_record(name=payload.name, group=payload.group, present=payload.present)
    return RecordResponse(**rec.to_dict())


@router.patch("/{record_id}/toggle", response_model=RecordResponse)
def flip_status(record_id: int) -> RecordResponse:
    rec = toggle_record(record_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Record not found")
    return RecordResponse(**rec.to_dict())


@router.get("/export")
def export_csv(max_rows: int = Query(default=1000, ge=1, le=10000)) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Name", "Group", "Status"])
    for r in list_records()[:max_rows]:
        writer.writerow([r.id, r.name, r.group, "Present" if r.present else "Absent"])
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=attendance.csv"},
    )
'''


def _demo_index_html(title: str) -> str:
    safe_title = html_lib.escape(title)
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{safe_title}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 16px;
    background: #f8fafc;
    color: #0f172a;
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 13px;
  }}
  .demo-note {{
    font-family: Consolas, ui-monospace, monospace;
    font-size: 10.5px;
    color: #b45309;
    background: #fffbeb;
    border: 1px solid #fcd34d;
    padding: 5px 8px;
    margin-bottom: 12px;
  }}
  .header {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;
  }}
  h1 {{ margin: 0; font-size: 16px; }}
  .stats {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
    margin-bottom: 12px;
  }}
  .stat {{
    background: #fff;
    border: 1px solid #cbd5e1;
    padding: 8px;
    font-family: Consolas, ui-monospace, monospace;
  }}
  .stat .label {{ font-size: 10px; color: #64748b; text-transform: uppercase; }}
  .stat .val {{ font-size: 18px; font-weight: 700; margin-top: 2px; }}
  form {{
    display: grid;
    grid-template-columns: 1fr 90px auto;
    gap: 6px;
    margin-bottom: 12px;
  }}
  input, button {{
    border: 1px solid #cbd5e1;
    background: #fff;
    padding: 7px 8px;
    font-size: 12px;
    border-radius: 0;
  }}
  button {{
    font-family: Consolas, ui-monospace, monospace;
    font-weight: 600;
    cursor: pointer;
  }}
  .btn-blue {{
    background: #1d4ed8;
    border-color: #1d4ed8;
    color: #fff;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    background: #fff;
    border: 1px solid #cbd5e1;
  }}
  th, td {{
    padding: 8px;
    border-bottom: 1px solid #e2e8f0;
    text-align: left;
    font-size: 12px;
  }}
  th {{
    background: #f1f5f9;
    font-family: Consolas, ui-monospace, monospace;
    font-size: 10.5px;
    text-transform: uppercase;
    color: #475569;
  }}
  .present {{ color: #047857; font-weight: 700; font-family: Consolas, monospace; }}
  .absent {{ color: #b91c1c; font-weight: 700; font-family: Consolas, monospace; }}
</style>
</head>
<body>
  <div class="demo-note">DEMO MODE BUILD — Add your Gemini API key to generate live AI-authored apps.</div>
  <div class="header">
    <h1>{safe_title}</h1>
    <button id="csvBtn" type="button">Export CSV</button>
  </div>
  <div class="stats">
    <div class="stat"><div class="label">Total</div><div class="val" id="totalVal">0</div></div>
    <div class="stat"><div class="label">Present</div><div class="val" id="presentVal" style="color:#047857">0</div></div>
    <div class="stat"><div class="label">Absent</div><div class="val" id="absentVal" style="color:#b91c1c">0</div></div>
  </div>
  <form id="addForm">
    <input id="nameIn" type="text" placeholder="Student / item name" required />
    <input id="groupIn" type="text" placeholder="Group" value="CS-101" />
    <button class="btn-blue" type="submit">Add</button>
  </form>
  <table>
    <thead><tr><th>Name</th><th>Group</th><th>Status</th><th>Action</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
<script>
  const KEY = "forgemind_demo_records_v1";
  const defaults = [
    {{ id: 1, name: "Aarav Sharma", group: "CS-101", present: true }},
    {{ id: 2, name: "Diya Patel", group: "CS-101", present: true }},
    {{ id: 3, name: "Rohan Nair", group: "CS-101", present: false }}
  ];
  let records = defaults;
  try {{
    const saved = JSON.parse(localStorage.getItem(KEY) || "null");
    if (Array.isArray(saved) && saved.length) records = saved;
  }} catch (_) {{}}

  function persist() {{
    try {{ localStorage.setItem(KEY, JSON.stringify(records)); }} catch (_) {{}}
  }}

  function render() {{
    const tbody = document.getElementById("rows");
    tbody.innerHTML = "";
    let p = 0;
    records.forEach((r) => {{
      if (r.present) p++;
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${{r.name}}</td><td>${{r.group}}</td><td class="${{r.present ? 'present' : 'absent'}}">${{r.present ? 'PRESENT' : 'ABSENT'}}</td><td><button type="button" data-id="${{r.id}}">Toggle</button></td>`;
      tr.querySelector("button").addEventListener("click", () => {{
        r.present = !r.present;
        persist();
        render();
      }});
      tbody.appendChild(tr);
    }});
    document.getElementById("totalVal").textContent = records.length;
    document.getElementById("presentVal").textContent = p;
    document.getElementById("absentVal").textContent = records.length - p;
  }}

  document.getElementById("addForm").addEventListener("submit", (e) => {{
    e.preventDefault();
    const name = document.getElementById("nameIn").value.trim();
    const group = document.getElementById("groupIn").value.trim() || "CS-101";
    if (!name) return;
    records.push({{ id: Date.now(), name, group, present: true }});
    document.getElementById("nameIn").value = "";
    persist();
    render();
  }});

  document.getElementById("csvBtn").addEventListener("click", () => {{
    const esc = (v) => '"' + String(v).replace(/"/g, '""') + '"';
    const lines = ["Name,Group,Status", ...records.map((r) => [esc(r.name), esc(r.group), r.present ? "Present" : "Absent"].join(","))];
    const blob = new Blob([lines.join("\\n")], {{ type: "text/csv;charset=utf-8;" }});
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "attendance.csv";
    a.click();
    URL.revokeObjectURL(url);
  }});

  render();
</script>
</body>
</html>'''


def run_demo_build(
    state: ForgeState,
    kill_check: Callable[[], bool] | None = None,
    on_update: Callable[[ForgeState], None] | None = None,
) -> ForgeState:
    """Run demo file generation + real AST slicing + real Bandit scan + real self-healing diff."""
    title = _derive_title(state.get("goal", ""))
    files: dict[str, str] = {}
    ast_logs: list[str] = []
    diffs: list[str] = []
    saved_samples: list[int] = []

    steps = [
        ("models.py", [], _demo_models_py(), 360),
        ("schemas.py", ["models.py"], _demo_schemas_py(), 280),
        ("routes.py", ["models.py", "schemas.py"], _demo_routes_py_buggy(), 480),
        ("index.html", [], _demo_index_html(title), 540),
        (
            "test_smoke.py",
            ["models.py"],
            '''"""Automated unittest smoke test executed inside ForgeMind sandbox."""

import unittest
from models import add_record, list_records, toggle_record


class SmokeTestAttendance(unittest.TestCase):
    def test_add_and_toggle(self) -> None:
        before = len(list_records())
        rec = add_record("Test Student", "CS-999", True)
        self.assertEqual(len(list_records()), before + 1)
        flipped = toggle_record(rec.id)
        self.assertIsNotNone(flipped)
        self.assertFalse(flipped.present)


if __name__ == "__main__":
    unittest.main()
''',
            180,
        ),
    ]

    state["status"] = "building"
    state["approved"] = True
    if on_update:
        on_update(state)

    for fname, deps, content, cost in steps:
        if kill_check and kill_check():
            raise RuntimeError("KILLED: Kill-switch active; aborted during Demo build.")
        _charge_tokens(state, cost)
        _, saved_pct, logs = build_1hop_slice(fname, files, declared_deps=deps)
        ast_logs.extend(logs)
        if files:
            saved_samples.append(saved_pct)
        files[fname] = content
        state["files"] = dict(files)
        state["ast_logs"] = list(ast_logs)
        metrics = list(state.get("agent_metrics") or [])
        metrics.append({"role": "dev", "model": f"demo:{fname}", "duration_s": 0.2, "tokens": cost, "status": "ok"})
        state["agent_metrics"] = metrics
        if saved_samples:
            state["tokens_saved_pct"] = int(round(sum(saved_samples) / len(saved_samples)))
        if on_update:
            on_update(state)
        time.sleep(0.2)

    # Real Sandbox + Bandit + unittest verification & self-healing retry
    state["status"] = "verifying"
    if on_update:
        on_update(state)

    existing_playbook = load_playbook()
    first_check = run_sandbox_checks(files)
    if not first_check["ok"]:
        state["retry_count"] = 1
        _charge_tokens(state, 310)
        similar = retrieve_similar_fixes(
            f"{first_check['stage']} routes.py {first_check['error']}",
            existing_playbook,
            top_k=3,
        )
        if similar:
            state["playbook_hits"] = int(state.get("playbook_hits", 0)) + 1
            ast_logs.append(
                f"[QA] TF-IDF Playbook hit #{state['playbook_hits']} for [{first_check['stage']}] routes.py (top similarity={similar[0]['similarity']:.2f})"
            )
        _, _, qa_logs = build_1hop_slice("routes.py", files)
        ast_logs.append(f"[QA] Repair attempt 1/3 targeting routes.py ({first_check['stage']})")
        ast_logs.extend(qa_logs)
        state["ast_logs"] = list(ast_logs)

        old_code = files["routes.py"]
        new_code = _demo_routes_py_fixed()
        diff_lines = list(
            difflib.unified_diff(
                old_code.splitlines(),
                new_code.splitlines(),
                fromfile="a/routes.py",
                tofile="b/routes.py",
                lineterm="",
                n=2,
            )
        )
        diffs.append(
            f"[QA Retry 1/3 | stage={first_check['stage']} | file=routes.py]\n" + "\n".join(diff_lines)
        )
        state["diffs"] = list(diffs)
        files["routes.py"] = new_code
        state["files"] = dict(files)
        metrics = list(state.get("agent_metrics") or [])
        metrics.append({"role": "qa", "model": "demo-self-heal", "duration_s": 0.2, "tokens": 310, "status": "fixed"})
        state["agent_metrics"] = metrics
        record_fix(
            error_snippet=f"[{first_check['stage']}] routes.py: {first_check['error']}",
            fix_note="Replaced eval(limit_expr) with validated FastAPI Query(ge=1, le=10000) parameter.",
        )
        if on_update:
            on_update(state)
        time.sleep(0.2)

    final_check = run_sandbox_checks(files)
    if final_check["ok"]:
        state["error"] = ""
        state["status"] = "done"
    else:
        state["error"] = f"Demo QA failed ({final_check['stage']}): {final_check['error']}"
        state["status"] = "error"

    if on_update:
        on_update(state)
    return state
