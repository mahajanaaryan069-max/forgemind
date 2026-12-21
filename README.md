# ForgeMind: Autonomous AI Software Company

[![Live Demo](https://img.shields.io/badge/Live-Vercel-1d4ed8?style=flat-square)](https://forgemindverceldeploy.vercel.app/)
[![Eval Pass Rate](https://img.shields.io/badge/Eval_Pass-100%25-047857?style=flat-square)](#verified-live-benchmark)
[![AST Saved](https://img.shields.io/badge/AST_Saved-79%25-0f172a?style=flat-square)](#verified-live-benchmark)
[![Trust Index](https://img.shields.io/badge/Trust_Index-97%2F100_(A)-047857?style=flat-square)](#verified-live-benchmark)

Cross-platform (Windows local + Vercel serverless) multi-agent AI software studio built with **LangGraph**, **FastAPI**, **Google GenAI (Gemini 3.5)**, **1-hop AST slicing**, **exact 0/1 Knapsack context packing**, **TF-IDF Playbook ML**, **Bandit / AST-SAST**, and **unittest** verification — zero Node build step.

**Live Production URL:** https://forgemindverceldeploy.vercel.app/

## Architecture

```mermaid
flowchart LR
    Goal["User Goal + Token Ceiling"] --> Guard["Prompt-Injection Guard\n(Risk 0-100)"]
    Guard --> CEO["AI CEO (PRD.md)"]
    CEO --> CTO["AI CTO (OpenAPI.json)"]
    CTO --> Gate{"Human Approval Gate\n(Editable PRD & JSON Validation)"}
    Gate -->|Approve & Build| Dev["AI Developers\n(1-Hop AST + 0/1 Knapsack)"]
    Dev --> QA["Sandbox QA\npy_compile + Bandit/AST-SAST + unittest"]
    QA -->|Fail & retries < 3| Patch["Targeted Patch + Diff\n+ TF-IDF Playbook + Adaptive Routing"]
    Patch --> QA
    QA -->|Passed| Out["Trust Index + SECURITY_REPORT.json\nLive Preview / ZIP / Replay / PWA"]
```

## Verified Live Benchmark (`POST /api/eval` on Vercel)

| Metric | Live Result |
| :--- | :---: |
| Benchmark Projects | **3** (`Attendance Tracker`, `Expense Splitter`, `Study Timer`) |
| Pass Rate | **100%** |
| Avg AST Context Saved | **79.0%** |
| Avg OpenAPI Spec Coverage | **100.0%** |
| Avg ForgeMind Trust Index | **97.0 / 100 (Grade A)** |
| Total 3-App Execution Time | **7.17s** |

## Key Engineering Highlights
- **Cybersecurity:** Prompt-injection blocker (`400`), secret scanner (`AIza`, `sk-`, `ghp_`, `AKIA`, hardcoded creds), Bandit + pure-stdlib AST-SAST fallback (`B307`/`B102`/`B301`/`B602`/`B605`, CWE-tagged), AST-guarded `unittest` runner, opaque-origin iframe + strict CSP (`connect-src 'none'`), `X-Request-ID` logs, rate limiting, public-mode key lockdown, and `SECURITY_REPORT.json` inside every ZIP export.
- **AI / ML:** LangGraph `StateGraph` orchestration, fast Gemini 3.5 routing with 30s timeout failover and **adaptive retry≥2 escalation**, pure-stdlib **TF-IDF cosine similarity** Playbook retrieval, and AST cyclomatic complexity failure-risk scoring.
- **Computational Intelligence:** **Exact 0/1 Knapsack** dynamic programming context packer + fuzzy **Trust Index (`0–100`, `A–D`)** + Spec-to-Code drift checker.
- **Observability & Demo Safety:** Live **SSE streaming**, single-row tabbed viewer (`PRD`, `OpenAPI`, `AST`, `Diffs`, `Intel & Sec`, `Metrics`, `Playbook`, `Files`), **Run Eval (3x)** button, **Test QA Self-Heal** defect injector, **Instant Demo Mode**, **Offline Replay** with auto-play, **Saved Runs** history, and installable **PWA** (works with [PWABuilder](https://www.pwabuilder.com) for `.apk`).

## Quick Start (Windows PowerShell)

```powershell
cd d:\SA3
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env  # add GEMINI_API_KEY
python -m uvicorn app:app --reload --port 8000
```

Or double-click **`Start_Web.bat`** (web UI) or **`ForgeMind.bat`** (native Tkinter desktop studio).

## API Endpoints
- `GET /` — 3-zone control interface (`static/index.html`)
- `GET /health` — Health & active storage backend (`local-disk` / `vercel-tmp` / `upstash-redis`)
- `GET /api/stream` — Server-Sent Events live state stream
- `GET /api/state` — Active `ForgeState` JSON
- `GET /api/config/status` & `POST /api/config/key` — Key status / localhost-only `.env` writer
- `POST /api/plan` — Prompt-injection check + CEO -> CTO (`awaiting_approval`)
- `POST /api/plan/update` — Save human edits to `PRD.md` / validated `OpenAPI.json`
- `POST /api/build` — Developers -> QA with stateless Vercel fallback (`inject_qa_bug` supported)
- `POST /api/eval` — Automated 3-goal benchmark
- `GET /api/report` — Security report + Intelligence report + Trust Index
- `GET /api/playbook?q=...` — Saved fixes with optional TF-IDF similarity ranking
- `GET /api/replay`, `GET /api/runs`, `GET /api/runs/{id}` — Replay & saved history
- `GET /api/preview` — Sandboxed `index.html` preview
- `GET /api/export` — Download `forgemind_bundle.zip` (includes `README.md`, `SECURITY_REPORT.json`, `requirements.txt`)
- `POST /api/kill` — Hard kill-switch
- `GET /manifest.json`, `/sw.js`, `/icon.svg`, `/icon-192.png`, `/icon-512.png` — PWA assets

## Optional Persistent Cloud Storage (Vercel + Upstash Redis)
Set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` in Vercel Environment Variables to persist Playbook memory across serverless cold starts automatically (zero extra pip packages needed).
