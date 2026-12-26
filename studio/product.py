"""Opt-in product services: verified-email notifications and curated workflow kits."""
import json
import logging
from .operations import ops
import os
import smtplib
import ssl
from email.message import EmailMessage
from time import time
from uuid import uuid4
from urllib.parse import urlsplit

SCHEMA = """
CREATE TABLE IF NOT EXISTS verified_emails(owner TEXT PRIMARY KEY REFERENCES accounts(owner) ON DELETE CASCADE, at DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS verification_required(owner TEXT PRIMARY KEY REFERENCES accounts(owner) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS email_verification_codes(owner TEXT PRIMARY KEY REFERENCES accounts(owner) ON DELETE CASCADE,
 salt BYTEA NOT NULL, verifier BYTEA NOT NULL, sent_at DOUBLE PRECISION NOT NULL,
 expires DOUBLE PRECISION NOT NULL, attempts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS account_tokens(digest TEXT PRIMARY KEY,owner TEXT REFERENCES accounts(owner) ON DELETE CASCADE,purpose TEXT NOT NULL,expires DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS google_identities(subject TEXT PRIMARY KEY,owner TEXT UNIQUE REFERENCES accounts(owner) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS oauth_attempts(digest TEXT PRIMARY KEY,browser TEXT NOT NULL,verifier TEXT NOT NULL,expires DOUBLE PRECISION NOT NULL);
ALTER TABLE oauth_attempts ADD COLUMN IF NOT EXISTS link_owner TEXT REFERENCES accounts(owner) ON DELETE CASCADE;
ALTER TABLE oauth_attempts ADD COLUMN IF NOT EXISTS delete_session TEXT;
ALTER TABLE oauth_attempts ADD COLUMN IF NOT EXISTS link_session TEXT;
CREATE TABLE IF NOT EXISTS notification_settings(owner TEXT PRIMARY KEY REFERENCES accounts(owner) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS notification_outbox(id TEXT PRIMARY KEY,owner TEXT REFERENCES accounts(owner) ON DELETE CASCADE,job TEXT NOT NULL,kind TEXT NOT NULL,created DOUBLE PRECISION NOT NULL,due DOUBLE PRECISION NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,state TEXT NOT NULL,lease TEXT);
CREATE INDEX IF NOT EXISTS notification_delivery ON notification_outbox(state,due);
CREATE TABLE IF NOT EXISTS hook_receipts(hook TEXT NOT NULL,event_id TEXT NOT NULL,body_hash TEXT NOT NULL,job TEXT NOT NULL,created DOUBLE PRECISION NOT NULL,PRIMARY KEY(hook,event_id));
ALTER TABLE hook_receipts ADD COLUMN IF NOT EXISTS owner TEXT;
UPDATE hook_receipts h SET owner=j.owner FROM jobs j WHERE h.owner IS NULL AND h.job=j.id;
UPDATE hook_receipts h SET owner=t.owner FROM hooks t WHERE h.owner IS NULL AND h.hook=t.digest;
CREATE INDEX IF NOT EXISTS hook_receipts_owner ON hook_receipts(owner);
"""

KITS = {
    "csv-audit": ("CSV audit team", "data", "Validate, aggregate and independently check a CSV.", "Audit the dataset and summarize the verified totals."),
    "meeting-notes": ("Meeting action team", "notes", "Extract action items and cite the source.", "Extract decisions, action items and owners."),
    "research-review": ("Research review team", "research", "Search public sources, synthesize evidence and review the draft.", "Research the objective using credible public sources and cite the evidence."),
    "document-review": ("Document review team", "document", "Summarize an uploaded document locally.", "Summarize the document, key findings and limitations."),
    "python-package": ("Python development team", "python", "Develop a module and produce tests; isolated execution when configured.", "Build a Python module with tests for the objective."),
}

# Standalone tool templates for focused work, separate from multi-agent teams.
TOOL_KITS = {
    "tool-csv-validator": ("CSV validator", "validate", "Check CSV structure and columns.", "Validate the attached CSV."),
    "tool-writer": ("Writing assistant", "write", "Draft a Markdown deliverable.", "Write the requested deliverable."),
    "tool-document": ("Document analyst", "digest", "Use a local model to analyze a document.", "Analyze the attached document and cite supporting passages."),
    "tool-notes": ("Action extractor", "extract", "Extract action items from supplied text.", "Extract the action items from the attached notes."),
}


def origin():
    value = os.getenv("ATHENA_PUBLIC_ORIGIN", "").rstrip("/")
    try:
        u = urlsplit(value)
        _ = u.port
    except ValueError:
        return None
    if not u.hostname or u.username or u.password or u.path or u.query or u.fragment:
        return None
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1")):
        return value
    return None


def mail_enabled():
    return bool(origin() and os.getenv("ATHENA_SMTP_HOST") and os.getenv("ATHENA_SMTP_FROM"))


def require_verification():
    # Offline installations can still create local accounts; production must
    # have a way to verify new accounts before granting workspace access.
    return mail_enabled() or os.getenv("ATHENA_PRODUCTION") == "1"


def verification_pending(c, owner):
    # Accounts created offline are not exempt when an installation becomes public.
    return not verified(c, owner) and (os.getenv("ATHENA_PRODUCTION") == "1" or
            bool(c.execute("SELECT 1 FROM verification_required WHERE owner=?", (owner,)).fetchone()))


def _send_mail(to, subject, body):
    if not mail_enabled():
        raise RuntimeError("Email service unavailable.")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["ATHENA_SMTP_FROM"], to, subject
    msg.set_content(body)
    context = ssl.create_default_context()
    host = os.environ["ATHENA_SMTP_HOST"]
    implicit = os.getenv("ATHENA_SMTP_MODE", "starttls") == "ssl"
    port = int(os.getenv("ATHENA_SMTP_PORT", "465" if implicit else "587"))
    client = smtplib.SMTP_SSL(host, port, timeout=12, context=context) if implicit else smtplib.SMTP(host, port, timeout=12)
    with client as smtp:
        if not implicit:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
        if os.getenv("ATHENA_SMTP_USER"):
            smtp.login(os.environ["ATHENA_SMTP_USER"], os.environ["ATHENA_SMTP_PASSWORD"])
        smtp.send_message(msg)


def send_mail(to, subject, body):
    try:
        _send_mail(to, subject, body)
    except Exception as exc:
        ops.signal("smtp_failed")
        logging.warning("SMTP delivery failed: type=%s", type(exc).__name__)
        raise
    else:
        ops.signal("smtp_sent")


def catalog():
    from . import tools
    return ([{"id": k, "kind":"team", "name": n, "flow": f, "description": d, "tools": tools.FLOWS[f]}
             for k, (n, f, d, _) in KITS.items()] +
            [{"id": k, "kind":"tool", "name": n, "flow":"manual", "description": d, "tools":[t]}
             for k, (n,t,d,_) in TOOL_KITS.items()])


def install(c, owner, kit):
    from . import engine as e, tools, policy, limits
    if not isinstance(kit,str) or kit not in KITS.keys()|TOOL_KITS.keys():
        raise ValueError("Unknown marketplace kit.")
    if kit in TOOL_KITS:
        name, tool, _, goal = TOOL_KITS[kit]
        flow="manual"
        role,_,_,instruction=tools.TOOLS[tool]
        plan=[dict(role=role,tool=tool,inputs=[],instruction=instruction)]
    else:
        name, flow, _, goal = KITS[kit]
        plan = tools.build(flow, goal, False)
    policy.check_plan(policy.load(c, owner), plan)
    if any(n["tool"] not in e.allowed() for n in plan):
        raise ValueError("This kit needs tools not enabled on this installation.")
    cfg, _ = e.configure(dict(goal=goal, name=name, provider="Local", calls=8, agents=12, seconds=600, money=0,
                              verify=flow=="research"))
    if cfg.get("verify"):
        plan = e.independent(cfg,e.add_reviews(plan))
    cfg.update(flow=flow, plan=plan)
    limits.check_library(c,owner,"template",name)
    # Do not replace a user's customized template.
    c.execute("INSERT INTO library VALUES(?,?,?,?) ON CONFLICT(owner,kind,name) DO NOTHING",
              (owner, "template", name, json.dumps(cfg)))
    return {"name": name}


def verified(c, owner):
    return bool(c.execute("SELECT 1 FROM verified_emails WHERE owner=?", (owner,)).fetchone())


def notifications(c, owner, enabled=None):
    if enabled is True:
        if not mail_enabled() or not verified(c, owner):
            raise ValueError("Verify your email and configure SMTP before enabling notifications.")
        c.execute("INSERT INTO notification_settings VALUES(?) ON CONFLICT DO NOTHING", (owner,))
    elif enabled is False:
        c.execute("DELETE FROM notification_settings WHERE owner=?", (owner,))
        c.execute("UPDATE notification_outbox SET state='cancelled' WHERE owner=? AND state IN ('pending','sending')", (owner,))
    return bool(c.execute("SELECT 1 FROM notification_settings WHERE owner=?", (owner,)).fetchone())


def enqueue(c, job, kind):
    if kind not in ("finished", "blocked", "cancelled"):
        return
    # Only send an opaque run ID and state, never goals, outputs or source data.
    c.execute("""INSERT INTO notification_outbox(id,owner,job,kind,created,due,state)
                 SELECT ?,j.owner,j.id,?,?,?,'pending' FROM jobs j
                 JOIN notification_settings n ON n.owner=j.owner WHERE j.id=?""",
              (uuid4().hex, kind, time(), time(), job))


def deliver_one():
    from . import engine as e
    if not mail_enabled():
        return False
    now, lease = time(), uuid4().hex
    with e.db() as c:
        c.execute("DELETE FROM notification_outbox WHERE created<?", (now-30*86400,))
        c.execute("UPDATE notification_outbox SET state='failed' WHERE state='sending' AND due<=? AND attempts>=5", (now,))
        c.execute("DELETE FROM hook_receipts WHERE created<?", (now-30*86400,))
        row = c.execute("""SELECT o.*,a.email FROM notification_outbox o JOIN accounts a ON a.owner=o.owner
                           JOIN notification_settings n ON n.owner=o.owner JOIN verified_emails v ON v.owner=o.owner
                           WHERE o.state IN ('pending','sending') AND o.due<=? AND o.attempts<5
                           ORDER BY o.created LIMIT 1""", (now,)).fetchone()
        if not row:
            return False
        c.execute("UPDATE notification_outbox SET state='sending',attempts=attempts+1,due=?,lease=? WHERE id=?",
                  (now+120, lease, row["id"]))
    try:
        send_mail(row["email"], "Athena run " + row["kind"],
                  f"Run {row['job']} is {row['kind']}. Sign in to {origin()} to view it.")
        state = "sent"
    except Exception:
        state = "failed" if row["attempts"] >= 4 else "pending"
    with e.db() as c:
        c.execute("UPDATE notification_outbox SET state=?,due=?,lease=NULL WHERE id=? AND lease=? AND state='sending'",
                  (state, time()+min(3600,60*2**row["attempts"]), row["id"], lease))
    return True
