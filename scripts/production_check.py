"""External, secret-safe readiness probe for the single-process Studio deployment."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

import httpx

MAX_RESPONSE = 64 * 1024
WORKERS = ("execution", "memory", "notification")


def validate_origin(origin):
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.password is not None or url.path not in ("", "/")
            or url.query or url.fragment):
        raise ValueError("Use a plain HTTPS origin without credentials, path or query.")
    return origin.rstrip("/")


def read_json(client, url, token=None):
    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code != 200:
            raise ValueError("Unexpected HTTP status")
        data = bytearray()
        for chunk in response.iter_bytes(chunk_size=4096):
            data.extend(chunk)
            if len(data) > MAX_RESPONSE:
                raise ValueError("Oversized probe response")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("Invalid probe response")
        return result


def check(client, origin, token, backup_dir, worker_age, backup_age, now):
    result = {}
    for route in ("livez", "healthz", "ops/metrics"):
        try:
            payload = read_json(client, origin + "/" + route,
                                token if route == "ops/metrics" else None)
            if route != "ops/metrics":
                result[route] = payload.get("status") == "ok"
                continue
            workers = payload["workers"]
            for name in WORKERS:
                last = workers.get(name, {}).get("last_at")
                result["worker_" + name] = (type(last) is int and
                                             -60 <= now - last <= worker_age)
            result[route] = True
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            result[route] = False
    if backup_dir is not None:
        result["encrypted_backup_fresh"] = False
        try:
            for path in backup_dir.glob("athena-*.dump.age"):
                manifest = path.with_name(path.name + ".sha256")
                if path.is_symlink() or manifest.is_symlink():
                    continue
                if not path.is_file() or not manifest.is_file():
                    continue
                info = path.stat()
                if info.st_size > 0 and manifest.stat().st_size > 0 and -60 <= now - info.st_mtime <= backup_age:
                    result["encrypted_backup_fresh"] = True
                    break
        except OSError:
            pass
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--worker-max-age", type=int, default=600)
    parser.add_argument("--backup-max-age", type=int, default=36 * 3600)
    args = parser.parse_args()
    token = os.getenv("ATHENA_METRICS_TOKEN", "")
    try:
        origin = validate_origin(args.origin)
        if len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
            raise ValueError("Set a valid ATHENA_METRICS_TOKEN environment variable.")
        if min(args.worker_max_age, args.backup_max_age) <= 0:
            raise ValueError("Age thresholds must be positive.")
    except ValueError as exc:
        parser.error(str(exc))
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
        result = check(client, origin, token, args.backup_dir, args.worker_max_age,
                       args.backup_max_age, time.time())
    print(json.dumps(result, sort_keys=True))
    return 0 if all(result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
