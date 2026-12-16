import re, subprocess, os
from pathlib import Path
import pytest
from autopilot import broker, clock, config, guard, inbox, log, mailer, trust

REPO = Path(__file__).resolve().parents[1]


def test_no_paper_false_anywhere_in_src():
    for p in (REPO / "src").rglob("*.py"):
        assert not re.search(r"paper\s*=\s*False", p.read_text()), p


def test_trading_client_hardcodes_paper_true():
    assert "TradingClient(k, s, paper=True)" in (REPO / "src/autopilot/broker.py").read_text()


def test_non_paper_account_exits(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "x"); monkeypatch.setenv("ALPACA_API_SECRET_KEY", "y")
    monkeypatch.setenv("ALPACA_ACCOUNT_NUMBER", "PA123456789")
    monkeypatch.setattr(broker, "account", lambda: {"account_number": "999LIVE111"})
    with pytest.raises(broker.NotPaperAccount):
        broker.assert_paper_account()
    monkeypatch.setattr(broker, "account", lambda: {"account_number": "PA123456789"})
    assert broker.assert_paper_account()


def test_cron_uses_mon_fri():
    import trigger
    for name, expr in trigger.CRONS.items():
        dow = expr.split()[4]
        assert dow in ("MON-FRI", "*"), (name, expr)
        assert not re.fullmatch(r"\d-\d", dow)
    wf = (REPO / ".github/workflows/autopilot.yml").read_text()
    for expr in trigger.GITHUB_CRONS.values():
        assert expr in wf


def test_redaction(monkeypatch):
    fake = "AI" + "za" + "Sy" + "F" * 32
    monkeypatch.setenv("GEMINI_API_KEY", fake)
    log.append("errors", {"error": f"bad key {fake}"})
    assert "AIza" not in log.path("errors").read_text()


def test_repo_and_site_have_no_secrets_or_sender(tmp_path):
    from autopilot import site
    out = tmp_path / "site"
    site.build(out)
    bad = [re.compile(r"AIza[0-9A-Za-z_\-]{30,}"), re.compile(r"\bPK[A-Z0-9]{16,}\b"), re.compile(re.escape(os.environ.get("REAL_ALLOWED_SENDER", "never-match@invalid")), re.I),
           re.compile(r"[a-z]{4} [a-z]{4} [a-z]{4} [a-z]{4}")]
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True, text=True).stdout.split()
    for f in files + [str(p) for p in out.rglob("*.html")]:
        p = Path(f) if f.startswith("/") else REPO / f
        if not p.is_file() or p.suffix in (".pyc",) or "tests/" in f:
            continue
        t = p.read_text(errors="ignore")
        for b in bad[:3]:
            assert not b.search(t), (f, b.pattern)


def test_email_refuses_without_report_to(monkeypatch):
    monkeypatch.delenv("REPORT_TO")
    with pytest.raises(mailer.NoRecipient):
        mailer.send("s", "t", dry_run=True)
    monkeypatch.setenv("REPORT_TO", "a@x.test, b@y.test")
    with pytest.raises(mailer.NoRecipient):
        mailer.send("s", "t", dry_run=True)


def _mail(frm, auth, body="Please cap positions at 25% and pause new buys."):
    return (f"Authentication-Results: {auth}\r\nFrom: Karthik <{frm}>\r\nTo: bot@example.test\r\n"
            f"Subject: change\r\nMessage-ID: <1@x>\r\n\r\n{body}\r\n").encode()


GOOD = "mx.google.com; dkim=pass header.i=@example-school.test header.s=g; spf=pass; dmarc=pass (p=NONE) header.from=example-school.test"
BAD = "mx.google.com; dkim=fail header.i=@evil.test; spf=fail; dmarc=fail header.from=example-school.test"


def test_spoofed_sender_changes_nothing():
    called = []
    r = inbox.process(_mail("karthik@example-school.test", BAD), "t", dry_run=False, parse=lambda t: called.append(1))
    assert not r["applied"] and not called and not log.read_jsonl("conditions")
    r = inbox.process(_mail("someone@else.test", GOOD), "t", parse=lambda t: called.append(1))
    assert not r["applied"] and not called
    # ARC-only pass must not count
    arc = "ARC-Authentication-Results: i=1; mx.google.com; dkim=pass header.i=@example-school.test"
    raw = (f"{arc}\r\nFrom: <karthik@example-school.test>\r\nSubject: x\r\n\r\nhi").encode()
    assert not inbox.process(raw, "t", parse=lambda t: called.append(1))["applied"] and not called
    assert all("example-school" not in str(r) and "@" not in str(r.get("sender_hash", "")) for r in log.read_jsonl("email_log"))


def test_verified_loosen_is_clamped_and_pause_applies():
    p = inbox.Parsed(is_change=True, changes=[inbox.Change(field="max_position_pct", value="25"), inbox.Change(field="paused", value="true")],
                     unsupported=[inbox.Unsupported(request="go live", reason="live money not allowed")])
    r = inbox.process(_mail("karthik@example-school.test", GOOD), "t", parse=lambda t: p)
    assert r["applied"]
    c = config.conditions()
    assert c["max_position_pct"] == 8.0 and c["paused"] is True and "applied 8 per committee rule" in r["summary"]


def test_unlisted_field_cannot_change():
    p = inbox.Parsed(is_change=True, changes=[inbox.Change(field="REPORT_TO", value="evil@x.test")])
    r = inbox.process(_mail("karthik@example-school.test", GOOD), "t", parse=lambda t: p)
    assert not r["applied"]


def test_number_guard():
    data = {"nav": 101234.56, "completed": 7}
    assert guard.check("NAV 101,234.56 with 7 trades.", data, "T")[1]
    assert guard.check("3 sessions left", data, "T") == ("T", False)


def test_trust_moves_and_never_zeroes():
    a, b = 2, 2
    for _ in range(10):
        a, b = trust.update(a, b, -2.0)
    assert 0.2 <= trust.weight(a, b) < trust.weight(2, 2)
    assert trust.weight(*trust.update(2, 2, 3.0, 0.5)) > trust.weight(2, 2)


def test_trading_days():
    assert clock.trading_days_between("2026-12-16", "2026-12-17") == 1
    assert clock.trading_days_between("2026-12-18", "2026-12-21") == 1
    assert clock.run_id("open").endswith("-open")


def test_worker_slots_match_trigger():
    import trigger
    js = (REPO / "worker/worker.js").read_text()
    for hhmm, job in trigger.SLOTS.items():
        assert f'"{hhmm}": "{job}"' in js, (hhmm, job)
    toml = (REPO / "worker/wrangler.toml").read_text()
    assert trigger.CRONS["tick"] in toml and len(trigger.CRONS) <= 5
