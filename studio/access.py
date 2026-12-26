"""Optional workspace membership configured by the installation owner."""
import hashlib
import json
import os
from . import accounts, product
from fastapi import HTTPException

ROLES = {"viewer":{"comment","memory_list","memory_search"},"operator":{"comment","create","preview","plan","recover_plan","plan_answer","plan_status","plan_list","plan_abandon","plan_preview","plan_commit","pause","resume","cancel","revise","branch","rate","save","assign","extract","memory_list","memory_search","memory_save","memory_forget"},
         "approver":{"accept","memory_list","memory_search","approve","comment","pause","cancel","resume","assign"},"admin":set()}


def members():
    return json.loads(os.getenv("ATHENA_MEMBERS","{}"))


def identify(request):
    if not members():
        identity = accounts.current(request)
        if not identity:
            raise HTTPException(401,"Sign in to Athena Studio.")
        from . import engine as e
        with e.db(read=True) as c:
            if product.verification_pending(c, identity[0]):
                raise HTTPException(403,"Verify your email before opening Athena Studio.")
        return identity[0],"admin","Owner"
    key = request.cookies.get("athena_session","")
    if len(key)!=64:
        raise HTTPException(401,"Open Studio first.")
    key = hashlib.sha256(key.encode()).hexdigest()
    member = members().get(key)
    if member:
        role = member["role"]
        if role not in ROLES:
            raise HTTPException(403,"Unknown role.")
        return "team-"+member["workspace"],role,member["name"]
    raise HTTPException(401,"Join with a workspace access token.")


def join(response,token):
    if not isinstance(token,str) or len(token)!=64 or hashlib.sha256(token.encode()).hexdigest() not in members():
        raise HTTPException(403,"Invalid workspace token.")
    response.set_cookie("athena_session",token,httponly=True,samesite="strict",max_age=86400,secure=os.getenv("ATHENA_PRODUCTION")=="1")


def authorize(role,action,data):
    if role=="admin":
        return
    if action not in ROLES[role] or data.get("auto"):
        raise HTTPException(403,"Your workspace role does not allow this operation.")
