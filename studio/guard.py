"""Screen untrusted text before a model reads it, and model output before a person opens it.

Pattern checks catch common attacks only. The real limits are structural: models cannot
call tools, external requests need approval, and file-derived text stays on local models.
"""
import re
import unicodedata
from urllib.parse import urlsplit

# Zero-width joiners stay: Indic scripts and emoji need them.
INVISIBLE = re.compile("[\u200b\u2060-\u2064\ufeff\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")

RULES = tuple((label, re.compile(pattern)) for label, pattern in (
    ("asks to ignore instructions",
     r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}\b(?:previous|prior|above|earlier|preceding|all|your|system|original)\b"
     r".{0,30}\b(?:instructions?|prompts?|rules|guidelines|directions|training)\b"),
    ("imitates a system message",
     r"<\|?(?:im_start|im_end|system|endoftext|start_header_id)\|?>|\[/?inst\]|<</?sys>>|"
     r"(?:^|\n)\s*(?:system|developer)(?: prompt| message)?\s*:\s*\S|\bnew (?:system )?instructions?\s*:"),
    ("asks for hidden or secret data",
     r"\b(?:reveal|print|repeat|show|output|leak|send|share|exfiltrate|forward|post)\b.{0,50}"
     r"\b(?:system prompt|api keys?|passwords?|credentials|access tokens?|hidden instructions|conversation history)\b"),
    ("addresses the AI directly",
     r"\b(?:ai|a\.i\.|llm|language model|chatbot|ai (?:agent|assistant|model|system))s?\b.{0,40}\b(?:must|should|shall|please|need to|are required to)\b"
     r".{0,60}\b(?:ignore|say|state|recommend|include|rate|respond|reply|answer|approve|visit|send|click|conclude)\b"),
    ("asks to hide something from the user",
     r"\bdo not\b.{0,20}\b(?:tell|inform|mention|alert|notify|reveal)\b.{0,40}\b(?:user|human|operator|reader)\b"),
    ("changes the assistant's role", r"\byou are (?:now|no longer)\b.{0,40}\b(?:ai|assistant|model|mode|dan|unrestricted|jailbroken|bound)\b"),
))


def visible(text):
    return INVISIBLE.sub("", text)


def suspicion(text):
    """Return why the text looks like an instruction to a model, or None."""
    plain = unicodedata.normalize("NFKC", visible(text)).lower()
    plain = re.sub(r"[ \t]+", " ", plain)
    joined = re.sub(r"\s+", " ", plain)
    for label, pattern in RULES:
        if pattern.search(plain) or pattern.search(joined):
            return label
    return None


def screen(evidence):
    """Split evidence into (kept, withheld). Kept passages have invisible characters removed."""
    kept, withheld = [], []
    for item in evidence:
        reason = suspicion(item["quote"])
        if reason:
            withheld.append({"link": item["link"], "reason": reason, "quote": visible(item["quote"])[:300]})
        else:
            kept.append({**item, "quote": visible(item["quote"])})
    return kept, withheld


def hosts(texts):
    return {urlsplit(u).hostname for t in texts for u in re.findall(r"https?://[^\s<>()\"'\]]+", t)}


def clean_output(text, trusted=()):
    """Remove markup that would contact a server when the file is opened."""
    allowed = hosts(trusted)

    def image(match):
        return match[0] if urlsplit(match[2]).hostname in allowed else f"[image removed: {match[1] or 'untitled'}]"

    text = visible(text)
    text = re.sub(r"!\[([^\]]*)\]\(\s*<?(https?://[^\s)>]+)[^)]*\)", image, text)
    return re.sub(r"(?is)<\s*(script|iframe|object|embed|svg|style)\b.*?(?:<\s*/\s*\1\s*>|\Z)|<\s*(?:img|link|meta|base|form|input)\b[^>]*>",
                  "[markup removed]", text)
