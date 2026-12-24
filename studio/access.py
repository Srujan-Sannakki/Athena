"""Optional workspace membership configured by the installation owner."""
import hashlib
import json
import os
import secrets
from fastapi import HTTPException

ROLES = {"viewer":{"comment"},"operator":{"comment","create","preview","plan","pause","resume","cancel","revise","branch","rate","save","assign"},
         "approver":{"approve","comment","pause","cancel","resume","assign"},"admin":set()}


def members():
    return json.loads(os.getenv("ATHENA_MEMBERS","{}"))


def identify(request):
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
    if members():
        raise HTTPException(401,"Join with a workspace access token.")
    return key,"admin","Owner"


def join(response,token):
    if not isinstance(token,str) or len(token)!=64 or hashlib.sha256(token.encode()).hexdigest() not in members():
        raise HTTPException(403,"Invalid workspace token.")
    response.set_cookie("athena_session",token,httponly=True,samesite="strict",max_age=86400)


def authorize(role,action,data):
    if role=="admin":
        return
    if action not in ROLES[role] or data.get("auto"):
        raise HTTPException(403,"Your workspace role does not allow this operation.")
