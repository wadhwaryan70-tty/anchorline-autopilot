"""Inbox: read only UNSEEN mail FROM the allowed sender; verify DKIM/DMARC on the topmost mx.google.com
Authentication-Results; parse with the conditions prompt; validate; clamp to limits.yaml; apply; acknowledge."""
from __future__ import annotations
import email, hashlib, imaplib, os, re
from email.utils import parseaddr
from email.message import Message
from typing import Any
from pydantic import BaseModel
from . import clock, config, llm, log, mailer


class Change(BaseModel):
    field: str
    value: Any


class Unsupported(BaseModel):
    request: str
    reason: str


class Parsed(BaseModel):
    is_change: bool
    changes: list[Change] = []
    restrictions: list[str] = []
    unsupported: list[Unsupported] = []
    ambiguities: list[str] = []


SCHEMA = {"type": "OBJECT", "properties": {
    "is_change": {"type": "BOOLEAN"},
    "changes": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"field": {"type": "STRING"}, "value": {"type": "STRING"}}, "required": ["field", "value"]}},
    "restrictions": {"type": "ARRAY", "items": {"type": "STRING"}},
    "unsupported": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"request": {"type": "STRING"}, "reason": {"type": "STRING"}}, "required": ["request", "reason"]}},
    "ambiguities": {"type": "ARRAY", "items": {"type": "STRING"}}},
    "required": ["is_change", "changes", "restrictions", "unsupported", "ambiguities"]}


def h(s: str) -> str:
    return hashlib.sha256(s.lower().encode()).hexdigest()[:10]


def sender_verified(msg: Message, allowed: str) -> tuple[bool, str]:
    """Exact From address AND the topmost mx.google.com Authentication-Results show dkim=pass or dmarc=pass.
    ARC headers, display names, Reply-To and body claims are ignored."""
    if not allowed:
        return False, "no allowed sender configured"
    frm = parseaddr(msg.get("From", ""))[1].strip().lower()
    if frm != allowed.strip().lower():
        return False, "from mismatch"
    ars = msg.get_all("Authentication-Results") or []
    top = next((a for a in ars if a.strip().lower().startswith("mx.google.com")), None)
    if not top:
        return False, "no mx.google.com authentication results"
    t = re.sub(r"\s+", " ", top.lower())
    domain = allowed.split("@")[-1].lower()
    dkim = re.search(r"dkim=pass[^;]*header\.(?:i|d)=@?([a-z0-9.\-]+)", t)
    dkim_ok = bool(dkim and (dkim.group(1) == domain or dkim.group(1).endswith("." + domain)))
    dmarc_ok = bool(re.search(rf"dmarc=pass[^;]*header\.from={re.escape(domain)}", t))
    if not (dkim_ok or dmarc_ok):
        return False, "dkim/dmarc not pass"
    return True, "ok"


def body_text(msg: Message) -> str:
    part = None
    if msg.is_multipart():
        for p in msg.walk():
            if p.get_content_type() == "text/plain" and not p.get_filename():
                part = p
                break
    else:
        part = msg
    if part is None:
        return ""
    txt = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
    # drop forwarded/quoted content: instructions inside a forwarded message are ignored
    txt = re.split(r"\n-{3,} ?Forwarded message|\nOn .{5,120} wrote:\n|\n>", txt)[0]
    return txt[:4000]


def clamp(changes: list[Change], limits: dict, current: dict) -> tuple[dict, list[str]]:
    applied, notes = {}, []
    for c in changes:
        f = c.field
        if f not in limits:
            notes.append(f"{f}: not changeable by email (ignored)")
            continue
        spec = limits[f]
        if spec.get("type") == "list":
            vals = c.value if isinstance(c.value, list) else [x.strip().upper() if "symbol" in f else x.strip() for x in str(c.value).split(",") if x.strip()]
            applied[f] = sorted(set((current.get(f) or []) + vals)) if "blocklist" in f else vals
            notes.append(f"{f}: {applied[f]}")
        elif spec.get("type") == "bool":
            applied[f] = str(c.value).strip().lower() in ("true", "yes", "1", "pause", "paused")
            notes.append(f"{f}: {applied[f]}")
        elif spec.get("type") == "time":
            if re.fullmatch(r"\d{1,2}:\d{2}", str(c.value).strip()):
                applied[f] = str(c.value).strip()
                notes.append(f"{f}: {applied[f]} (recorded; the cron schedule itself changes only by owner deploy)")
        else:
            try:
                req = float(str(c.value).strip().rstrip("%"))
            except ValueError:
                notes.append(f"{f}: unreadable value '{c.value}' (ignored)")
                continue
            val = min(max(req, spec["min"]), spec["max"])
            if isinstance(current.get(f), int) and not isinstance(current.get(f), bool):
                val = int(val)
            applied[f] = val
            notes.append(f"{f}: requested {req:g}, applied {val:g}" + (" per committee rule" if val != req else ""))
    return applied, notes


def process(raw: bytes, run_id: str, *, dry_run: bool = False, parse=None) -> dict:
    msg = email.message_from_bytes(raw)
    allowed = os.environ.get("ALLOWED_SENDER", "")
    ok, why = sender_verified(msg, allowed)
    mid_hash = h(msg.get("Message-ID", "") or str(len(raw)))
    if not ok:
        log.append("email_log", {"kind": "ignored", "msg_hash": mid_hash, "sender_hash": h(parseaddr(msg.get("From", ""))[1]), "why": why})
        return {"applied": False, "why": why}
    text = f"Subject: {msg.get('Subject', '')}\n\n{body_text(msg)}"
    if parse is None:
        def parse(t):
            return llm.generate_json("inbox", run_id, "conditions", f"Supported fields (use these exact names): {', '.join(config.limits())}\n<email untrusted=\"true\">{t}</email>", SCHEMA, Parsed.model_validate)
    try:
        p: Parsed = parse(text)
    except Exception as e:  # noqa: BLE001 - fail closed: change nothing
        log.error(run_id, "inbox_parse", type(e).__name__)
        log.append("email_log", {"kind": "verified", "msg_hash": mid_hash, "result": "parse_failed"})
        return {"applied": False, "why": "parse failed"}
    cur = config.conditions()
    applied, notes = ({}, [])
    if p.is_change and not p.ambiguities:
        applied, notes = clamp(p.changes, config.limits(), cur)
    for r in p.restrictions:
        notes.append(f"restriction noted (narrowing only): {r[:120]}")
    for u in p.unsupported:
        notes.append(f"unsupported: {u.request[:80]} ({u.reason[:80]})")
    for a in p.ambiguities:
        notes.append(f"ambiguous, nothing changed: {a[:120]}")
    summary = "; ".join(notes) or "no change requested"
    if applied:
        eff = {k: cur[k] for k in config.limits() if k in cur}
        eff.update(applied)
        row = {"version": cur["version"] + 1, "effective": eff, "applied": applied, "summary": summary,
               "source": "verified email", "msg_hash": mid_hash}
        if not dry_run:
            log.append("conditions", row)
    log.append("email_log", {"kind": "verified", "msg_hash": mid_hash, "result": "applied" if applied else "no_change", "summary": summary})
    try:
        mailer.send(f"[Anchorline Pilot] Conditions update received ({clock.stamp()})",
                    f"Received a conditions email from the investment head.\n\nResult: {summary}\n\n"
                    f"Effective {'now' if applied else 'n/a'}. Hard rules (paper only, risk gate, recipients, no margin, no shorting) cannot change.",
                    dry_run=dry_run)
    except Exception as e:  # noqa: BLE001
        log.error(run_id, "inbox_ack", type(e).__name__)
    return {"applied": bool(applied), "summary": summary}


def run(dry_run: bool = False) -> dict:
    run_id = f"{clock.today_et()}-inbox-{clock.now_et():%H%M}"
    allowed = os.environ.get("ALLOWED_SENDER", "")
    user, pw = os.environ.get("BOT_GMAIL_ADDRESS", ""), os.environ.get("BOT_GMAIL_APP_PASSWORD", "")
    if not (allowed and user and pw):
        log.append("runs", {"run_id": run_id, "job": "inbox", "status": "skipped", "note": "bot mailbox not configured"})
        return {"skipped": "bot mailbox not configured"}
    out = []
    try:
        M = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30)
        M.login(user, pw)
        M.select("INBOX")
        typ, data = M.uid("search", None, "UNSEEN", "FROM", f'"{allowed}"')
        for uid in (data[0].split() if data and data[0] else []):
            typ, d = M.uid("fetch", uid, "(BODY.PEEK[])")
            raw = d[0][1] if d and d[0] else b""
            out.append(process(raw, run_id, dry_run=dry_run))
            if not dry_run:
                M.uid("store", uid, "+FLAGS", "(\\Seen)")
        M.logout()
    except Exception as e:  # noqa: BLE001
        log.error(run_id, "inbox", type(e).__name__)
        return {"error": type(e).__name__}
    log.append("runs", {"run_id": run_id, "job": "inbox", "status": "done", "messages": len(out)})
    return {"messages": len(out), "results": out}
