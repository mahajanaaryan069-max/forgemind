"""Local JSON playbook storing resolved runtime and security fixes."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.storage import redis_get_json, redis_set_json

_REDIS_PLAYBOOK_KEY = "forgemind:playbook:v1"

WORKSPACE_DIR = (
    Path(tempfile.gettempdir()) / "forgemind_workspace"
    if os.getenv("VERCEL")
    else Path(__file__).resolve().parent.parent / "workspace"
)
PLAYBOOK_PATH = WORKSPACE_DIR / "playbook.json"


def _atomic_write_text(path: Path, content: str) -> None:
    """Write text atomically via a same-directory temp file + os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(content)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_playbook() -> list[dict[str, Any]]:
    """Load recorded fixes from Upstash Redis (if configured) or workspace/playbook.json."""
    remote = redis_get_json(_REDIS_PLAYBOOK_KEY)
    if isinstance(remote, list):
        return remote
    if not PLAYBOOK_PATH.exists():
        return []
    try:
        data = json.loads(PLAYBOOK_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        return []
    except (json.JSONDecodeError, OSError):
        return []


def record_fix(error_snippet: str, fix_note: str) -> dict[str, Any]:
    """Append a resolved error/fix entry atomically (and sync to Upstash Redis if configured)."""
    entries = load_playbook()

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "error_snippet": (error_snippet or "")[:1200],
        "fix_note": (fix_note or "")[:600],
    }
    entries.append(entry)

    redis_set_json(_REDIS_PLAYBOOK_KEY, entries[-200:])
    try:
        _atomic_write_text(PLAYBOOK_PATH, json.dumps(entries, indent=2))
    except OSError:
        pass
    return entry
