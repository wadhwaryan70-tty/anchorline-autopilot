import os, shutil, pytest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Each test gets its own data/ dir; config is copied inline from the repo (no test-only config file)."""
    from autopilot import config
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "SITE", tmp_path / "site")
    for k in ["ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY", "ALPACA_ACCOUNT_NUMBER", "GEMINI_API_KEY", "BOT_GMAIL_APP_PASSWORD"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ALLOWED_SENDER", "karthik@example-school.test")
    monkeypatch.setenv("REPORT_TO", "karthik@example-school.test")
    monkeypatch.setenv("BOT_GMAIL_ADDRESS", "bot@example.test")
    yield tmp_path
