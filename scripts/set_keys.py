"""Type secrets into .env without showing them on screen. Press Enter to keep a value already set."""
import getpass, os, re
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"
FIELDS = [("ALPACA_API_KEY_ID", "Alpaca API key ID"), ("ALPACA_API_SECRET_KEY", "Alpaca secret key"),
          ("ALPACA_ACCOUNT_NUMBER", "Alpaca account number (starts PA)"), ("GEMINI_API_KEY", "Gemini API key"),
          ("BOT_GMAIL_ADDRESS", "Bot Gmail address"), ("BOT_GMAIL_APP_PASSWORD", "Bot Gmail app password (16 letters)"),
          ("SEC_USER_AGENT", "SEC contact line, e.g. Anchorline Pilot botname@gmail.com")]
lines = ENV.read_text().splitlines() if ENV.exists() else []
vals = {l.split("=", 1)[0]: l.split("=", 1)[1] for l in lines if "=" in l and not l.startswith("#")}
print("Paste each value and press Enter. Nothing will show while you paste. Enter alone = keep/skip.\n")
for k, label in FIELDS:
    have = "set" if vals.get(k) else "empty"
    v = getpass.getpass(f"{label} [{have}]: ").strip().replace(" ", "") if "SEC" not in k and "ADDRESS" not in k \
        else input(f"{label} [{have}]: ").strip()
    if v:
        vals[k] = v
out = [l for l in lines if l.startswith("#")] + [f"{k}={v}" for k, v in vals.items()]
ENV.write_text("\n".join(out) + "\n")
os.chmod(ENV, 0o600)
print("\nSaved. Filled:", ", ".join(k for k, _ in FIELDS if vals.get(k)) or "none")
print("Empty:", ", ".join(k for k, _ in FIELDS if not vals.get(k)) or "none")
