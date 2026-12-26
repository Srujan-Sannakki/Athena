"""Multi-query web research for Studio tasks. All requests use the pinned public reader."""
from collections import Counter
from urllib.parse import urlsplit

import httpx

from core import web_sources
from core.research import passages, terms
from . import documents

MAX_QUERIES = 4
MAX_PAGES = 10
MAX_URLS = 8
PER_SITE = 2
PASSAGES = 60
PDF = "application/pdf"


def lines(value, limit, label):
    found = list(dict.fromkeys(x.strip() for x in value.splitlines() if x.strip()))
    if not found or len(found) > limit:
        raise ValueError(f"Give one to {limit} {label}, one per line.")
    return found


def urls(value):
    found = lines(value, MAX_URLS, "public HTTPS URLs")
    for url in found:
        web_sources.public_url(url)
    return found


def document(url, permit=None):
    rules = {"allow": permit} if permit else {}
    final, body, mime = web_sources.read(url, extra=(PDF,), limit=documents.MAX_FILE + 1, **rules)
    if mime == PDF:
        body = documents.extract("page.pdf", body)["text"]
    elif mime == "text/html":
        page = web_sources.Page()
        page.feed(body)
        body = "\n".join(page.lines)
    return {"url": final, "text": body[:80000]}


def candidates(queries):
    """Interleave results so every query contributes, with limited repetition per site."""
    results, failures = [], []
    for query in queries:
        try:
            results.append(web_sources.search_links(query))
        except ValueError as exc:
            failures.append(str(exc))
    if not results:
        raise ValueError(failures[0])
    seen, sites, ordered = set(), Counter(), []
    for rank in range(max(map(len, results))):
        for links in results:
            if rank >= len(links):
                continue
            url = links[rank].split("#")[0]
            site = (urlsplit(url).hostname or "").removeprefix("www.")
            if url not in seen and sites[site] < PER_SITE:
                seen.add(url)
                sites[site] += 1
                ordered.append(url)
    return ordered, len(failures)


def select(pages, question, limit=PASSAGES):
    """Pick the passages that best match the question, a fair share from every page."""
    wanted = terms(question)
    share = max(1, limit // len(pages))
    evidence = []
    for page in pages:
        spans = [text for _, text in passages(page["text"]).values()]
        frequency = Counter(word for text in spans for word in terms(text) & wanted)
        best = sorted(range(len(spans)),
                      key=lambda i: -sum(1 / frequency[w] for w in terms(spans[i]) & wanted))[:share]
        evidence.extend({"quote": spans[i], "link": page["url"]} for i in sorted(best))
    return evidence


def gather(links, question, limit, warnings=(), permit=None):
    pages, failed = [], 0
    for link in links:
        if len(pages) == limit:
            break
        try:
            page = document(link, permit)
        except (httpx.HTTPError, OSError, ValueError, KeyError):
            failed += 1
            continue
        if len(page["text"].strip()) >= 10 and page["url"] not in {p["url"] for p in pages}:
            pages.append(page)
    if not pages:
        raise ValueError("No readable public pages found. Try other queries or a direct HTTPS link.")
    evidence = select(pages, question)
    if not evidence:
        raise ValueError("No readable passages found.")
    notes = list(warnings)
    if failed:
        notes.append(f"{failed} page(s) could not be read")
    return {"evidence": evidence, "sources": [p["url"] for p in pages], "warnings": notes}


def search(instruction, goal, permit=None):
    queries = lines(instruction, MAX_QUERIES, "search queries")
    links, failed = candidates(queries)
    if permit:
        links = [url for url in links if permit(url)]
        if not links:
            raise ValueError("No search results from allowed websites.")
    # Enough pages to compare sources, without an unbounded crawl.
    limit = min(MAX_PAGES, 4 + 2 * (len(queries) - 1))
    return gather(links[:limit * 3], goal + " " + instruction, limit,
                  [f"{failed} query search(es) failed"] if failed else [], permit)


def read_pages(instruction, goal, permit=None):
    found = urls(instruction)
    return gather(found, goal, len(found), permit=permit)
