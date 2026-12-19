"""ForgeMind Native Windows Desktop Studio (Tkinter GUI — no browser required)."""

from __future__ import annotations

import copy
import json
import os
import threading
import webbrowser
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from agents.ceo import run_ceo
from agents.cto import run_cto
from agents.developers import run_developers
from agents.qa import run_qa
from core.playbook import load_playbook
from state import ForgeState, create_initial_state

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
WORKSPACE_DIR = BASE_DIR / "workspace"
REPLAY_TRACE_PATH = WORKSPACE_DIR / "replay_trace.json"

# Crisp white & slate palette with subtle blue/amber accents
C_BG = "#f8fafc"
C_SURFACE = "#ffffff"
C_ALT = "#f1f5f9"
C_BORDER = "#cbd5e1"
C_TEXT = "#0f172a"
C_MUTED = "#475569"
C_DIM = "#64748b"
C_BLUE = "#1d4ed8"
C_BLUE_BG = "#eff6ff"
C_AMBER = "#b45309"
C_AMBER_BG = "#fffbeb"
C_GREEN = "#047857"
C_GREEN_BG = "#ecfdf5"
C_RED = "#b91c1c"
C_RED_BG = "#fef2f2"

FONT_UI = ("Segoe UI", 10)
FONT_UI_BOLD = ("Segoe UI", 10, "bold")
FONT_TITLE = ("Segoe UI", 12, "bold")
FONT_MONO = ("Consolas", 9)
FONT_MONO_BOLD = ("Consolas", 9, "bold")
FONT_SMALL = ("Consolas", 8)


def _read_key_status() -> tuple[bool, int]:
    """Return (is_configured, key_length) without exposing the raw secret."""
    if not ENV_PATH.exists():
        return False, 0
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or key == "your_google_ai_studio_key_here":
        return False, 0
    return True, len(key)


def _save_api_key(new_key: str) -> None:
    """Write or update GEMINI_API_KEY in d:\\SA3\\.env safely."""
    clean = new_key.strip()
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
    load_dotenv(dotenv_path=ENV_PATH, override=True)


class ForgeMindDesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("ForgeMind — Autonomous AI Software Company")
        self.root.geometry("1280x780")
        self.root.minsize(1024, 640)
        self.root.configure(bg=C_BG)

        self._lock = threading.Lock()
        self._kill_event = threading.Event()
        self._state: ForgeState = create_initial_state()
        self._trace_snapshots: list[dict[str, Any]] = []
        self._replay_mode = False
        self._replay_steps: list[dict[str, Any]] = []
        self._replay_index = 0
        self._selected_file = ""
        self._worker_busy = False

        self._plan_graph = self._build_plan_graph()
        self._build_graph = self._build_execution_graph()

        self._configure_styles()
        self._build_ui()
        self._refresh_key_badge()
        self._render()

    # ------------------------------------------------------------------ Graphs
    def _is_killed(self) -> bool:
        return self._kill_event.is_set()

    def _sync_state(self, state: ForgeState) -> None:
        with self._lock:
            if self._kill_event.is_set():
                state["status"] = "halted"
            self._state = copy.deepcopy(state)
        self.root.after(0, self._render)

    def _snapshot(self, label: str, state: ForgeState) -> None:
        with self._lock:
            self._trace_snapshots.append(
                {
                    "label": label,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "state": copy.deepcopy(state),
                }
            )

    def _save_replay_trace(self, state: ForgeState) -> None:
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        with self._lock:
            payload: dict[str, Any] = dict(copy.deepcopy(state))
            payload["saved_at"] = datetime.now(timezone.utc).isoformat()
            payload["steps"] = copy.deepcopy(self._trace_snapshots)
        REPLAY_TRACE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _build_plan_graph(self):
        def ceo_node(state: ForgeState) -> ForgeState:
            if self._is_killed():
                state["status"] = "halted"
                return state
            state["status"] = "planning"
            self._sync_state(state)
            try:
                state = run_ceo(state, kill_check=self._is_killed)
            except Exception:
                self._sync_state(state)
                raise
            self._sync_state(state)
            self._snapshot("AI CEO generated PRD.md", state)
            return state

        def cto_node(state: ForgeState) -> ForgeState:
            if self._is_killed() or state.get("status") == "halted":
                state["status"] = "halted"
                return state
            try:
                state = run_cto(state, kill_check=self._is_killed)
            except Exception:
                self._sync_state(state)
                raise
            state["status"] = "halted" if self._is_killed() else "awaiting_approval"
            self._sync_state(state)
            self._snapshot("AI CTO locked OpenAPI.json contract", state)
            return state

        def after_ceo(state: ForgeState) -> str:
            return END if state.get("status") == "halted" or self._is_killed() else "cto"

        g = StateGraph(ForgeState)
        g.add_node("ceo", ceo_node)
        g.add_node("cto", cto_node)
        g.add_edge(START, "ceo")
        g.add_conditional_edges("ceo", after_ceo, {"cto": "cto", END: END})
        g.add_edge("cto", END)
        return g.compile()

    def _build_execution_graph(self):
        def dev_node(state: ForgeState) -> ForgeState:
            if self._is_killed() or state.get("status") == "halted":
                state["status"] = "halted"
                return state
            state["status"] = "building"
            state["approved"] = True
            self._sync_state(state)
            try:
                state = run_developers(state, kill_check=self._is_killed)
            except Exception:
                self._sync_state(state)
                raise
            self._sync_state(state)
            self._snapshot("AI Developers generated files (1-hop AST sliced)", state)
            return state

        def qa_node(state: ForgeState) -> ForgeState:
            if self._is_killed() or state.get("status") == "halted":
                state["status"] = "halted"
                return state
            state["status"] = "verifying"
            self._sync_state(state)
            try:
                state = run_qa(state, kill_check=self._is_killed)
            except Exception:
                self._sync_state(state)
                raise
            self._sync_state(state)
            self._snapshot(
                f"Sandbox QA finished (status={state.get('status')}, retries={state.get('retry_count', 0)})",
                state,
            )
            return state

        def after_dev(state: ForgeState) -> str:
            return END if state.get("status") == "halted" or self._is_killed() else "qa"

        g = StateGraph(ForgeState)
        g.add_node("developers", dev_node)
        g.add_node("qa", qa_node)
        g.add_edge(START, "developers")
        g.add_conditional_edges("developers", after_dev, {"qa": "qa", END: END})
        g.add_edge("qa", END)
        return g.compile()

    # ------------------------------------------------------------------ Styling
    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=C_SURFACE)
        style.configure("Bg.TFrame", background=C_BG)
        style.configure("Alt.TFrame", background=C_ALT)
        style.configure("TNotebook", background=C_BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=C_ALT,
            foreground=C_MUTED,
            font=FONT_SMALL,
            padding=(10, 6),
            borderwidth=1,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", C_SURFACE)],
            foreground=[("selected", C_BLUE)],
        )
        style.configure(
            "Blue.Horizontal.TProgressbar",
            troughcolor=C_SURFACE,
            background=C_BLUE,
            bordercolor=C_BORDER,
            thickness=12,
        )
        style.configure(
            "Green.Horizontal.TProgressbar",
            troughcolor=C_SURFACE,
            background=C_GREEN,
            bordercolor=C_BORDER,
            thickness=12,
        )
        style.configure(
            "Amber.Horizontal.TProgressbar",
            troughcolor=C_SURFACE,
            background=C_AMBER,
            bordercolor=C_BORDER,
            thickness=12,
        )
        style.configure(
            "Red.Horizontal.TProgressbar",
            troughcolor=C_SURFACE,
            background=C_RED,
            bordercolor=C_BORDER,
            thickness=12,
        )

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        # Top bar
        topbar = tk.Frame(self.root, bg=C_SURFACE, height=46, highlightbackground=C_BORDER, highlightthickness=1)
        topbar.pack(fill=tk.X, side=tk.TOP)
        topbar.pack_propagate(False)

        left_brand = tk.Frame(topbar, bg=C_SURFACE)
        left_brand.pack(side=tk.LEFT, padx=14)
        mark = tk.Frame(left_brand, bg=C_TEXT, width=12, height=12, highlightbackground=C_BLUE, highlightthickness=2)
        mark.pack(side=tk.LEFT, padx=(0, 8))
        tk.Label(left_brand, text="ForgeMind", bg=C_SURFACE, fg=C_TEXT, font=FONT_TITLE).pack(side=tk.LEFT)
        tk.Label(
            left_brand,
            text="  // Desktop AI Software Company",
            bg=C_SURFACE,
            fg=C_DIM,
            font=FONT_MONO,
        ).pack(side=tk.LEFT)

        right_bar = tk.Frame(topbar, bg=C_SURFACE)
        right_bar.pack(side=tk.RIGHT, padx=14)

        self.key_badge = tk.Label(
            right_bar, text="KEY: CHECKING", bg=C_ALT, fg=C_MUTED, font=FONT_SMALL, padx=8, pady=3,
            highlightbackground=C_BORDER, highlightthickness=1,
        )
        self.key_badge.pack(side=tk.LEFT, padx=4)

        tk.Button(
            right_bar, text="Set API Key", command=self._open_key_dialog,
            bg=C_SURFACE, fg=C_TEXT, font=FONT_SMALL, relief=tk.SOLID, bd=1, padx=8, pady=2,
            activebackground=C_ALT, cursor="hand2",
        ).pack(side=tk.LEFT, padx=4)

        self.mode_badge = tk.Label(
            right_bar, text="MODE: LIVE", bg=C_BLUE_BG, fg=C_BLUE, font=FONT_SMALL, padx=8, pady=3,
            highlightbackground="#93c5fd", highlightthickness=1,
        )
        self.mode_badge.pack(side=tk.LEFT, padx=4)

        self.status_badge = tk.Label(
            right_bar, text="STATUS: IDLE", bg=C_ALT, fg=C_MUTED, font=FONT_SMALL, padx=8, pady=3,
            highlightbackground=C_BORDER, highlightthickness=1,
        )
        self.status_badge.pack(side=tk.LEFT, padx=4)

        # 3-Zone Main Grid
        main = tk.Frame(self.root, bg=C_BG)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=0, minsize=310)
        main.columnconfigure(1, weight=1, minsize=460)
        main.columnconfigure(2, weight=0, minsize=340)
        main.rowconfigure(0, weight=1)

        self._build_zone1(main)
        self._build_zone2(main)
        self._build_zone3(main)

    def _make_zone_header(self, parent: tk.Frame, title: str) -> tk.Frame:
        hdr = tk.Frame(parent, bg=C_ALT, highlightbackground=C_BORDER, highlightthickness=1)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr, text=title.upper(), bg=C_ALT, fg=C_MUTED, font=FONT_MONO_BOLD, padx=10, pady=7
        ).pack(side=tk.LEFT)
        return hdr

    def _build_zone1(self, parent: tk.Frame) -> None:
        z1 = tk.Frame(parent, bg=C_SURFACE, width=310, highlightbackground=C_BORDER, highlightthickness=1)
        z1.grid(row=0, column=0, sticky="nsew")
        z1.grid_propagate(False)
        self._make_zone_header(z1, "Zone 1 · Org & Budget Gates")

        body = tk.Frame(z1, bg=C_SURFACE, padx=12, pady=12)
        body.pack(fill=tk.BOTH, expand=True)

        tk.Label(body, text="PRODUCT GOAL", bg=C_SURFACE, fg=C_MUTED, font=FONT_SMALL).pack(anchor="w")
        self.goal_text = tk.Text(
            body, height=4, font=FONT_UI, bg=C_SURFACE, fg=C_TEXT, relief=tk.SOLID, bd=1,
            highlightthickness=0, wrap=tk.WORD, padx=6, pady=6,
        )
        self.goal_text.insert(
            "1.0",
            "Build a Student Attendance Tracker with present/absent toggles, live summary counts, and CSV export.",
        )
        self.goal_text.pack(fill=tk.X, pady=(4, 10))

        tk.Label(body, text="TOKEN CEILING", bg=C_SURFACE, fg=C_MUTED, font=FONT_SMALL).pack(anchor="w")
        self.ceiling_var = tk.StringVar(value="25000")
        tk.Entry(
            body, textvariable=self.ceiling_var, font=FONT_MONO, bg=C_SURFACE, fg=C_TEXT,
            relief=tk.SOLID, bd=1,
        ).pack(fill=tk.X, ipady=4, pady=(4, 10))

        # Action Buttons
        self.plan_btn = tk.Button(
            body, text="Generate Plan (CEO/CTO)", command=self._on_plan,
            bg=C_BLUE, fg="#ffffff", font=FONT_MONO_BOLD, relief=tk.SOLID, bd=1, pady=6,
            activebackground="#1e40af", activeforeground="#ffffff", cursor="hand2",
        )
        self.plan_btn.pack(fill=tk.X, pady=(0, 5))

        self.build_btn = tk.Button(
            body, text="Approve & Build", command=self._on_build, state=tk.DISABLED,
            bg=C_AMBER_BG, fg=C_AMBER, font=FONT_MONO_BOLD, relief=tk.SOLID, bd=1, pady=6,
            activebackground="#fef3c7", cursor="hand2",
        )
        self.build_btn.pack(fill=tk.X, pady=(0, 5))

        self.kill_btn = tk.Button(
            body, text="Kill-Switch", command=self._on_kill,
            bg=C_RED_BG, fg=C_RED, font=FONT_MONO_BOLD, relief=tk.SOLID, bd=1, pady=6,
            activebackground="#fee2e2", cursor="hand2",
        )
        self.kill_btn.pack(fill=tk.X, pady=(0, 14))

        # Org Chart
        org = tk.Frame(body, bg=C_BG, padx=8, pady=8, highlightbackground=C_BORDER, highlightthickness=1)
        org.pack(fill=tk.X, pady=(0, 12))
        tk.Label(org, text="AGENT ORG CHART", bg=C_BG, fg=C_DIM, font=FONT_SMALL).pack(anchor="w", pady=(0, 6))

        self.agent_widgets: dict[str, tuple[tk.Frame, tk.Label]] = {}
        for key, name, model in [
            ("ceo", "AI CEO", "gemini-3.5-flash-lite"),
            ("cto", "AI CTO", "gemini-3.5-flash-lite"),
            ("dev", "AI Developers", "gemini-3.5-flash-lite"),
            ("qa", "Sandbox QA", "gemini-3.5-flash-lite"),
        ]:
            row = tk.Frame(org, bg=C_SURFACE, padx=6, pady=5, highlightbackground="#e2e8f0", highlightthickness=1)
            row.pack(fill=tk.X, pady=2)
            dot = tk.Frame(row, bg="#cbd5e1", width=9, height=9)
            dot.pack(side=tk.LEFT, padx=(0, 8))
            meta = tk.Frame(row, bg=C_SURFACE)
            meta.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(meta, text=name, bg=C_SURFACE, fg=C_TEXT, font=("Segoe UI", 9, "bold")).pack(anchor="w")
            tk.Label(meta, text=model, bg=C_SURFACE, fg=C_DIM, font=FONT_SMALL).pack(anchor="w")
            st_lbl = tk.Label(row, text="IDLE", bg=C_SURFACE, fg=C_MUTED, font=FONT_SMALL)
            st_lbl.pack(side=tk.RIGHT)
            self.agent_widgets[key] = (dot, st_lbl)

        # Budget Metrics
        budget = tk.Frame(body, bg=C_BG, padx=8, pady=8, highlightbackground=C_BORDER, highlightthickness=1)
        budget.pack(fill=tk.X)
        tk.Label(budget, text="TOKEN BUDGET GATE", bg=C_BG, fg=C_DIM, font=FONT_SMALL).pack(anchor="w", pady=(0, 6))

        trow = tk.Frame(budget, bg=C_BG)
        trow.pack(fill=tk.X)
        tk.Label(trow, text="token_used / ceiling", bg=C_BG, fg=C_TEXT, font=FONT_SMALL).pack(side=tk.LEFT)
        self.token_metric = tk.Label(trow, text="0 / 25,000", bg=C_BG, fg=C_TEXT, font=FONT_MONO_BOLD)
        self.token_metric.pack(side=tk.RIGHT)

        self.token_bar = ttk.Progressbar(budget, style="Blue.Horizontal.TProgressbar", maximum=100, value=0)
        self.token_bar.pack(fill=tk.X, pady=(3, 8))

        srow = tk.Frame(budget, bg=C_BG)
        srow.pack(fill=tk.X)
        tk.Label(srow, text="tokens_saved_pct (AST)", bg=C_BG, fg=C_TEXT, font=FONT_SMALL).pack(side=tk.LEFT)
        self.saved_metric = tk.Label(srow, text="0%", bg=C_BG, fg=C_GREEN, font=FONT_MONO_BOLD)
        self.saved_metric.pack(side=tk.RIGHT)

        self.saved_bar = ttk.Progressbar(budget, style="Green.Horizontal.TProgressbar", maximum=100, value=0)
        self.saved_bar.pack(fill=tk.X, pady=(3, 8))

        rrow = tk.Frame(budget, bg=C_BG)
        rrow.pack(fill=tk.X)
        tk.Label(rrow, text="QA retries", bg=C_BG, fg=C_TEXT, font=FONT_SMALL).pack(side=tk.LEFT)
        self.retry_metric = tk.Label(rrow, text="0 / 3", bg=C_BG, fg=C_TEXT, font=FONT_MONO_BOLD)
        self.retry_metric.pack(side=tk.RIGHT)

    def _build_zone2(self, parent: tk.Frame) -> None:
        z2 = tk.Frame(parent, bg=C_SURFACE, highlightbackground=C_BORDER, highlightthickness=1)
        z2.grid(row=0, column=1, sticky="nsew")
        hdr = self._make_zone_header(z2, "Zone 2 · AST Graph & Diff Viewer")
        self.file_count_lbl = tk.Label(hdr, text="0 files", bg=C_ALT, fg=C_DIM, font=FONT_SMALL, padx=10)
        self.file_count_lbl.pack(side=tk.RIGHT)

        self.error_banner = tk.Label(
            z2, text="", bg=C_RED_BG, fg=C_RED, font=FONT_MONO, anchor="w", justify=tk.LEFT,
            wraplength=520, padx=10, pady=6, highlightbackground="#fca5a5", highlightthickness=1,
        )

        self.notebook = ttk.Notebook(z2)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)

        self.prd_text = self._make_text_tab("PRD.md")
        self.openapi_text = self._make_text_tab("OpenAPI.json")
        self.ast_text = self._make_text_tab("AST Logs")
        self.diff_text = self._make_text_tab("QA Diffs")

        # Files tab with selector strip
        files_tab = tk.Frame(self.notebook, bg=C_SURFACE)
        self.notebook.add(files_tab, text="Files")
        self.file_strip = tk.Frame(files_tab, bg=C_BG, padx=6, pady=6, highlightbackground=C_BORDER, highlightthickness=1)
        self.file_strip.pack(fill=tk.X)
        self.code_text = self._make_scrolled_text(files_tab)

        # Configure color tags
        self.ast_text.tag_configure("summary", background=C_ALT, foreground=C_TEXT, font=FONT_MONO_BOLD)
        self.ast_text.tag_configure("keep", background=C_BLUE_BG, foreground="#1e3a8a")
        self.ast_text.tag_configure("prune", foreground=C_DIM)
        self.ast_text.tag_configure("qa", background=C_AMBER_BG, foreground=C_AMBER)

        self.diff_text.tag_configure("header", background=C_AMBER_BG, foreground=C_AMBER, font=FONT_MONO_BOLD)
        self.diff_text.tag_configure("add", background=C_GREEN_BG, foreground=C_GREEN)
        self.diff_text.tag_configure("del", background=C_RED_BG, foreground=C_RED)
        self.diff_text.tag_configure("hunk", background=C_BLUE_BG, foreground=C_BLUE)

    def _make_scrolled_text(self, parent: tk.Widget) -> tk.Text:
        wrap = tk.Frame(parent, bg=C_SURFACE)
        wrap.pack(fill=tk.BOTH, expand=True)
        txt = tk.Text(
            wrap, font=FONT_MONO, bg=C_SURFACE, fg=C_TEXT, relief=tk.FLAT,
            wrap=tk.NONE, padx=10, pady=10, state=tk.DISABLED,
        )
        yscroll = tk.Scrollbar(wrap, orient=tk.VERTICAL, command=txt.yview)
        xscroll = tk.Scrollbar(wrap, orient=tk.HORIZONTAL, command=txt.xview)
        txt.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)
        xscroll.pack(side=tk.BOTTOM, fill=tk.X)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        return txt

    def _make_text_tab(self, title: str) -> tk.Text:
        tab = tk.Frame(self.notebook, bg=C_SURFACE)
        self.notebook.add(tab, text=title)
        txt = self._make_scrolled_text(tab)
        txt.configure(wrap=tk.WORD)
        return txt

    def _build_zone3(self, parent: tk.Frame) -> None:
        z3 = tk.Frame(parent, bg=C_SURFACE, width=340, highlightbackground=C_BORDER, highlightthickness=1)
        z3.grid(row=0, column=2, sticky="nsew")
        z3.grid_propagate(False)
        self._make_zone_header(z3, "Zone 3 · Sandbox, Export & Replay")

        body = tk.Frame(z3, bg=C_SURFACE, padx=12, pady=12)
        body.pack(fill=tk.BOTH, expand=True)

        # Replay controls
        self.replay_toggle_btn = tk.Button(
            body, text="Offline Replay", command=self._on_replay_toggle,
            bg=C_SURFACE, fg=C_TEXT, font=FONT_MONO_BOLD, relief=tk.SOLID, bd=1, pady=5, cursor="hand2",
        )
        self.replay_toggle_btn.pack(fill=tk.X, pady=(0, 6))

        self.replay_bar = tk.Frame(body, bg=C_AMBER_BG, padx=6, pady=6, highlightbackground="#fcd34d", highlightthickness=1)
        nav = tk.Frame(self.replay_bar, bg=C_AMBER_BG)
        nav.pack(fill=tk.X)
        self.replay_prev_btn = tk.Button(
            nav, text="Prev", command=self._on_replay_prev, font=FONT_SMALL, bg=C_SURFACE, relief=tk.SOLID, bd=1
        )
        self.replay_prev_btn.pack(side=tk.LEFT)
        self.replay_next_btn = tk.Button(
            nav, text="Next", command=self._on_replay_next, font=FONT_SMALL, bg=C_SURFACE, relief=tk.SOLID, bd=1
        )
        self.replay_next_btn.pack(side=tk.RIGHT)
        self.replay_step_lbl = tk.Label(
            self.replay_bar, text="Step 0 / 0", bg=C_AMBER_BG, fg=C_AMBER, font=FONT_SMALL,
            wraplength=290, justify=tk.LEFT,
        )
        self.replay_step_lbl.pack(anchor="w", pady=(4, 0))

        # Generated files output list
        out_box = tk.Frame(body, bg=C_BG, padx=8, pady=8, highlightbackground=C_BORDER, highlightthickness=1)
        out_box.pack(fill=tk.BOTH, expand=True, pady=(6, 10))
        tk.Label(out_box, text="BUILD OUTPUT ARTIFACTS", bg=C_BG, fg=C_DIM, font=FONT_SMALL).pack(anchor="w", pady=(0, 6))

        self.artifacts_list = tk.Listbox(
            out_box, font=FONT_MONO, bg=C_SURFACE, fg=C_TEXT, relief=tk.SOLID, bd=1,
            selectbackground=C_BLUE_BG, selectforeground=C_BLUE, activestyle="none",
        )
        self.artifacts_list.pack(fill=tk.BOTH, expand=True)
        self.artifacts_list.bind("<<ListboxSelect>>", self._on_artifact_select)

        # Export & utility buttons
        tk.Button(
            body, text="Save Project to Folder...", command=self._on_save_folder,
            bg=C_BLUE, fg="#ffffff", font=FONT_MONO_BOLD, relief=tk.SOLID, bd=1, pady=6, cursor="hand2",
        ).pack(fill=tk.X, pady=(0, 5))

        tk.Button(
            body, text="Export forgemind_bundle.zip", command=self._on_export_zip,
            bg=C_SURFACE, fg=C_TEXT, font=FONT_MONO_BOLD, relief=tk.SOLID, bd=1, pady=6, cursor="hand2",
        ).pack(fill=tk.X, pady=(0, 5))

        tk.Button(
            body, text="Preview index.html (if built)", command=self._on_preview_html,
            bg=C_ALT, fg=C_TEXT, font=FONT_SMALL, relief=tk.SOLID, bd=1, pady=5, cursor="hand2",
        ).pack(fill=tk.X, pady=(0, 5))

        tk.Button(
            body, text="View Local Playbook (JSON)", command=self._on_view_playbook,
            bg=C_ALT, fg=C_MUTED, font=FONT_SMALL, relief=tk.SOLID, bd=1, pady=5, cursor="hand2",
        ).pack(fill=tk.X)

        self.info_lbl = tk.Label(
            body, text="Ready. Desktop mode runs LangGraph & Bandit directly.", bg=C_SURFACE,
            fg=C_DIM, font=FONT_SMALL, wraplength=310, justify=tk.LEFT,
        )
        self.info_lbl.pack(anchor="w", pady=(10, 0))

    # ------------------------------------------------------------------ Actions
    def _refresh_key_badge(self) -> None:
        ok, length = _read_key_status()
        if ok:
            self.key_badge.config(
                text=f"KEY: SET ({length})", bg=C_GREEN_BG, fg=C_GREEN,
                highlightbackground="#6ee7b7",
            )
        else:
            self.key_badge.config(
                text="KEY: MISSING", bg=C_AMBER_BG, fg=C_AMBER,
                highlightbackground="#fcd34d",
            )

    def _open_key_dialog(self) -> None:
        key = simpledialog.askstring(
            "Configure GEMINI_API_KEY",
            "Paste your Google AI Studio GEMINI_API_KEY.\nIt will be saved locally to d:\\SA3\\.env:",
            show="*",
            parent=self.root,
        )
        if key and key.strip():
            _save_api_key(key)
            self._refresh_key_badge()
            messagebox.showinfo("Saved", "GEMINI_API_KEY saved to .env.", parent=self.root)

    def _current_view_state(self) -> ForgeState:
        if self._replay_mode and self._replay_steps:
            return self._replay_steps[self._replay_index]["state"]
        with self._lock:
            return copy.deepcopy(self._state)

    def _on_plan(self) -> None:
        if self._worker_busy or self._replay_mode:
            return
        ok, _ = _read_key_status()
        if not ok:
            messagebox.showwarning(
                "API Key Required",
                "GEMINI_API_KEY is not configured yet.\nClick 'Set API Key' in the top bar first.",
                parent=self.root,
            )
            return

        goal = self.goal_text.get("1.0", tk.END).strip()
        if len(goal) < 3:
            messagebox.showwarning("Goal Required", "Please enter a product goal.", parent=self.root)
            return
        try:
            ceiling = max(500, int(self.ceiling_var.get().strip()))
        except ValueError:
            ceiling = 25000
            self.ceiling_var.set("25000")

        self._kill_event.clear()
        self._worker_busy = True
        initial = create_initial_state(goal=goal, token_ceiling=ceiling)
        initial["status"] = "planning"
        with self._lock:
            self._state = copy.deepcopy(initial)
            self._trace_snapshots = []
        self._snapshot("Goal submitted & budget gate initialized", initial)
        self.notebook.select(0)
        self._render()

        def worker() -> None:
            try:
                res = self._plan_graph.invoke(initial)
                self._sync_state(res)
            except RuntimeError as exc:
                msg = str(exc)
                with self._lock:
                    self._state["error"] = msg
                    self._state["status"] = (
                        "halted" if self._kill_event.is_set() or "KILLED" in msg or "BUDGET EXCEEDED" in msg else "error"
                    )
            except Exception as exc:
                with self._lock:
                    self._state["error"] = str(exc)
                    self._state["status"] = "error"
            finally:
                self._worker_busy = False
                self.root.after(0, self._render)

        threading.Thread(target=worker, daemon=True).start()

    def _on_build(self) -> None:
        if self._worker_busy or self._replay_mode:
            return
        with self._lock:
            current = copy.deepcopy(self._state)
        if current.get("status") != "awaiting_approval":
            return

        self._kill_event.clear()
        self._worker_busy = True
        current["status"] = "building"
        current["approved"] = True
        current["error"] = ""
        self._sync_state(current)
        self.notebook.select(2)  # Show AST logs tab

        def worker() -> None:
            try:
                res = self._build_graph.invoke(current)
                self._sync_state(res)
                if res.get("status") in ("done", "error", "halted"):
                    self._save_replay_trace(res)
            except RuntimeError as exc:
                msg = str(exc)
                with self._lock:
                    self._state["error"] = msg
                    self._state["status"] = (
                        "halted" if self._kill_event.is_set() or "KILLED" in msg or "BUDGET EXCEEDED" in msg else "error"
                    )
                    snap = copy.deepcopy(self._state)
                self._save_replay_trace(snap)
            except Exception as exc:
                with self._lock:
                    self._state["error"] = str(exc)
                    self._state["status"] = "error"
                    snap = copy.deepcopy(self._state)
                self._save_replay_trace(snap)
            finally:
                self._worker_busy = False
                self.root.after(0, self._render)

        threading.Thread(target=worker, daemon=True).start()

    def _on_kill(self) -> None:
        self._kill_event.set()
        with self._lock:
            self._state["status"] = "halted"
            if not self._state.get("error"):
                self._state["error"] = "Kill-switch engaged by operator."
        self._render()

    def _on_replay_toggle(self) -> None:
        if self._replay_mode:
            self._replay_mode = False
            self._replay_steps = []
            self._replay_index = 0
            self._render()
            return

        if not REPLAY_TRACE_PATH.exists():
            messagebox.showinfo(
                "No Replay Trace",
                "No saved trace found at workspace/replay_trace.json yet.\nComplete a build first.",
                parent=self.root,
            )
            return

        try:
            data = json.loads(REPLAY_TRACE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror("Replay Error", f"Failed to load replay trace:\n{exc}", parent=self.root)
            return

        steps = data.get("steps") if isinstance(data.get("steps"), list) and data.get("steps") else [
            {"label": "Completed Replay Trace", "state": data}
        ]
        self._replay_mode = True
        self._replay_steps = steps
        self._replay_index = len(steps) - 1
        self._render()

    def _on_replay_prev(self) -> None:
        if self._replay_index > 0:
            self._replay_index -= 1
            self._render()

    def _on_replay_next(self) -> None:
        if self._replay_index < len(self._replay_steps) - 1:
            self._replay_index += 1
            self._render()

    def _on_artifact_select(self, _event: tk.Event) -> None:
        sel = self.artifacts_list.curselection()
        if not sel:
            return
        name = self.artifacts_list.get(sel[0])
        if name == "PRD.md":
            self.notebook.select(0)
        elif name == "OpenAPI.json":
            self.notebook.select(1)
        else:
            self._selected_file = name
            self.notebook.select(4)
            self._render_files(self._current_view_state())

    def _on_save_folder(self) -> None:
        s = self._current_view_state()
        files = s.get("files") or {}
        if not files and not s.get("prd_md") and not s.get("openapi_schema"):
            messagebox.showinfo("Nothing to Save", "Generate a plan or build first.", parent=self.root)
            return
        folder = filedialog.askdirectory(title="Select Output Folder for Generated Project", parent=self.root)
        if not folder:
            return
        dest_root = Path(folder)
        if s.get("prd_md"):
            (dest_root / "PRD.md").write_text(s["prd_md"], encoding="utf-8")
        if s.get("openapi_schema"):
            (dest_root / "OpenAPI.json").write_text(s["openapi_schema"], encoding="utf-8")
        for fname, content in files.items():
            safe = Path(fname.replace("\\", "/").lstrip("/")).name
            (dest_root / safe).write_text(content or "", encoding="utf-8")
        messagebox.showinfo("Saved", f"Project files written to:\n{dest_root}", parent=self.root)

    def _on_export_zip(self) -> None:
        s = self._current_view_state()
        files = s.get("files") or {}
        if not files and not s.get("prd_md") and not s.get("openapi_schema"):
            messagebox.showinfo("Nothing to Export", "Generate a plan or build first.", parent=self.root)
            return
        save_path = filedialog.asksaveasfilename(
            title="Export ForgeMind Bundle",
            defaultextension=".zip",
            initialfile="forgemind_bundle.zip",
            filetypes=[("ZIP archives", "*.zip")],
            parent=self.root,
        )
        if not save_path:
            return
        with zipfile.ZipFile(save_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            if s.get("prd_md"):
                zf.writestr("PRD.md", s["prd_md"])
            if s.get("openapi_schema"):
                zf.writestr("OpenAPI.json", s["openapi_schema"])
            for fname, content in sorted(files.items()):
                safe = Path(fname.replace("\\", "/").lstrip("/")).name
                zf.writestr(safe, content or "")
        messagebox.showinfo("Exported", f"Saved bundle to:\n{save_path}", parent=self.root)

    def _on_preview_html(self) -> None:
        s = self._current_view_state()
        html = (s.get("files") or {}).get("index.html", "")
        if not html.strip():
            messagebox.showinfo("No Preview", "index.html has not been generated yet.", parent=self.root)
            return
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        preview_file = WORKSPACE_DIR / "preview.html"
        preview_file.write_text(html, encoding="utf-8")
        webbrowser.open(preview_file.as_uri())

    def _on_view_playbook(self) -> None:
        entries = load_playbook()
        win = tk.Toplevel(self.root)
        win.title("ForgeMind Local Playbook (workspace/playbook.json)")
        win.geometry("640x420")
        txt = self._make_scrolled_text(win)
        txt.configure(state=tk.NORMAL, wrap=tk.WORD)
        txt.insert("1.0", json.dumps(entries, indent=2) if entries else "[] (No recorded QA fixes yet.)")
        txt.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------ Rendering
    def _set_text(self, widget: tk.Text, content: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", content)
        widget.configure(state=tk.DISABLED)

    def _render_ast_logs(self, logs: list[str]) -> None:
        self.ast_text.configure(state=tk.NORMAL)
        self.ast_text.delete("1.0", tk.END)
        if not logs:
            self.ast_text.insert("1.0", "No AST slicing logs yet. Logs appear during 'Approve & Build'.")
        else:
            for line in logs:
                tag = None
                if "[KEEP]" in line:
                    tag = "keep"
                elif "[PRUNE]" in line:
                    tag = "prune"
                elif "[QA]" in line:
                    tag = "qa"
                elif line.startswith("[AST]"):
                    tag = "summary"
                self.ast_text.insert(tk.END, line + "\n", (tag,) if tag else ())
        self.ast_text.configure(state=tk.DISABLED)

    def _render_diffs(self, diffs: list[str]) -> None:
        self.diff_text.configure(state=tk.NORMAL)
        self.diff_text.delete("1.0", tk.END)
        if not diffs:
            self.diff_text.insert("1.0", "No QA self-healing diffs recorded.")
        else:
            for block in diffs:
                lines = str(block).splitlines()
                if lines:
                    self.diff_text.insert(tk.END, lines[0] + "\n", ("header",))
                for ln in lines[1:]:
                    tag = None
                    if ln.startswith("+") and not ln.startswith("+++"):
                        tag = "add"
                    elif ln.startswith("-") and not ln.startswith("---"):
                        tag = "del"
                    elif ln.startswith("@@"):
                        tag = "hunk"
                    self.diff_text.insert(tk.END, ln + "\n", (tag,) if tag else ())
                self.diff_text.insert(tk.END, "\n")
        self.diff_text.configure(state=tk.DISABLED)

    def _render_files(self, s: ForgeState) -> None:
        files = s.get("files") or {}
        names = sorted(files.keys())
        for child in self.file_strip.winfo_children():
            child.destroy()

        if not names:
            self._set_text(self.code_text, "No generated files yet.")
            return
        if not self._selected_file or self._selected_file not in names:
            self._selected_file = names[0]

        for name in names:
            active = name == self._selected_file
            btn = tk.Button(
                self.file_strip,
                text=name,
                command=lambda n=name: self._select_file(n),
                bg=C_BLUE_BG if active else C_SURFACE,
                fg=C_BLUE if active else C_TEXT,
                font=FONT_SMALL,
                relief=tk.SOLID,
                bd=1,
                padx=8,
                pady=2,
            )
            btn.pack(side=tk.LEFT, padx=2)
        self._set_text(self.code_text, files.get(self._selected_file, ""))

    def _select_file(self, name: str) -> None:
        self._selected_file = name
        self._render_files(self._current_view_state())

    def _set_agent(self, key: str, color: str, label: str) -> None:
        dot, st_lbl = self.agent_widgets[key]
        dot.configure(bg=color)
        st_lbl.configure(text=label.upper())

    def _render(self) -> None:
        s = self._current_view_state()
        st = s.get("status", "idle")

        # Mode & Status badges
        if self._replay_mode:
            self.mode_badge.config(text="MODE: REPLAY", bg=C_AMBER_BG, fg=C_AMBER, highlightbackground="#fcd34d")
            self.replay_toggle_btn.config(text="Exit Replay")
        else:
            self.mode_badge.config(text="MODE: LIVE", bg=C_BLUE_BG, fg=C_BLUE, highlightbackground="#93c5fd")
            self.replay_toggle_btn.config(text="Offline Replay")

        badge_palette = {
            "planning": (C_BLUE_BG, C_BLUE, "#93c5fd"),
            "building": (C_BLUE_BG, C_BLUE, "#93c5fd"),
            "verifying": (C_BLUE_BG, C_BLUE, "#93c5fd"),
            "awaiting_approval": (C_AMBER_BG, C_AMBER, "#fcd34d"),
            "done": (C_GREEN_BG, C_GREEN, "#6ee7b7"),
            "halted": (C_RED_BG, C_RED, "#fca5a5"),
            "error": (C_RED_BG, C_RED, "#fca5a5"),
        }
        bg, fg, bd = badge_palette.get(st, (C_ALT, C_MUTED, C_BORDER))
        self.status_badge.config(text=f"STATUS: {st.upper()}", bg=bg, fg=fg, highlightbackground=bd)

        # Button gates
        busy = self._worker_busy or st in ("planning", "building", "verifying")
        self.plan_btn.config(state=tk.DISABLED if (self._replay_mode or busy) else tk.NORMAL)
        self.build_btn.config(
            state=tk.NORMAL if (not self._replay_mode and st == "awaiting_approval" and not busy) else tk.DISABLED
        )
        self.kill_btn.config(state=tk.DISABLED if self._replay_mode else tk.NORMAL)

        # Org Chart dots
        has_prd = bool(s.get("prd_md"))
        has_contract = bool(s.get("openapi_schema"))
        has_files = bool(s.get("files"))
        if st == "halted":
            self._set_agent("ceo", C_GREEN if has_prd else C_RED, "done" if has_prd else "halted")
            self._set_agent("cto", C_GREEN if has_contract else C_RED, "done" if has_contract else "halted")
            self._set_agent("dev", C_GREEN if has_files else C_RED, "partial" if has_files else "halted")
            self._set_agent("qa", C_RED, "halted")
        else:
            self._set_agent("ceo", C_BLUE if (st == "planning" and not has_prd) else (C_GREEN if has_prd else "#cbd5e1"),
                            "working" if (st == "planning" and not has_prd) else ("done" if has_prd else "idle"))
            self._set_agent("cto", C_BLUE if (st == "planning" and has_prd and not has_contract) else (C_GREEN if has_contract else "#cbd5e1"),
                            "working" if (st == "planning" and has_prd and not has_contract) else ("locked" if has_contract else "idle"))
            self._set_agent("dev", C_BLUE if st == "building" else (C_AMBER if st == "awaiting_approval" else (C_GREEN if has_files else "#cbd5e1")),
                            "coding" if st == "building" else ("gated" if st == "awaiting_approval" else ("done" if has_files else "idle")))
            self._set_agent("qa", C_BLUE if st == "verifying" else (C_GREEN if st == "done" else (C_RED if st == "error" else "#cbd5e1")),
                            "checking" if st == "verifying" else ("passed" if st == "done" else ("failed" if st == "error" else "idle")))

        # Budget metrics
        used = int(s.get("token_used", 0))
        ceiling = max(1, int(s.get("token_ceiling", 25000)))
        pct = min(100, int(round((used / ceiling) * 100)))
        self.token_metric.config(text=f"{used:,} / {ceiling:,}")
        self.token_bar.config(
            value=pct,
            style="Red.Horizontal.TProgressbar" if pct >= 90 else ("Amber.Horizontal.TProgressbar" if pct >= 70 else "Blue.Horizontal.TProgressbar"),
        )
        saved = max(0, min(100, int(s.get("tokens_saved_pct", 0))))
        self.saved_metric.config(text=f"{saved}%")
        self.saved_bar.config(value=saved)
        self.retry_metric.config(text=f"{int(s.get('retry_count', 0))} / 3")

        # Error banner
        err = (s.get("error") or "").strip()
        if err:
            self.error_banner.config(text=err)
            self.error_banner.pack(fill=tk.X, before=self.notebook)
        else:
            self.error_banner.pack_forget()

        # Zone 2 viewers
        self._set_text(self.prd_text, s.get("prd_md") or "PRD.md has not been generated yet.")
        self._set_text(self.openapi_text, s.get("openapi_schema") or "OpenAPI.json contract has not been locked yet.")
        self._render_ast_logs(s.get("ast_logs") or [])
        self._render_diffs(s.get("diffs") or [])
        self._render_files(s)

        files = s.get("files") or {}
        self.file_count_lbl.config(text=f"{len(files)} file{'s' if len(files) != 1 else ''}")

        # Zone 3 artifact list
        self.artifacts_list.delete(0, tk.END)
        if s.get("prd_md"):
            self.artifacts_list.insert(tk.END, "PRD.md")
        if s.get("openapi_schema"):
            self.artifacts_list.insert(tk.END, "OpenAPI.json")
        for fname in sorted(files.keys()):
            self.artifacts_list.insert(tk.END, fname)

        # Replay bar
        if self._replay_mode and self._replay_steps:
            step = self._replay_steps[self._replay_index]
            self.replay_step_lbl.config(
                text=f"Step {self._replay_index + 1}/{len(self._replay_steps)}: {step['label']}"
            )
            self.replay_prev_btn.config(state=tk.DISABLED if self._replay_index <= 0 else tk.NORMAL)
            self.replay_next_btn.config(
                state=tk.DISABLED if self._replay_index >= len(self._replay_steps) - 1 else tk.NORMAL
            )
            self.replay_bar.pack(fill=tk.X, after=self.replay_toggle_btn)
        else:
            self.replay_bar.pack_forget()


def main() -> None:
    root = tk.Tk()
    ForgeMindDesktopApp(root)
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    root.focus_force()
    root.mainloop()


if __name__ == "__main__":
    main()
