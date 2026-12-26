"""Bounded, anonymous HTTPS reads for public research."""
from html.parser import HTMLParser
from ipaddress import ip_address
import re
import socket
from time import monotonic
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx


def public_url(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443)
            or parts.username is not None or "\\" in url or len(url) > 2048
            or not re.fullmatch(r"[a-zA-Z0-9.-]+", parts.hostname)
            or "." not in parts.hostname or any(c.isspace() for c in url)):
        raise ValueError("Use a public HTTPS page without credentials or a custom port.")
    return parts


def pinned_url(url):
    parts = public_url(url)
    host = parts.hostname
    records = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
    addresses = [ip_address(row[4][0]) for row in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
        raise ValueError("Only public internet pages can be read.")
    return httpx.URL(url).copy_with(host=str(addresses[0])), host


def read(url, extra=(), limit=1500000, allow=None):
    """Return (final_url, text, mime). Types named in extra are returned as bytes.

    allow, when given, is asked about every address, including redirects, before it is contacted.
    """
    deadline = monotonic() + 25
    for _ in range(4):
        if monotonic() >= deadline:
            raise ValueError("Page download timed out.")
        if allow and not allow(url):
            raise ValueError("Workspace policy does not allow this website.")
        target, host = pinned_url(url)
        # Pin the validated address while retaining TLS hostname verification.
        with httpx.Client(trust_env=False) as client, client.stream("GET", target, headers={"Host": host, "Accept-Encoding": "identity"},
                          extensions={"sni_hostname": host},
                          follow_redirects=False, timeout=6) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            mime = response.headers.get("content-type", "").split(";")[0].lower()
            if response.status_code != 200 or mime not in ("text/html", "text/plain", "text/markdown", *extra):
                raise ValueError(f"{host} returned HTTP {response.status_code} ({mime or 'unknown content type'}).")
            body = bytearray()
            for block in response.iter_bytes(32768):
                if monotonic() >= deadline:
                    raise ValueError("Page download timed out.")
                body.extend(block)
                if mime in extra and len(body) > limit:
                    raise ValueError("Document exceeds the download limit.")
                if mime not in extra and len(body) >= 1500000:
                    del body[1500000:]
                    break
            return url, bytes(body) if mime in extra else body.decode("utf-8", "replace"), mime
    raise ValueError("Too many page redirects.")


class Page(HTMLParser):
    # Hidden text is a common carrier for instructions aimed at AI readers.
    CONTAINERS = {"div", "span", "section", "aside", "article", "table", "ul", "ol", "font", "details", "template"}

    def __init__(self):
        super().__init__()
        self.links, self.lines, self.skip = [], [], 0
        self.hidden, self.depth = None, 0

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            self.depth += tag == self.hidden
            return
        style = re.sub(r"\s", "", (dict(attrs).get("style") or "").lower())
        if tag in self.CONTAINERS and not self.skip and (tag == "template" or any(k == "hidden" for k, _ in attrs) or re.search(
                r"display:none|visibility:hidden|opacity:0(?:[;%]|$)|font-size:0(?:[a-z%;]|$)", style)):
            self.hidden, self.depth = tag, 1
            return
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        if self.skip:
            return
        attrs = dict(attrs)
        if tag == "a" and {"result__a", "result-link"}.intersection((attrs.get("class") or "").split()):
            link = urljoin("https://html.duckduckgo.com/", attrs.get("href") or "")
            parts = urlsplit(link)
            if parts.hostname in ("duckduckgo.com", "html.duckduckgo.com", "lite.duckduckgo.com"):
                link = parse_qs(parts.query).get("uddg", [""])[0]
            if link.startswith("https://") and link not in self.links:
                self.links.append(link)

    def handle_endtag(self, tag):
        if self.hidden:
            self.depth -= tag == self.hidden
            if not self.depth:
                self.hidden = None
            return
        if tag in ("script", "style", "noscript", "svg"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip and not self.hidden and data.strip():
            self.lines.append(" ".join(data.split()))


def search_links(query):
    failures = []
    for endpoint in ("https://html.duckduckgo.com/html/", "https://lite.duckduckgo.com/lite/"):
        try:
            _, html, _ = read(endpoint + "?" + urlencode({"q": query}))
            search = Page()
            search.feed(html)
            if search.links:
                return search.links
            failures.append("no result links")
        except (httpx.HTTPError, OSError, ValueError, KeyError) as exc:
            failures.append(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
    raise ValueError("DuckDuckGo search failed (" + ", ".join(failures) + "). Try a direct public URL.")


def collect(url, goal):
    links = [url] if url else search_links(goal)[:6]
    pages = []
    for link in links:
        try:
            final, text, mime = read(link)
            if mime == "text/html":
                page = Page()
                page.feed(text)
                text = "\n".join(page.lines)
            if len(text.strip()) >= 10:
                pages.append({"url": final, "excerpt": text[:80000], "truncated": len(text) > 80000})
            if len(pages) == 4:
                break
        except (httpx.HTTPError, OSError, ValueError, KeyError):
            continue
    if not pages:
        raise ValueError("No readable public pages found. Try a different question or a direct HTTPS link.")
    return pages
