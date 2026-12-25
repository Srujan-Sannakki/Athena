"""Deeper read-only analysis of a public GitHub repository, pinned to one commit."""
from collections import Counter
import json
import os
import posixpath
import re
import tomllib
from urllib.parse import quote

import httpx

from core.research import passages, repository, terms
from .models import secret

API = "https://api.github.com/repos/"
RAW = "https://raw.githubusercontent.com/"
MAX_FILES = 16
MAX_FILE = 100_000
PASSAGES = 56

LANGUAGES = {".py": "Python", ".js": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
             ".jsx": "JavaScript", ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin",
             ".c": "C", ".h": "C/C++ header", ".cpp": "C++", ".cs": "C#", ".rb": "Ruby", ".php": "PHP",
             ".swift": "Swift", ".sh": "Shell", ".html": "HTML", ".css": "CSS", ".sql": "SQL"}
READABLE = set(LANGUAGES) | {".md", ".txt", ".rst", ".toml", ".yml", ".yaml", ".json", ".cfg", ".ini", ".gradle", ".mod"}
MANIFESTS = {"requirements.txt", "pyproject.toml", "package.json", "go.mod", "cargo.toml", "pom.xml",
             "build.gradle", "gemfile", "composer.json", "dockerfile", "docker-compose.yml"}
VENDORED = re.compile(r"(^|/)(node_modules|vendor|dist|build|\.venv|__pycache__|third_party)/")
ENTRY = {"main", "app", "index", "server", "cli", "__main__", "api"}


def _get(url, headers, limit):
    with httpx.stream("GET", url, headers=headers, timeout=10, follow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError(f"GitHub returned {response.status_code}. Check the public URL and API quota.")
        body = bytearray()
        for chunk in response.iter_bytes(65536):
            body.extend(chunk)
            if len(body) > limit:
                raise ValueError("GitHub response too large.")
        return bytes(body)


def _api(path, accept="application/vnd.github+json"):
    headers = {"Accept": accept}
    # Optional: raises GitHub's anonymous limit of 60 requests per hour.
    if "ATHENA_GITHUB_TOKEN" in os.environ or "ATHENA_GITHUB_TOKEN" in os.getenv("ATHENA_KEYCHAIN", ""):
        headers["Authorization"] = "Bearer " + secret("ATHENA_GITHUB_TOKEN")
    return _get(API + path, headers, 8_000_000)


def _raw(repo, sha, path):
    # Raw downloads carry no token and do not consume API quota.
    return _get(f"{RAW}{repo}/{sha}/{quote(path)}", {}, MAX_FILE * 2).decode("utf-8-sig")


def rank(path, keywords):
    """Lower sorts first."""
    name = posixpath.basename(path).lower()
    stem = name.rsplit(".", 1)[0]
    score = 4 * len(terms(path) & keywords)
    score += 9 if name.startswith("readme") and "/" not in path else 0
    score += 7 if name in MANIFESTS else 0
    score += 5 if stem in ENTRY else 0
    score += 3 if name in ("architecture.md", "contributing.md", "security.md") else 0
    score += 2 if posixpath.splitext(name)[1] in LANGUAGES else 0
    score -= 3 if "test" in path.lower() and "test" not in keywords else 0
    return (-score, path.count("/"), len(path), path)


def dependencies(path, text):
    name = posixpath.basename(path).lower()
    try:
        if name == "requirements.txt":
            found = [x.split("#")[0].strip() for x in text.splitlines()]
            return [x for x in found if x and not x.startswith("-")]
        if name == "package.json":
            data = json.loads(text)
            return [f"{k} {v}" for key in ("dependencies", "devDependencies") for k, v in data.get(key, {}).items()]
        if name == "pyproject.toml":
            return list(tomllib.loads(text).get("project", {}).get("dependencies", []))
        if name == "cargo.toml":
            return list(tomllib.loads(text).get("dependencies", {}))
        if name == "go.mod":
            return re.findall(r"^\s*(?:require\s+)?([\w./-]+\.[\w./-]+)\s+v\S+", text, re.M)
    except (ValueError, AttributeError, TypeError):
        return []
    return []


def overview(repo, meta, sha, tree, truncated):
    files = [x for x in tree if x["type"] == "blob"]
    paths = [x["path"] for x in files]
    own = [p for p in paths if not VENDORED.search(p)]
    sizes = Counter()
    for item in files:
        language = LANGUAGES.get(posixpath.splitext(item["path"])[1].lower())
        if language and not VENDORED.search(item["path"]):
            sizes[language] += item.get("size", 0)
    total = sum(sizes.values()) or 1
    folders = Counter(p.split("/")[0] + "/" if "/" in p else "(root)" for p in own)
    tests = [p for p in own if re.search(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|[._](test|spec)\.\w+$", p)]
    ci = [p for p in paths if p.startswith(".github/workflows/") or p in (".gitlab-ci.yml", ".circleci/config.yml")]
    licence = (meta.get("license") or {}).get("spdx_id")
    facts = [
        f"Repository {repo} at commit {sha[:12]}. {meta.get('description') or 'No description.'}",
        "Code size by language: " + (", ".join(f"{k} {v * 100 / total:.0f}%" for k, v in sizes.most_common(6)) or "none detected"),
        f"{len(paths)} files. Largest folders: " + ", ".join(f"{k} ({v})" for k, v in folders.most_common(10)),
        f"Test files: {len(tests)}" + (f", for example {', '.join(tests[:5])}" if tests else ""),
        "CI configuration: " + (", ".join(ci[:6]) or "none found"),
        f"License: {licence or 'none declared'}. Stars {meta.get('stargazers_count', 0)}, open issues and pull requests {meta.get('open_issues_count', 0)}.",
    ]
    if truncated:
        facts.append("GitHub truncated the file list, so these counts are partial.")
    return facts


def analyse(url, goal):
    repo = repository(url)
    meta = json.loads(_api(repo))
    if meta.get("private") is not False:
        raise ValueError("Only public repositories can be analysed.")
    sha = _api(repo + "/commits/HEAD", "application/vnd.github.sha").decode().strip()
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Cannot pin the repository revision.")
    listing = json.loads(_api(f"{repo}/git/trees/{sha}?recursive=1"))
    tree = listing["tree"]
    facts = overview(repo, meta, sha, tree, listing.get("truncated"))
    warnings = []
    try:
        commits = json.loads(_api(f"{repo}/commits?sha={sha}&per_page=10"))
        facts.append("Recent commits: " + "; ".join(
            f"{c['commit']['committer']['date'][:10]} {c['commit']['message'].splitlines()[0][:100]}" for c in commits))
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        warnings.append("commit history unavailable")
    keywords = terms(goal)
    wanted = sorted((x["path"] for x in tree if x["type"] == "blob" and 0 < x.get("size", 0) <= MAX_FILE
                     and not VENDORED.search(x["path"]) and not x["path"].endswith(("lock.json", "-lock.yaml"))
                     and (posixpath.splitext(x["path"])[1].lower() in READABLE
                          or posixpath.basename(x["path"]).lower() in MANIFESTS)),
                    key=lambda p: rank(p, keywords))[:MAX_FILES]
    documents, deps = [], []
    for path in wanted:
        try:
            text = _raw(repo, sha, path)
        except (httpx.HTTPError, ValueError):
            continue
        documents.append((path, text))
        deps.extend(dependencies(path, text))
    if len(documents) < len(wanted):
        warnings.append(f"{len(wanted) - len(documents)} file(s) could not be read")
    if deps:
        facts.append("Declared dependencies: " + ", ".join(dict.fromkeys(deps))[:1200])
    tree_url = f"https://github.com/{repo}/tree/{sha}"
    evidence = [{"quote": fact, "link": tree_url} for fact in facts]
    share = max(1, PASSAGES // max(1, len(documents)))
    for path, text in documents:
        spans = list(passages(text).values())
        order = sorted(range(len(spans)), key=lambda i: (-len(terms(spans[i][1]) & keywords), i))[:share]
        for i in sorted(order):
            line, span = spans[i]
            evidence.append({"quote": f"{path}: {span}",
                             "link": f"https://github.com/{repo}/blob/{sha}/{quote(path)}#L{line}"})
    report = ["# " + repo, "", *[f"- {fact}" for fact in facts], "", "## Files read",
              *[f"- {path}" for path, _ in documents]]
    if warnings:
        report += ["", "Incomplete: " + "; ".join(warnings)]
    return {"evidence": evidence, "files_read": len(documents), "warnings": warnings,
            "report": "\n".join(report) + "\n"}
