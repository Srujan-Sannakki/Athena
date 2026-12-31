"""Local accounts. An email is a login identifier, never proof of mailbox ownership."""
import hashlib
import os
import re
import secrets
from threading import BoundedSemaphore
from time import sleep, time

from fastapi import HTTPException
from . import engine as e

COOKIE = "athena_login"
TTL = 86400
MIN_PASSWORD_LENGTH = 6
PRODUCTION_PASSWORD_LENGTH = 15
LOGIN_PAIR_LIMIT = 8
LOGIN_ADDRESS_LIMIT = 40
LOGIN_EMAIL_SOFT_LIMIT = 100
LOGIN_WINDOW = 300
# Small offline blocklist of predictable values, in addition to the length limit.
COMMON_PASSWORDS = frozenset({
    "password", "password123", "passwordpassword", "password12345678",
    "password123456789", "password1234567890", "123456789012345",
    "1234567890123456", "12345678901234567890", "qwertyuiopasdfgh",
    "qwertyuiopasdfghjkl", "qwerty1234567890", "iloveyouiloveyou",
    "letmeinletmeinletmein", "adminadminadmin", "welcome123456789",
    "correcthorsebatterystaple", "1q2w3e4r5t6y7u8i9o0p",
})
slots = BoundedSemaphore(2)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt):
    with slots:
        return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3,
                              maxmem=64*1024*1024, dklen=32)


def validate(email, password, *, existing=False):
    if not isinstance(email, str) or len(email)>254:
        raise HTTPException(422, "Enter a valid email address.")
    email = email.strip().lower()
    if not re.fullmatch(r"[a-z0-9_+.%'-]{1,64}@[a-z0-9-]+(?:[.][a-z0-9-]+)+", email):
        raise HTTPException(422, "Enter a valid email address.")
    minimum = 1 if existing else MIN_PASSWORD_LENGTH
    if not isinstance(password, str) or not minimum<=len(password)<=256 or not password.strip():
        raise HTTPException(422, f"Use a password of {minimum} to 256 characters.")
    return email


def new_password_minimum():
    return PRODUCTION_PASSWORD_LENGTH if os.getenv("ATHENA_PRODUCTION") == "1" else MIN_PASSWORD_LENGTH


def validate_new_password(email, password):
    """Production policy applies only when creating a password, not verifying one."""
    if os.getenv("ATHENA_PRODUCTION") != "1":
        return
    if len(password) < PRODUCTION_PASSWORD_LENGTH:
        raise HTTPException(422, f"Use at least {PRODUCTION_PASSWORD_LENGTH} characters for a production account.")
    folded = password.strip().casefold()
    if folded in COMMON_PASSWORDS or folded == email.casefold() or re.fullmatch(r"(.{1,4})\1+", folded, re.S):
        raise HTTPException(422, "Choose a less common, less predictable password.")


def current(request):
    token = request.cookies.get(COOKIE,"")
    if not re.fullmatch("[a-f0-9]{64}",token):
        return None
    with e.db(read=True) as c:
        row = c.execute("""SELECT a.owner,a.email FROM logins l JOIN accounts a ON a.owner=l.owner
                            WHERE l.digest=? AND l.expires>?""",(digest(token),time())).fetchone()
        return (row["owner"],row["email"]) if row else None


def previous(request):
    token = request.cookies.get("athena_session","")
    if re.fullmatch("[a-f0-9]{64}",token):
        return digest(token)


def has_previous(request):
    key = previous(request)
    if not key:
        return False
    with e.db() as c:
        return any(c.execute(f"SELECT 1 FROM {table} WHERE owner=? LIMIT 1",(key,)).fetchone()
                   for table in ("jobs","library","schedules"))


def throttle(request,email):
    now = time()
    client = request.client.host if request.client else "local"
    with e.db() as c:
        c.execute("DELETE FROM attempts WHERE at<?",(now-300,))
        c.execute("DELETE FROM logins WHERE expires<=?",(now,))
        for key,limit in ((digest(email),8),(digest(client),40)):
            if c.execute("SELECT count(*) AS total FROM attempts WHERE key=?",(key,)).fetchone()["total"]>=limit:
                raise HTTPException(429,"Too many attempts. Try again in five minutes.")
            c.execute("INSERT INTO attempts VALUES(?,?)",(key,now))


def login_keys(request, email):
    client = request.client.host if request.client else "local"
    address = digest(client)
    email_hash = digest(email)
    return f"login:pair:{email_hash}:{address}", address, f"login:email:{email_hash}"


def login_throttle(request, email):
    """Reserve a pair/address attempt atomically; only global failures incur a delay.

    The original email bucket belongs to other authentication actions. Do not
    consume or clear it during password sign-in.
    """
    pair, address, global_email = login_keys(request, email)
    with e.db() as c:
        now = time()
        c.execute("DELETE FROM attempts WHERE at<?", (now-LOGIN_WINDOW,))
        c.execute("DELETE FROM logins WHERE expires<=?", (now,))
        for key, limit in ((pair, LOGIN_PAIR_LIMIT), (address, LOGIN_ADDRESS_LIMIT)):
            total = c.execute("SELECT count(*) AS total FROM attempts WHERE key=?", (key,)).fetchone()["total"]
            if total >= limit:
                raise HTTPException(429, "Too many attempts. Try again in five minutes.")
        # Reserve before scrypt so parallel guesses cannot bypass the limits.
        for key in (pair, address):
            c.execute("INSERT INTO attempts VALUES(?,?)", (key, now))
        failed = c.execute("SELECT count(*) AS total FROM attempts WHERE key=?", (global_email,)).fetchone()["total"]
    # Sleep outside the transaction and password hashing semaphore. Global
    # email pressure can slow verification but cannot prevent a correct login.
    if failed >= LOGIN_EMAIL_SOFT_LIMIT:
        sleep(min(2, 1 + (failed-LOGIN_EMAIL_SOFT_LIMIT)//LOGIN_EMAIL_SOFT_LIMIT))
    return pair, global_email


def record_login_failure(global_email):
    with e.db() as c:
        c.execute("INSERT INTO attempts VALUES(?,?)", (global_email, time()))


def logout(request,response):
    with e.db() as c:
        c.execute("DELETE FROM logins WHERE digest=?",(digest(request.cookies.get(COOKIE,"")),))
    clear_cookies(response)


def clear_cookies(response):
    response.delete_cookie(COOKIE,httponly=True,samesite="strict")
    response.delete_cookie("athena_session",httponly=True,samesite="strict")
    response.delete_cookie("athena_google",httponly=True,samesite="lax")


def require_confirmation(data):
    if data.get("confirmation") != "DELETE":
        raise HTTPException(422, "Type DELETE to confirm permanent account deletion.")


def require_delete_session(c, owner, session_digest):
    if not c.execute("SELECT 1 FROM logins WHERE owner=? AND digest=? AND expires>?",
                     (owner, session_digest, time())).fetchone():
        raise HTTPException(401, "Sign in again before confirming this account action.")


def purge(c, owner):
    """Delete exactly one authenticated personal account; caller proves identity."""
    account = c.execute("SELECT email FROM accounts WHERE owner=?", (owner,)).fetchone()
    if not account:
        raise HTTPException(404, "Account unavailable.")
    # Receipt rows are not foreign-keyed because they can outlive a job.
    c.execute("""DELETE FROM hook_receipts WHERE owner=? OR hook IN
                 (SELECT digest FROM hooks WHERE owner=?) OR job IN (SELECT id FROM jobs WHERE owner=?)""",
              (owner, owner, owner))
    c.execute("DELETE FROM connected_runs WHERE connection IN (SELECT id FROM connections WHERE owner=?)", (owner,))
    # Tasks, events, corrections and comments cascade from jobs. Authentication,
    # OAuth, notifications and verification records cascade from accounts.
    for table in ("usage_pending", "usage_log", "evaluations", "memories", "planning",
                  "orchestration_sessions", "schedules", "hooks", "library", "policies",
                  "switches", "connections", "jobs"):
        c.execute(f"DELETE FROM {table} WHERE owner=?", (owner,))
    email_hash = digest(account["email"])
    c.execute("DELETE FROM attempts WHERE key=? OR key=? OR key LIKE ?",
              (email_hash, f"login:email:{email_hash}", f"login:pair:{email_hash}:%"))
    c.execute("DELETE FROM accounts WHERE owner=?", (owner,))


def delete_account(request, response, data):
    require_confirmation(data)
    current_account = current(request)
    if not current_account:
        raise HTTPException(401, "Sign in before deleting your account.")
    owner, email = current_account
    password = data.get("password")
    validate(email, password, existing=True)
    throttle(request, email)
    with e.db() as c:
        require_delete_session(c, owner, digest(request.cookies.get(COOKIE, "")))
        row = c.execute("SELECT salt,verifier FROM accounts WHERE owner=?", (owner,)).fetchone()
        if not row or not secrets.compare_digest(password_hash(password, row["salt"]), row["verifier"]):
            raise HTTPException(422, "Incorrect password. If you use Google sign-in, confirm with Google instead.")
        purge(c, owner)
    clear_cookies(response)
    return {"ok": True}


def authenticate(request,response,action,data,background=None):
    from . import product, identity, limits
    register = action=="register"
    email = validate(data.get("email"),data.get("password"),existing=not register)
    required = register and product.require_verification()
    if required and not product.mail_enabled():
        raise HTTPException(503,"Email registration is unavailable until verification email is configured. Use Google sign-in if available.")
    if register:
        validate_new_password(email, data["password"])
        throttle(request,email)
    else:
        pair, global_email = login_throttle(request, email)
    with e.db() as c:
        account = c.execute("SELECT * FROM accounts WHERE email=?",(email,)).fetchone()
    salt = account["salt"] if account else secrets.token_bytes(16)
    result = password_hash(data["password"],salt)
    if register and account:
        raise HTTPException(409,"Account unavailable. Try signing in.")
    if not register and (not account or not secrets.compare_digest(result,account["verifier"])):
        record_login_failure(global_email)
        raise HTTPException(401,"Incorrect email or password.")
    owner = "user-"+secrets.token_hex(24) if register else account["owner"]
    token = secrets.token_hex(32)
    verification_token = None
    with e.db() as c:
        if register:
            if not limits.registration_available(c):
                raise HTTPException(503,"Registration capacity reached. Try again later.")
            if not c.execute("INSERT INTO accounts VALUES(?,?,?,?) ON CONFLICT(email) DO NOTHING",
                             (email,owner,salt,result)).rowcount:
                raise HTTPException(409,"Account unavailable. Try signing in.")
            if required:
                c.execute("INSERT INTO verification_required VALUES(?)", (owner,))
                verification_token = identity.issue_verification_code(c, owner)
        elif not c.execute("SELECT 1 FROM accounts WHERE owner=? AND verifier=?",(owner,result)).fetchone():
            raise HTTPException(401,"Sign in again.")
        old = previous(request)
        if register and old and data.get("importPrevious") is True:
            for table in ("jobs","library","memories","evaluations","policies","usage_log","schedules","planning","orchestration_sessions","hooks","switches"):
                c.execute(f"UPDATE {table} SET owner=? WHERE owner=?",(owner,old))
        c.execute("DELETE FROM logins WHERE digest=?",(digest(request.cookies.get(COOKIE,"")),))
        c.execute("INSERT INTO logins VALUES(?,?,?)",(digest(token),owner,time()+TTL))
        c.execute("DELETE FROM attempts WHERE key=?",(digest(email) if register else pair,))
    response.set_cookie(COOKIE,token,httponly=True,secure=request.url.scheme=="https" or os.getenv("ATHENA_PRODUCTION")=="1",
                        samesite="strict",max_age=TTL)
    if register:
        response.delete_cookie("athena_session",httponly=True,samesite="strict")
    if verification_token:
        identity.deliver_token(email, "verify", verification_token, background)
    return {"email":email}


def reset(email,password):
    """Local operator recovery. Requires direct access to the Studio database."""
    email = validate(email,password)
    validate_new_password(email,password)
    salt = secrets.token_bytes(16)
    verifier = password_hash(password,salt)
    with e.db() as c:
        if not c.execute("UPDATE accounts SET salt=?,verifier=? WHERE email=?",
                         (salt,verifier,email)).rowcount:
            raise ValueError("Unknown account.")
        c.execute("DELETE FROM logins WHERE owner=(SELECT owner FROM accounts WHERE email=?)",(email,))
        c.execute("DELETE FROM attempts WHERE key=?",(digest(email),))
        c.execute("DELETE FROM account_tokens WHERE owner=(SELECT owner FROM accounts WHERE email=?)",(email,))
        c.execute("DELETE FROM email_verification_codes WHERE owner=(SELECT owner FROM accounts WHERE email=?)",(email,))
        c.execute("DELETE FROM oauth_attempts WHERE link_owner=(SELECT owner FROM accounts WHERE email=?)",(email,))


if __name__=="__main__":
    from getpass import getpass
    email = input("Local Studio email: ")
    password = getpass("New password: ")
    if password!=getpass("Confirm password: "):
        raise SystemExit("Passwords differ.")
    try:
        reset(email,password)
    except (ValueError,HTTPException) as exc:
        raise SystemExit(str(exc))
    print("Password changed. All sessions for this account have ended.")
