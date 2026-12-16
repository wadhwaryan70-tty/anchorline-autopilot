"""Append-only JSONL logs under data/, with secret redaction on every write."""
from __future__ import annotations
import json, os, re
from datetime import datetime, timezone
from . import config

_SECRET_ENV = ["ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY", "ALPACA_ACCOUNT_NUMBER", "GEMINI_API_KEY",
               "BOT_GMAIL_APP_PASSWORD", "ALLOWED_SENDER", "REPORT_TO", "BOT_GMAIL_ADDRESS"]
_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),          # Google API key
    re.compile(r"\b(PK|AK)[A-Z0-9]{16,}\b"),           # Alpaca key id
    re.compile(r"\bPA[0-9A-Z]{8,}\b"),                 # Alpaca paper account number
    re.compile(r"\b[a-z]{4} ?[a-z]{4} ?[a-z]{4} ?[a-z]{4}\b(?=.*app)", re.I),
]


def redact(text: str) -> str:
    for name in _SECRET_ENV:
        v = os.environ.get(name)
        if v and len(v) >= 6:
            text = text.replace(v, "[REDACTED]")
    for p in _PATTERNS[:3]:
        text = p.sub("[REDACTED]", text)
    return text


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path(name: str):
    return config.DATA / f"{name}.jsonl"


def append(name: str, row: dict) -> dict:
    config.DATA.mkdir(parents=True, exist_ok=True)
    row = {"ts": now_utc(), **row}
    line = redact(json.dumps(row, default=str, ensure_ascii=False))
    with open(path(name), "a") as f:
        f.write(line + "\n")
    return row


def read_jsonl(name: str) -> list[dict]:
    p = path(name)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def error(run_id: str, stage: str, msg: str) -> None:
    append("errors", {"run_id": run_id, "stage": stage, "error": redact(str(msg))[:500]})
