# ForgeMind: Autonomous AI Software Company

Windows-compatible (Python 3.11+) multi-agent software studio orchestrated with **LangGraph**, **FastAPI**, **Google GenAI**, **AST 1-hop context slicing**, **Bandit**, and **unittest** verification — zero Linux-only modules (`resource`/`ulimit`) and zero Node build step.

## Architecture

```mermaid
flowchart LR
    Goal["User Goal + Token Ceiling"] --> CEO["AI CEO (PRD.md)"]
    CEO --> CTO["AI CTO (OpenAPI.json)"]
    CTO --> Gate{"Human Approval Gate\n(Editable PRD & Contract)"}
    Gate -->|Approve & Build| Dev["AI Developers\n(1-Hop AST Slicer)"]
    Dev --> QA["Sandbox QA\npy_compile + Bandit + unittest"]
    QA -->|Fail & retries < 3| Patch["Targeted Patch + Diff\n+ Playbook Memory"]
    Patch --> QA
    QA -->|Passed| Out["Live Preview / ZIP Export\n/ Replay Trace"]
```

## Quick Start (Windows PowerShell)

```powershell
cd d:\SA3
.\.venv\Scripts\python.exe -m uvicorn app:app --reload --port 8000
```

Or double-click **`Start_Web.bat`** to start the server and open **http://127.0.0.1:8000/** automatically.

*(A native Tkinter desktop launcher is also included at `ForgeMind.bat` -> `desktop_app.py`.)*

## Key Features
- **Cost Control:** 1-hop Python `ast` slicer prunes unreferenced/2-hop file bodies and displays a live SVG dependency graph + hard `token_ceiling` kill-switch.
- **Human-in-the-Loop Gate:** Edit `PRD.md` and `OpenAPI.json` directly while paused at `AWAITING_APPROVAL`.
- **3-Stage Verification Sandbox:** Runs `py_compile` -> `bandit -ll -q` -> `unittest` inside an isolated `TemporaryDirectory()` with 10s timeouts and max-3 self-healing retries.
- **Self-Healing Demo Trigger:** Check **"Test QA Self-Heal (inject Bandit defect)"** before clicking **Approve & Build** to demonstrate live Bandit detection, targeted patching, unified diffs, and `workspace/playbook.json` memory hits.
- **Observability & Replay:** Real-time **SSE streaming** (`/api/stream`), per-agent **Metrics** tab (model, latency, tokens), **Playbook** viewer tab, **Desktop/Mobile/Expand** preview toggle, **ZIP export** (`/api/export`), and **Offline Replay** with **Play / Pause** auto-stepping (`workspace/replay_trace.json`).

## API Endpoints
- `GET /` — 3-zone control interface (`static/index.html`)
- `GET /api/stream` — Server-Sent Events live state stream
- `GET /api/state` — Active `ForgeState` JSON
- `GET /api/config/status` & `POST /api/config/key` — Save/check `GEMINI_API_KEY` in `.env`
- `POST /api/plan` — Run CEO -> CTO and pause at `awaiting_approval`
- `POST /api/plan/update` — Save human edits to `PRD.md` / `OpenAPI.json`
- `POST /api/build` — Run Developers -> QA (`{"inject_qa_bug": bool}`)
- `POST /api/kill` — Immediately engage kill-switch
- `GET /api/playbook` — Saved QA fixes (`workspace/playbook.json`)
- `GET /api/replay` — Saved trace (`workspace/replay_trace.json`)
- `GET /api/preview` — Generated `index.html` preview
- `GET /api/export` — Download `forgemind_bundle.zip`
- `GET /health` — Cloud health check (`{"ok": true}`)
- `GET /manifest.json`, `/sw.js`, `/icon.svg`, `/icon-192.png`, `/icon-512.png` — PWA assets

## Deploy Online & Android App (PWA / APK)

1. Push/connect this repo on **Render** (`render.yaml` included) or **Railway** (uses `Dockerfile`).
2. Add your `GEMINI_API_KEY` environment variable in the host dashboard. (`FORGEMIND_PUBLIC_MODE=true` automatically disables `POST /api/config/key` so visitors cannot overwrite your key.)
3. **Install on Android directly:** Open your deployed `https://...` URL in Chrome → **⋮ → Install app / Add to Home screen**.
4. **Generate a real `.apk` (no Android Studio needed):** Paste your deployed `https://...` URL into [PWABuilder](https://www.pwabuilder.com) → **Package for Stores → Android** and download the `.apk`.

