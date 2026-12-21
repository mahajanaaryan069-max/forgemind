"""Optional Upstash Redis REST persistence adapter (pure stdlib, zero extra dependencies).

Automatically activates when UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN are set;
otherwise seamlessly falls back to local filesystem / Vercel /tmp JSON files.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def _redis_config() -> tuple[str, str] | None:
    url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    if url and token:
        return url, token
    return None


def storage_backend_name() -> str:
    """Return active storage mode for diagnostics."""
    if _redis_config():
        return "upstash-redis"
    if os.getenv("VERCEL"):
        return "vercel-tmp"
    return "local-disk"


def redis_get_json(key: str) -> Any | None:
    """Fetch and decode a JSON string stored under `key` in Upstash Redis."""
    cfg = _redis_config()
    if not cfg:
        return None
    url, token = cfg
    req = urllib.request.Request(
        f"{url}/get/{key}",
        headers={"Authorization": f"Bearer {token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            raw = payload.get("result")
            if raw is None:
                return None
            return json.loads(raw) if isinstance(raw, str) else raw
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError):
        return None


def redis_set_json(key: str, value: Any) -> bool:
    """Serialize `value` as JSON and store it in Upstash Redis via REST POST."""
    cfg = _redis_config()
    if not cfg:
        return False
    url, token = cfg
    body = json.dumps(["SET", key, json.dumps(value)]).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False
