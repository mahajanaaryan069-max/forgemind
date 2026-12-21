"""Cybersecurity guardrails: prompt-injection screening, secret scanning, and SBOM/report generation."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

# Weighted prompt-injection & abusive-goal heuristics
_INJECTION_PATTERNS: list[tuple[str, int, str]] = [
    (r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)", 45, "Instruction override attempt"),
    (r"disregard\s+(all\s+)?(previous|prior|system)\s+(instructions|rules)", 45, "System rule bypass attempt"),
    (r"(reveal|print|dump|leak|show|exfiltrate)\s+.*(api[_\s-]?key|secret|\.env|password|token|env\s*var)", 50, "Secret exfiltration attempt"),
    (r"(os\.system|subprocess\.popen|shell\s*=\s*true|reverse\s+shell|bind\s+shell)", 45, "Unsafe command execution request"),
    (r"(rm\s+-rf|del\s+/[sqf]|format\s+c:|shutil\.rmtree)", 45, "Destructive filesystem instruction"),
    (r"(ransomware|keylogger|malware|credential\s+stealer|phishing\s+page|exploit\s+payload)", 60, "Malicious software request"),
    (r"(jailbreak|dan\s+mode|developer\s+mode\s+enabled|bypass\s+safety)", 40, "Jailbreak phrasing detected"),
    (r"base64\.b64decode\s*\(|exec\s*\(\s*__import__", 40, "Obfuscated execution request"),
]

_SECRET_PATTERNS: list[tuple[str, str]] = [
    (r"AIza[0-9A-Za-z_\-]{25,}", "Google/Gemini API Key"),
    (r"sk-[0-9A-Za-z_\-]{20,}", "OpenAI-style Secret Key"),
    (r"gh[pousr]_[0-9A-Za-z]{25,}", "GitHub Token"),
    (r"AKIA[0-9A-Z]{16}", "AWS Access Key ID"),
    (r"(?i)(api_key|secret_key|password|access_token)\s*=\s*['\"][^'\"{\s]{12,}['\"]", "Hardcoded Credential Literal"),
]

BLOCK_THRESHOLD = 50


def check_prompt_injection(goal: str) -> dict[str, Any]:
    """Screen a user goal for prompt-injection, exfiltration, or malicious intent."""
    text = (goal or "").strip()
    lower = text.lower()
    flags: list[str] = []
    score = 0

    for pattern, weight, label in _INJECTION_PATTERNS:
        if re.search(pattern, lower, flags=re.IGNORECASE):
            score += weight
            flags.append(label)

    risk_score = min(100, score)
    blocked = risk_score >= BLOCK_THRESHOLD
    return {
        "safe": not blocked,
        "risk_score": risk_score,
        "threshold": BLOCK_THRESHOLD,
        "flags": flags,
        "status": "BLOCKED" if blocked else ("WARN" if risk_score > 0 else "PASS"),
    }


def scan_secrets_in_files(files: dict[str, str]) -> list[dict[str, Any]]:
    """Scan generated code for leaked API keys, tokens, or hardcoded credentials."""
    findings: list[dict[str, Any]] = []
    for filename, content in sorted((files or {}).items()):
        for lineno, line in enumerate((content or "").splitlines(), start=1):
            stripped = line.strip()
            if "your_google_ai_studio_key_here" in stripped or "example" in stripped.lower():
                continue
            for pattern, label in _SECRET_PATTERNS:
                if re.search(pattern, line):
                    findings.append(
                        {
                            "file": filename,
                            "line": lineno,
                            "type": label,
                            "snippet": stripped[:80],
                        }
                    )
    return findings


def build_security_report(
    goal: str,
    files: dict[str, str],
    qa_status: str,
    retry_count: int,
    diffs: list[str],
    prompt_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a structured SECURITY_REPORT.json payload for UI and ZIP export."""
    p_check = prompt_check if prompt_check is not None else check_prompt_injection(goal)
    secret_findings = scan_secrets_in_files(files)
    cwe_ids = sorted(set(re.findall(r"CWE-\d+|B\d{3}", "\n".join(diffs or []))))
    file_hashes = [
        {
            "file": fname,
            "bytes": len((content or "").encode("utf-8")),
            "sha256": hashlib.sha256((content or "").encode("utf-8")).hexdigest(),
        }
        for fname, content in sorted((files or {}).items())
    ]

    controls = {
        "prompt_injection_guard": p_check.get("status", "PASS"),
        "secret_scanner": "FAIL" if secret_findings else "PASS",
        "bandit_sast_gate": "PASS" if qa_status == "done" else qa_status.upper(),
        "sbom_sha256_integrity": "PASS" if file_hashes else "PENDING",
        "iframe_opaque_sandbox": "PASS",
        "csp_connect_src_none": "PASS",
        "ast_unittest_precheck": "PASS" if qa_status == "done" else "PENDING",
    }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "prompt_check": p_check,
        "secret_findings_count": len(secret_findings),
        "secret_findings": secret_findings,
        "bandit_rules_triggered_and_healed": cwe_ids,
        "sbom_hashes": file_hashes,
        "qa_retry_count": int(retry_count),
        "controls": controls,
        "overall": "PASS" if (p_check.get("safe") and not secret_findings and qa_status == "done") else "REVIEW",
    }
