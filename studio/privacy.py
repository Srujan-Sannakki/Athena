"""Detect and mask sensitive values. Patterns reduce exposure; they cannot find everything."""
from collections import Counter
from datetime import date
import re

KEYS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bAIza[\w-]{30,}|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}"
    r"|\bxox[abprs]-[\w-]{10,}|\b[srp]k_(?:live|test)_\w{10,}|\bsk-[\w-]{16,}"
    r"|\bathk_[a-fA-F0-9]{64}\b"
    r"|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}", re.S)
LOGIN = re.compile(r"(?<=://)[^\s/:@]+:[^\s/@]+(?=@)")
NAMED = re.compile(r"(?i)\b(password|passwd|api[_ -]?key|secret|token|authorization)\s*[:=]\s*[^\n,;]+")
SHORT = re.compile(r"(?i)\b(?:sk-|AIza|ghp_|github_pat_|Bearer +)[\w.-]{8,}")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")
UPI = re.compile(r"(?i)\b[\w.-]{2,}@(?:ok(?:axis|sbi|icici|hdfcbank)|ybl|ibl|axl|apl|upi|paytm)\b(?!\.)")
GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PAN = re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b")
SSN = re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")
NUMBERS = re.compile(r"(?<!\w)\+?\d(?:[ -]?\d){9,15}(?!\w)")

D = ((0,1,2,3,4,5,6,7,8,9),(1,2,3,4,0,6,7,8,9,5),(2,3,4,0,1,7,8,9,5,6),(3,4,0,1,2,8,9,5,6,7),(4,0,1,2,3,9,5,6,7,8),
     (5,9,8,7,6,0,4,3,2,1),(6,5,9,8,7,1,0,4,3,2),(7,6,5,9,8,2,1,0,4,3),(8,7,6,5,9,3,2,1,0,4),(9,8,7,6,5,4,3,2,1,0))
P = ((0,1,2,3,4,5,6,7,8,9),(1,5,7,6,2,8,3,0,9,4),(5,8,0,3,7,9,6,1,4,2),(8,9,1,6,0,4,3,5,2,7),
     (9,4,5,3,1,2,6,8,7,0),(4,2,8,6,5,7,3,9,0,1),(2,7,9,3,8,0,6,4,1,5),(7,0,4,6,9,1,3,2,5,8))


def luhn(digits):
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def verhoeff(digits):
    check = 0
    for i, d in enumerate(reversed(digits)):
        check = D[check][P[i % 8][int(d)]]
    return check == 0


def _number(value):
    digits = re.sub(r"\D", "", value)
    if 13 <= len(digits) <= 16 and luhn(digits):
        return "payment card"
    if len(digits) == 12 and digits[0] not in "01" and not value.startswith("+") and verhoeff(digits):
        return "Aadhaar number"
    return "phone or long number"


def _numbers(text, replace):
    """Apply replace to digit groups, leaving valid standalone ISO dates alone.

    Without the split, a range of two dates looks exactly like a spaced card number.
    """
    parts, start = [], 0
    for match in re.finditer(r"(?<![\w-])\d{4}-\d{2}-\d{2}(?![\w-])", text):
        try:
            date.fromisoformat(match[0])
        except ValueError:
            continue
        parts.extend((NUMBERS.sub(replace, text[start:match.start()]), match[0]))
        start = match.end()
    parts.append(NUMBERS.sub(replace, text[start:]))
    return "".join(parts)


def redact(text):
    """Return (masked text, counts by kind)."""
    found = Counter()

    def swap(kind, label):
        def replace(match):
            found[kind] += 1
            return label
        return replace

    def named(match):
        found["credential"] += 1
        return match[1] + "=[masked]"

    def number(match):
        found[_number(match[0])] += 1
        return "[number]"

    text = KEYS.sub(swap("credential", "[masked]"), text)
    text = LOGIN.sub(swap("credential", "[masked]"), text)
    text = NAMED.sub(named, text)
    text = SHORT.sub(swap("credential", "[masked]"), text)
    for pattern, kind in ((GSTIN, "GSTIN"), (PAN, "PAN"), (SSN, "US social security number"), (UPI, "UPI ID")):
        text = pattern.sub(swap(kind, "[id]"), text)
    text = EMAIL.sub(swap("email address", "[email]"), text)
    return _numbers(text, number), dict(found)


def blocked(text):
    """Name the first value that must never be sent to an outside service, or None.

    Only high-confidence formats count, so ordinary searches are not refused.
    """
    if KEYS.search(text) or LOGIN.search(text):
        return "credential"
    if re.search(r"(?i)[?&](?:api[_-]?key|access[_-]?token|token|secret|password|signature|sig)=[^&\s]{6,}", text):
        return "credential in a link"
    for pattern, kind in ((GSTIN, "GSTIN"), (PAN, "PAN"), (SSN, "US social security number")):
        if pattern.search(text):
            return kind
    kinds = []
    _numbers(text, lambda m: kinds.append(_number(m[0])) or m[0])
    return next((k for k in kinds if k != "phone or long number"), None)
