"""Fail (exit 1) if any key-shaped string, app password or the allowed sender address appears in the given paths."""
import os, re, sys
from pathlib import Path

PATTERNS = {
    "google_api_key": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    "alpaca_key": re.compile(r"\b(PK|AK)[A-Z0-9]{16,}\b"),
    "alpaca_secret": re.compile(r"\b[A-Za-z0-9]{40}\b(?=[^\n]*secret)", re.I),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
}
literal = [v for k in ("ALLOWED_SENDER", "REPORT_TO", "ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY", "GEMINI_API_KEY",
                       "BOT_GMAIL_APP_PASSWORD", "ALPACA_ACCOUNT_NUMBER") if (v := os.environ.get(k, "").strip()) and len(v) >= 6]
bad = 0
for root in sys.argv[1:] or ["."]:
    for p in Path(root).rglob("*"):
        if not p.is_file() or ".git/" in str(p) or ".venv" in str(p) or p.name == ".env" or "secret_scan" in p.name:
            continue
        try:
            t = p.read_text(errors="ignore")
        except Exception:
            continue
        for name, rx in PATTERNS.items():
            if rx.search(t):
                print(f"FOUND {name} in {p}"); bad += 1
        for v in literal:
            if v.lower() in t.lower():
                print(f"FOUND configured secret/sender value in {p}"); bad += 1
print("secret scan:", "FAIL" if bad else "clean")
sys.exit(1 if bad else 0)
