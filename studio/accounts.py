"""Local accounts. An email is a login identifier, never proof of mailbox ownership."""
import hashlib
import re
import secrets
from threading import BoundedSemaphore
from time import time

from fastapi import HTTPException
from . import engine as e

COOKIE = "athena_login"
TTL = 86400
slots = BoundedSemaphore(2)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt):
    with slots:
        return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3,
                              maxmem=64*1024*1024, dklen=32)


def validate(email, password):
    if not isinstance(email, str) or len(email)>254:
        raise HTTPException(422, "Enter a valid email address.")
    email = email.strip().lower()
    if not re.fullmatch(r"[a-z0-9_+.%'-]{1,64}@[a-z0-9-]+(?:[.][a-z0-9-]+)+", email):
        raise HTTPException(422, "Enter a valid email address.")
    if not isinstance(password, str) or not 12<=len(password)<=256 or not password.strip():
        raise HTTPException(422, "Use a password of 12 to 256 characters.")
    return email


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


def logout(request,response):
    with e.db() as c:
        c.execute("DELETE FROM logins WHERE digest=?",(digest(request.cookies.get(COOKIE,"")),))
    response.delete_cookie(COOKIE,httponly=True,samesite="strict")
    response.delete_cookie("athena_session",httponly=True,samesite="strict")


def authenticate(request,response,action,data):
    email = validate(data.get("email"),data.get("password"))
    throttle(request,email)
    with e.db() as c:
        account = c.execute("SELECT * FROM accounts WHERE email=?",(email,)).fetchone()
    salt = account["salt"] if account else secrets.token_bytes(16)
    result = password_hash(data["password"],salt)
    register = action=="register"
    if register and account:
        raise HTTPException(409,"Account unavailable. Try signing in.")
    if not register and (not account or not secrets.compare_digest(result,account["verifier"])):
        raise HTTPException(401,"Incorrect email or password.")
    owner = "user-"+secrets.token_hex(24) if register else account["owner"]
    token = secrets.token_hex(32)
    with e.db() as c:
        if register:
            if not c.execute("INSERT INTO accounts VALUES(?,?,?,?) ON CONFLICT(email) DO NOTHING",
                             (email,owner,salt,result)).rowcount:
                raise HTTPException(409,"Account unavailable. Try signing in.")
        elif not c.execute("SELECT 1 FROM accounts WHERE owner=? AND verifier=?",(owner,result)).fetchone():
            raise HTTPException(401,"Sign in again.")
        old = previous(request)
        if register and old and data.get("importPrevious") is True:
            for table in ("jobs","library","schedules","planning","orchestration_sessions","hooks","switches"):
                c.execute(f"UPDATE {table} SET owner=? WHERE owner=?",(owner,old))
        c.execute("DELETE FROM logins WHERE digest=?",(digest(request.cookies.get(COOKIE,"")),))
        c.execute("INSERT INTO logins VALUES(?,?,?)",(digest(token),owner,time()+TTL))
        c.execute("DELETE FROM attempts WHERE key=?",(digest(email),))
    response.set_cookie(COOKIE,token,httponly=True,secure=request.url.scheme=="https",
                        samesite="strict",max_age=TTL)
    if register:
        response.delete_cookie("athena_session",httponly=True,samesite="strict")
    return {"email":email}


def reset(email,password):
    """Local operator recovery. Requires direct access to the Studio database."""
    email = validate(email,password)
    salt = secrets.token_bytes(16)
    verifier = password_hash(password,salt)
    with e.db() as c:
        if not c.execute("UPDATE accounts SET salt=?,verifier=? WHERE email=?",
                         (salt,verifier,email)).rowcount:
            raise ValueError("Unknown account.")
        c.execute("DELETE FROM logins WHERE owner=(SELECT owner FROM accounts WHERE email=?)",(email,))
        c.execute("DELETE FROM attempts WHERE key=?",(digest(email),))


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
