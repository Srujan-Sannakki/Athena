"""Single-use mailbox recovery and optional Google authorization-code login."""
import base64
import hashlib
import os
import re
import secrets
from time import time
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from fastapi.responses import RedirectResponse

from . import accounts, engine as e, product, limits

GOOGLE_COOKIE = "athena_google"
CALLBACK = "/studio-api/google/callback"
OTP_TTL = 600
OTP_RESEND_SECONDS = 30
OTP_MAX_ATTEMPTS = 5


def google_enabled():
    return bool(product.origin() and os.getenv("ATHENA_GOOGLE_CLIENT_ID") and os.getenv("ATHENA_GOOGLE_CLIENT_SECRET"))


def status(owner=None):
    out = {"google": google_enabled(), "mail": product.mail_enabled(), "verified": False, "notifications": False, "googleLinked": False,
           "verificationRequired": False, "registrationAvailable": not product.require_verification() or product.mail_enabled(),
           "registrationPasswordMin": accounts.new_password_minimum()}
    if owner:
        with e.db(read=True) as c:
            out.update(verified=product.verified(c, owner), notifications=product.notifications(c, owner),
                       verificationRequired=product.verification_pending(c, owner),
                       googleLinked=bool(c.execute("SELECT 1 FROM google_identities WHERE owner=?",(owner,)).fetchone()))
    return out


def issue_token(c, owner, purpose):
    token = secrets.token_urlsafe(32)
    c.execute("DELETE FROM account_tokens WHERE expires<=?", (time(),))
    c.execute("DELETE FROM account_tokens WHERE owner=? AND purpose=?", (owner, purpose))
    c.execute("INSERT INTO account_tokens VALUES(?,?,?,?)", (accounts.digest(token), owner, purpose, time()+1800))
    return token


def issue_verification_code(c, owner):
    # Serialize issuance and redemption per account, including the first send.
    c.execute("SELECT owner FROM accounts WHERE owner=? FOR NO KEY UPDATE", (owner,)).fetchone()
    if product.verified(c, owner):
        return None
    now = time()
    row = c.execute("SELECT sent_at FROM email_verification_codes WHERE owner=?", (owner,)).fetchone()
    if row and now - row["sent_at"] < OTP_RESEND_SECONDS:
        raise HTTPException(429, "Wait 30 seconds before requesting another code.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_bytes(16)
    verifier = accounts.password_hash(code, salt)
    c.execute("DELETE FROM account_tokens WHERE owner=? AND purpose='verify'", (owner,))
    c.execute("""INSERT INTO email_verification_codes(owner,salt,verifier,sent_at,expires,attempts)
                 VALUES(?,?,?,?,?,0) ON CONFLICT(owner) DO UPDATE SET salt=excluded.salt,
                 verifier=excluded.verifier,sent_at=excluded.sent_at,expires=excluded.expires,attempts=0""",
              (owner, salt, verifier, now, now + OTP_TTL))
    return code


def deliver_token(email, purpose, token, background=None):
    def send():
        if purpose == "verify":
            product.send_mail(email, "Your Athena verification code",
                              f"Your Athena verification code is: {token}\n\nEnter this six-digit code in Athena. It expires in 10 minutes and can be used once. Do not share it with anyone. If you did not request it, ignore this email.")
        else:
            product.send_mail(email, "Athena password recovery",
                              f"Open {product.origin()}/#reset={token}\nThis link expires in 30 minutes and can be used once. If you did not request it, ignore this email.")

    def quietly_send():
        try:
            send()
        except Exception:
            # Do not log tokens or disclose account existence. A signed-in
            # user can resend verification explicitly if delivery failed.
            pass
    if background is not None:
        background.add_task(quietly_send)
    elif purpose == "verify":
        try:
            send()
        except Exception:
            raise HTTPException(503, "Email could not be sent. Try again later.") from None
    else:
        quietly_send()


def request_mail(request, action, data, background=None):
    if not product.mail_enabled():
        raise HTTPException(503, "Email service not configured.")
    if action == "verify_request":
        current = accounts.current(request)
        if not current:
            raise HTTPException(401, "Sign in first.")
        owner, email = current
        purpose = "verify"
    else:
        email = accounts.validate(data.get("email"), "temporary-password")
        owner, purpose = None, "reset"
    accounts.throttle(request, email)
    with e.db() as c:
        if purpose == "reset":
            found = c.execute("SELECT owner FROM accounts WHERE email=?", (email,)).fetchone()
            owner = found["owner"] if found else None
            if not owner or not product.verified(c, owner):
                return {"ok": True}
        elif product.verified(c, owner):
            return {"ok": True}
        token = issue_verification_code(c, owner) if purpose == "verify" else issue_token(c, owner, purpose)
    # Resends report delivery errors; recovery is intentionally generic.
    if token:
        deliver_token(email, purpose, token, background if purpose=="reset" else None)
    return {"ok": True}


def redeem_verification_code(request, code):
    current = accounts.current(request) if request else None
    if not current:
        raise HTTPException(401, "Sign in to the account requesting verification.")
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        raise HTTPException(400, "Enter the six-digit verification code.")
    owner = current[0]
    error = "Invalid or expired verification code. Request another code if needed."
    matched = False
    with e.db() as c:
        c.execute("SELECT owner FROM accounts WHERE owner=? FOR NO KEY UPDATE", (owner,)).fetchone()
        row = c.execute("SELECT * FROM email_verification_codes WHERE owner=? FOR UPDATE", (owner,)).fetchone()
        if row and row["expires"] > time() and row["attempts"] < OTP_MAX_ATTEMPTS:
            matched = secrets.compare_digest(accounts.password_hash(code, row["salt"]), row["verifier"])
            if matched:
                c.execute("DELETE FROM email_verification_codes WHERE owner=?", (owner,))
                c.execute("INSERT INTO verified_emails VALUES(?,?) ON CONFLICT DO NOTHING", (owner, time()))
                c.execute("DELETE FROM verification_required WHERE owner=?", (owner,))
            else:
                c.execute("UPDATE email_verification_codes SET attempts=attempts+1 WHERE owner=?", (owner,))
                if row["attempts"] + 1 >= OTP_MAX_ATTEMPTS:
                    error = "Too many incorrect codes. Request a new verification code."
    # Raise only after committing the failed-attempt increment.
    if not matched:
        raise HTTPException(400, error)
    return {"ok": True}


def redeem(action, data, request=None):
    if action == "verify":
        return redeem_verification_code(request, data.get("code"))
    purpose = "reset"
    token = data.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(400, "Invalid or expired link.")
    password = data.get("password")
    accounts.validate("valid@example.org", password)
    accounts.validate_new_password("", password)
    salt = secrets.token_bytes(16)
    verifier = accounts.password_hash(password, salt)
    with e.db() as c:
        row = c.execute("""SELECT t.owner,a.email FROM account_tokens t JOIN accounts a ON a.owner=t.owner
                           WHERE t.digest=? AND t.purpose=? AND t.expires>?""",
                        (accounts.digest(token), purpose, time())).fetchone()
        if not row:
            raise HTTPException(400, "Invalid or expired link.")
        owner = row["owner"]
        accounts.validate_new_password(row["email"], password)
        c.execute("UPDATE accounts SET salt=?,verifier=? WHERE owner=?", (salt, verifier, owner))
        c.execute("DELETE FROM logins WHERE owner=?", (owner,))
        c.execute("DELETE FROM account_tokens WHERE owner=?", (owner,))
        c.execute("DELETE FROM email_verification_codes WHERE owner=?", (owner,))
        c.execute("DELETE FROM oauth_attempts WHERE link_owner=?", (owner,))
    return {"ok": True}


def google_start(response, request=None, data=None):
    if not google_enabled():
        raise HTTPException(404, "Google login unavailable.")
    link_owner = None
    delete_session = None
    link_session = None
    link_verifier = None
    if data and data.get("delete") is True:
        accounts.require_confirmation(data)
        if data.get("link") is True:
            raise HTTPException(422, "Choose only one Google account action.")
        current = accounts.current(request)
        if not current:
            raise HTTPException(401, "Sign in before deleting your account.")
        link_owner = current[0]
        delete_session = accounts.digest(request.cookies.get(accounts.COOKIE, ""))
    elif data and data.get("link") is True:
        current = accounts.current(request)
        if not current:
            raise HTTPException(401,"Sign in first.")
        owner,email = current
        password = data.get("password")
        accounts.validate(email,password,existing=True)
        accounts.throttle(request,email)
        with e.db(read=True) as c:
            account = c.execute("SELECT salt,verifier FROM accounts WHERE owner=?",(owner,)).fetchone()
        if not account or not secrets.compare_digest(accounts.password_hash(password,account["salt"]),account["verifier"]):
            raise HTTPException(422,"Incorrect password.")
        link_owner=owner
        link_session=accounts.digest(request.cookies.get(accounts.COOKIE, ""))
        link_verifier=account["verifier"]
    state, browser, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with e.db() as c:
        if delete_session:
            accounts.require_delete_session(c, link_owner, delete_session)
            if not c.execute("SELECT 1 FROM google_identities WHERE owner=?", (link_owner,)).fetchone():
                raise HTTPException(422, "No Google identity is linked. Confirm with your password.")
        if link_session:
            accounts.require_delete_session(c, link_owner, link_session)
            if not c.execute("SELECT 1 FROM accounts WHERE owner=? AND verifier=?", (link_owner, link_verifier)).fetchone():
                raise HTTPException(401, "Sign in again before linking Google.")
        c.execute("DELETE FROM oauth_attempts WHERE expires<=?", (time(),))
        c.execute("INSERT INTO oauth_attempts(digest,browser,verifier,expires,link_owner,delete_session,link_session) VALUES(?,?,?,?,?,?,?)",
                  (accounts.digest(state), accounts.digest(browser), verifier, time()+600, link_owner, delete_session, link_session))
    response.set_cookie(GOOGLE_COOKIE, browser, httponly=True, secure=product.origin().startswith("https:"), samesite="lax", max_age=600)
    return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(dict(
        client_id=os.environ["ATHENA_GOOGLE_CLIENT_ID"], redirect_uri=product.origin()+CALLBACK,
        response_type="code", scope="openid email", state=state, code_challenge=challenge, code_challenge_method="S256",
        prompt="select_account"))}


def google_callback(request, state, code, background=None):
    if not google_enabled() or not state or not code or len(state)>128 or len(code)>4096:
        raise HTTPException(400, "Google sign-in could not be completed.")
    with e.db() as c:
        row = c.execute("DELETE FROM oauth_attempts WHERE digest=? AND browser=? AND expires>? RETURNING verifier,link_owner,delete_session,link_session",
                        (accounts.digest(state), accounts.digest(request.cookies.get(GOOGLE_COOKIE, "")), time())).fetchone()
        if not row:
            raise HTTPException(400, "Google sign-in expired. Start again.")
    try:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            r = client.post("https://oauth2.googleapis.com/token", data=dict(code=code,
                client_id=os.environ["ATHENA_GOOGLE_CLIENT_ID"], client_secret=os.environ["ATHENA_GOOGLE_CLIENT_SECRET"],
                redirect_uri=product.origin()+CALLBACK, grant_type="authorization_code", code_verifier=row["verifier"]))
            r.raise_for_status()
            access_token = r.json()["access_token"]
            r = client.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": "Bearer "+access_token})
            r.raise_for_status()
            claims = r.json()
        subject = claims["sub"]
        if claims.get("email_verified") is not True or not isinstance(subject, str) or not 1<=len(subject)<=255:
            raise ValueError("Unverified identity")
        email = accounts.validate(claims["email"], "temporary-password")
    except (httpx.HTTPError, KeyError, ValueError, TypeError, HTTPException):
        raise HTTPException(400, "Google sign-in could not be completed.") from None
    # Gmail is authoritative for Gmail addresses. For other domains, keep
    # mailbox ownership separate from Google identity (even if email_verified).
    authoritative = email.endswith("@gmail.com")
    link_owner=row["link_owner"]
    delete_session=row["delete_session"]
    link_session=row["link_session"]
    if delete_session:
        with e.db() as c:
            accounts.require_delete_session(c, link_owner, delete_session)
            if not c.execute("SELECT 1 FROM google_identities WHERE owner=? AND subject=?", (link_owner, subject)).fetchone():
                raise HTTPException(403, "Choose the Google account linked to this Athena account. Nothing was deleted.")
            accounts.purge(c, link_owner)
        response = RedirectResponse("/", status_code=303)
        accounts.clear_cookies(response)
        return response
    token = secrets.token_hex(32)
    verification_token = None
    with e.db() as c:
        row = c.execute("SELECT owner FROM google_identities WHERE subject=?", (subject,)).fetchone()
        if link_owner:
            # A link started before logout or a password reset cannot complete.
            if not link_session:
                raise HTTPException(401, "Start Google linking again.")
            accounts.require_delete_session(c, link_owner, link_session)
            target=c.execute("SELECT email FROM accounts WHERE owner=?",(link_owner,)).fetchone()
            if not target or target["email"]!=email or (row and row["owner"]!=link_owner):
                raise HTTPException(409,"Google identity does not match the account being linked.")
            previous=c.execute("SELECT subject FROM google_identities WHERE owner=?",(link_owner,)).fetchone()
            if previous and previous["subject"]!=subject:
                raise HTTPException(409,"A different Google identity is already linked.")
            c.execute("INSERT INTO google_identities VALUES(?,?) ON CONFLICT DO NOTHING",(subject,link_owner))
            linked = c.execute("SELECT owner FROM google_identities WHERE subject=?", (subject,)).fetchone()
            if not linked or linked["owner"] != link_owner:
                raise HTTPException(409, "Google identity is already linked to another account.")
            owner=link_owner
        elif row:
            owner = row["owner"]
        else:
            if c.execute("SELECT 1 FROM accounts WHERE email=?", (email,)).fetchone():
                raise HTTPException(409, "An account already uses this email. Sign in with its password, then link Google from Profile settings.")
            if not authoritative and product.require_verification() and not product.mail_enabled():
                raise HTTPException(503, "This email address requires mailbox verification, but email delivery is unavailable.")
            if not limits.registration_available(c):
                raise HTTPException(503,"Registration capacity reached. Try again later.")
            owner = "user-"+secrets.token_hex(24)
            # No usable password until the mailbox is verified and a reset is completed.
            c.execute("INSERT INTO accounts VALUES(?,?,?,?)", (email, owner, secrets.token_bytes(16), secrets.token_bytes(32)))
            c.execute("INSERT INTO google_identities VALUES(?,?)", (subject, owner))
            if not authoritative and product.require_verification():
                c.execute("INSERT INTO verification_required VALUES(?)", (owner,))
                verification_token = issue_verification_code(c, owner)
        account = c.execute("SELECT email FROM accounts WHERE owner=?", (owner,)).fetchone()
        if authoritative and account and account["email"] == email:
            c.execute("INSERT INTO verified_emails VALUES(?,?) ON CONFLICT DO NOTHING", (owner, time()))
            c.execute("DELETE FROM verification_required WHERE owner=?", (owner,))
            c.execute("DELETE FROM account_tokens WHERE owner=? AND purpose='verify'", (owner,))
            c.execute("DELETE FROM email_verification_codes WHERE owner=?", (owner,))
        c.execute("DELETE FROM logins WHERE digest=?", (accounts.digest(request.cookies.get(accounts.COOKIE, "")),))
        c.execute("INSERT INTO logins VALUES(?,?,?)", (accounts.digest(token), owner, time()+accounts.TTL))
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(accounts.COOKIE, token, httponly=True, secure=product.origin().startswith("https:"), samesite="lax", max_age=accounts.TTL)
    response.delete_cookie(GOOGLE_COOKIE)
    if verification_token:
        deliver_token(email, "verify", verification_token, background)
    return response
