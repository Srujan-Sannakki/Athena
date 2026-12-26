"""Workspace memory: durable notes and finished-run knowledge, plus notes shared inside a run.

Embeddings are always computed by a local Ollama model, so remembered text never
leaves this machine for indexing. Search falls back to keywords without that model.
"""
from hashlib import sha256
import json
import math
import os
import re
from threading import Lock, BoundedSemaphore
from time import time
from uuid import uuid4

from core.research import passages
from . import engine as e, guard, models, storage, tools, limits

DAY = 86400
MAX_ITEMS = 5000
MAX_NOTES = 500
NOTE_LIMIT = 2000
CHUNK = 1200
PER_RUN = 24
RECALL = 6
# Deliverables worth keeping. Raw web excerpts and generated code are left out.
KEEP = ("draft.md", "analysis.md", "summary.md", "actions.md", "repository.md")
STOP = set("the and for how this that with what about need from into are was were you your our has have will "
           "can not all any but his her its who why when where which their them then than write make create "
           "give please using use explain describe summarize summarise again tell show".split())
_indexing = Lock()
_embedding_slots = BoundedSemaphore(2)
_retry_at = 0.0


def words(text):
    found = re.findall(r"[^\W_]{3,}", text.lower())
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in found} - STOP


def days():
    value = int(os.getenv("ATHENA_MEMORY_DAYS", "180"))
    if not 1 <= value <= 3650:
        raise ValueError("ATHENA_MEMORY_DAYS must be between 1 and 3650.")
    return value


# Long-term memory -----------------------------------------------------------

def _insert(c, owner, kind, title, text, private, *, job=None, confidence="", expires=None):
    # Keep run provenance independent, even when two runs produce identical text.
    digest = sha256(f"{kind}\n{job or chr(0)}\n{title}\n{text}".encode()).hexdigest()
    c.execute("""INSERT INTO memories(id,owner,kind,title,body,private,job,confidence,digest,created,expires)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,digest) DO UPDATE SET
                 job=excluded.job,confidence=excluded.confidence,expires=excluded.expires,rating=NULL,
                 private=CASE WHEN memories.private=1 THEN 1 ELSE excluded.private END""",
              (uuid4().hex, owner, kind, title, text, int(private), job, confidence, digest, time(), expires))
    return c.execute("SELECT id FROM memories WHERE owner=? AND digest=?", (owner, digest)).fetchone()["id"]


def save(c, owner, data):
    title, text = data.get("title"), data.get("text")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120 or "\x00" in title:
        raise ValueError("Give the memory a title up to 120 characters.")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= NOTE_LIMIT or "\x00" in text:
        raise ValueError(f"Write a memory up to {NOTE_LIMIT} characters.")
    if data.get("id"):
        if not isinstance(data["id"], str) or not c.execute(
                "DELETE FROM memories WHERE owner=? AND id=? AND kind='note'", (owner, data["id"])).rowcount:
            raise ValueError("Choose an existing workspace note to edit.")
    if c.execute("SELECT count(*) AS n FROM memories WHERE owner=? AND kind='note'", (owner,)).fetchone()["n"] >= MAX_NOTES:
        raise ValueError(f"The workspace holds up to {MAX_NOTES} notes. Forget some first.")
    return {"id": _insert(c, owner, "note", title.strip(), text.strip(), data.get("private") is True,
                          confidence="Written by the workspace")}


def forget(c, owner, data):
    if data.get("all") is True:
        return {"forgotten": c.execute("DELETE FROM memories WHERE owner=?", (owner,)).rowcount}
    column = "id" if isinstance(data.get("id"), str) else "job"
    if not isinstance(data.get(column), str):
        raise ValueError("Choose a memory to forget.")
    return {"forgotten": c.execute(f"DELETE FROM memories WHERE owner=? AND {column}=?",
                                   (owner, data[column])).rowcount}


def chunks(text):
    """Split a deliverable at paragraph boundaries."""
    out, current = [], ""
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        while len(block) > CHUNK:
            cut = block.rfind(" ", CHUNK // 2, CHUNK)
            cut = CHUNK if cut < 0 else cut
            out.extend(x for x in (current, block[:cut]) if x)
            current, block = "", block[cut:].strip()
        if len(current) + len(block) + 2 > CHUNK:
            out.append(current)
            current = block
        else:
            current = (current + "\n\n" + block).strip()
    if current:
        out.append(current)
    return [x for x in out if len(x) >= 20]


def distil(result):
    """The reusable text of one finished task, without passage numbering."""
    files = result.get("files", {})
    text = next((files[name] for name in KEEP if name in files), "")
    if not text:
        return ""
    body, _, sources = text.partition("\n\n## Sources\n")
    links = list(dict.fromkeys(re.findall(r"https://[^\s—]+", sources)))
    body = re.sub(r" ?\[\d{1,5}\]", "", body)
    return body.strip() + ("\n\nSources: " + ", ".join(links[:8]) if links else "")


def capture(c, row, cfg, plan, results):
    """Keep the final outputs of a finished run. Called inside the finishing transaction."""
    if not cfg.get("remember"):
        return 0
    private = tools.lineage(plan)
    seen_private = any(m["private"] for m in cfg.get("memories", []))
    sinks = set(range(len(plan))) - {d for node in plan for d in node["inputs"]}
    title = models.mask(" ".join(cfg["goal"].split())).replace("\x00", "")[:120]
    count = 0
    for i in sorted(sinks):
        for text in chunks(models.mask(distil(results[i])).replace("\x00", "")):
            if count == PER_RUN:
                break
            if guard.suspicion(text):
                continue  # Injected text must not persist into later runs.
            _insert(c, row["owner"], "run", title, text, private[i] or seen_private, job=row["id"],
                    confidence=results[i].get("confidence", ""), expires=time() + days() * DAY)
            count += 1
    # Notes are never evicted by run knowledge.
    c.execute("""DELETE FROM memories WHERE id IN (SELECT id FROM memories WHERE owner=? AND kind='run'
                 ORDER BY created DESC LIMIT 1000000 OFFSET ?)""", (row["owner"], MAX_ITEMS - MAX_NOTES))
    return count


def bounded_embed(texts, purpose):
    # Indexing and search share a bounded compute allowance. Keyword search is
    # still usable when semantic retrieval has reached the installation quota.
    if not limits.production():
        return models.embed(texts, purpose)
    if not _embedding_slots.acquire(blocking=False):
        return None
    try:
        with e.db() as c:
            if not limits.reserve_embeddings(c,len(texts)):
                return None
        return models.embed(texts,purpose)
    finally:
        _embedding_slots.release()


def index_pending(batch=16):
    """Embed memories that have no vector from the current model. Returns how many were indexed."""
    global _retry_at
    if time() < _retry_at or not _indexing.acquire(blocking=False):
        return 0
    try:
        model = models.embedder()
        with e.db(read=True) as c:
            rows = [dict(r) for r in c.execute("""SELECT id,title,body FROM memories
                    WHERE (embedder IS NULL OR embedder<>?) AND (expires IS NULL OR expires>?)
                    ORDER BY created DESC LIMIT ?""", (model, time(), batch))]
        if not rows:
            return 0
        vectors = bounded_embed([r["title"] + "\n" + r["body"] for r in rows], "document")
        if vectors is None:
            _retry_at = time() + 60
            return 0
        with e.db() as c:
            for row, vector in zip(rows, vectors):
                c.execute("UPDATE memories SET embedding=?,embedder=?,dims=? WHERE id=?",
                          (json.dumps(vector), model, len(vector), row["id"]))
        return len(rows)
    finally:
        _indexing.release()


# Retrieval ------------------------------------------------------------------

FIELDS = "id,kind,title,body,private,job,confidence,rating,created,expires,embedder"


def _public(row):
    return {"id": row["id"], "kind": row["kind"], "title": row["title"], "text": row["body"],
            "private": bool(row["private"]), "job": row["job"], "confidence": row["confidence"],
            "created": row["created"], "expires": row["expires"], "rating": row["rating"]}


def _semantic(c, owner, vector, model, floor, include_private=True):
    """Return [(id, similarity)] by exact cosine search, best first."""
    where = "owner=? AND embedder=? AND dims=? AND (rating IS NULL OR rating>2) AND (expires IS NULL OR expires>?)"
    if not include_private:
        where += " AND private=0"
    quoted = storage.quote_identifier(storage.vector_schema(c))
    # Exact cosine search in PostgreSQL, scoped to the workspace.
    distance = f"vec OPERATOR({quoted}.<=>) ?::{quoted}.vector"
    rows = c.execute(f"SELECT id,1-({distance}) AS similarity FROM memories WHERE {where} AND vec IS NOT NULL "
                     f"ORDER BY {distance} LIMIT 40",
                     (json.dumps(vector), owner, model, len(vector), time(), json.dumps(vector))).fetchall()
    found = [(r["id"], float(r["similarity"])) for r in rows]
    return [x for x in found[:40] if x[1] >= floor]


def _keywords(rows, query):
    """Return [(id, score)] weighted towards rare words, best first."""
    wanted = words(query)
    if not wanted:
        return []
    documents = [(r["id"], words(r["title"] + " " + r["body"]) & wanted) for r in rows]
    weight = {w: math.log(1 + len(rows) / (sum(w in d for _, d in documents) or 0.5)) for w in wanted}
    total = sum(weight.values())
    scored = [(i, sum(weight[w] for w in d) / total) for i, d in documents if len(d) >= min(2, len(wanted))]
    return sorted((x for x in scored if x[1] >= 0.15), key=lambda x: -x[1])[:40]


def search(owner, query, limit=RECALL, *, include_private=True):
    if not isinstance(query, str) or not query.strip() or len(query) > 4000:
        raise ValueError("Enter a search up to 4,000 characters.")
    floor = float(os.getenv("ATHENA_MEMORY_SIMILARITY", "0.6"))
    if not math.isfinite(floor) or not 0 <= floor <= 1:
        raise ValueError("ATHENA_MEMORY_SIMILARITY must be between 0 and 1.")
    eligible = "owner=? AND (rating IS NULL OR rating>2) AND (expires IS NULL OR expires>?)"
    if not include_private:
        eligible += " AND private=0"
    with e.db(read=True) as c:
        if not c.execute(f"SELECT 1 FROM memories WHERE {eligible} LIMIT 1", (owner, time())).fetchone():
            return {"mode": "empty", "results": []}
    # The model call happens outside any transaction.
    vectors = bounded_embed([query], "query")
    with e.db(read=True) as c:
        rows = {r["id"]: dict(r) for r in c.execute(
            f"SELECT {FIELDS} FROM memories WHERE {eligible}", (owner, time()))}
        meaning = _semantic(c, owner, vectors[0], models.embedder(), floor, include_private) if vectors else []
    scores, similarity = {}, dict(meaning)
    for ranking in (meaning, _keywords(list(rows.values()), query)):
        for rank, (ident, _) in enumerate(ranking):
            scores[ident] = scores.get(ident, 0) + 1 / (60 + rank)
    results, per_run = [], {}
    for ident in sorted(scores, key=lambda i: -scores[i]):
        row = rows.get(ident)
        if not row:
            continue
        # One long run should not crowd out everything else.
        if row["job"] and per_run.get(row["job"], 0) == 3:
            continue
        per_run[row["job"]] = per_run.get(row["job"], 0) + 1
        results.append({**_public(row), "similarity": round(similarity[ident], 3) if ident in similarity else None})
        if len(results) == limit:
            break
    return {"mode": "semantic and keyword" if vectors else "keyword only", "results": results}


def listing(c, owner):
    rows = c.execute(f"SELECT {FIELDS} FROM memories WHERE owner=? AND (expires IS NULL OR expires>?) ORDER BY kind,created DESC LIMIT 200", (owner, time())).fetchall()
    count = c.execute("""SELECT count(*) AS total,count(CASE WHEN embedder=? THEN 1 END) AS indexed
                         FROM memories WHERE owner=? AND (expires IS NULL OR expires>?)""", (models.embedder(), owner, time())).fetchone()
    return {"items": [_public(r) for r in rows], "total": count["total"], "indexed": count["indexed"],
            "model": models.embedder(), "days": days(),
            "engine": "pgvector"}


def attach(owner, data):
    """Resolve a request's memory choice on the server. Client-supplied memory text is ignored."""
    choice = data.pop("memory", None)
    data.pop("memories", None)
    if choice == "auto" and isinstance(data.get("goal"), str) and data["goal"].strip():
        provider = data.get("provider", "Local" if os.getenv("ATHENA_OFFLINE")=="1" else "Gemini")
        allowed = data.get("modelProviders", [provider])
        local_only = provider == "Local" and isinstance(allowed, list) and all(p == "Local" for p in allowed)
        data["memories"] = [snapshot(x) for x in search(owner, data["goal"][:4000], include_private=local_only)["results"]]
    elif isinstance(choice, list):
        with e.db(read=True) as c:
            found = [c.execute(f"SELECT {FIELDS} FROM memories WHERE id=? AND owner=? AND (rating IS NULL OR rating>2) AND (expires IS NULL OR expires>?)", (str(i), owner, time())).fetchone()
                     for i in list(dict.fromkeys(str(ident) for ident in choice[:RECALL]))]
        data["memories"] = [snapshot(_public(r)) for r in found if r]


def snapshot(item):
    return {"id": item["id"], "title": item["title"], "text": item["text"][:NOTE_LIMIT], "private": item["private"],
            "origin": "workspace note" if item["kind"] == "note" else
                      f"earlier run ({(item['confidence'] or 'unverified').lower()})"}


def check(items, providers):
    """Validate snapshots and drop file-derived ones unless every allowed model is local."""
    if not isinstance(items, list) or len(items) > RECALL:
        raise ValueError(f"Use up to {RECALL} memories per run.")
    for m in items:
        if (not isinstance(m, dict) or set(m) != {"id", "title", "text", "private", "origin"}
                or type(m["private"]) != bool
                or any(not isinstance(m[k], str) or "\x00" in m[k] or len(m[k]) > limit
                       for k, limit in (("id", 64), ("title", 120), ("text", NOTE_LIMIT), ("origin", 200)))):
            raise ValueError("Invalid workspace memory.")
    return [m for m in items if not m["private"] or set(providers) == {"Local"}]


# Short-term memory, shared by the agents of one run --------------------------

def ancestors(plan, index):
    """Transitive ancestors not already supplied as direct inputs."""
    upstream, queue = set(), list(plan[index]["inputs"])
    while queue:
        for d in plan[queue.pop()]["inputs"]:
            if d not in upstream:
                upstream.add(d)
                queue.append(d)
    return sorted(upstream - set(plan[index]["inputs"]), reverse=True)


def notes(plan, index, results, goal, limit=6):
    """Relevant findings from upstream agents that are not already direct inputs.

    Only ancestors count: their results are final, and file-derived ones already
    force this task onto a local model.
    """
    wanted = words(goal + " " + plan[index]["instruction"])
    found = []
    for i in ancestors(plan, index):
        result = results[i]
        text = result.get("content") or "\n\n".join(x["quote"] for x in result.get("evidence", []))
        spans = [s for _, s in passages(re.sub(r" ?\[\d{1,5}\]", "", text[:16000])).values()]
        best = sorted(range(len(spans)), key=lambda k: (-len(words(spans[k]) & wanted), k))[:3]
        if best:
            found.append({"from": f"{plan[i]['role']} (task {i + 1})", "note": "\n".join(spans[k] for k in sorted(best))[:800]})
        if len(found) == limit:
            break
    return found
