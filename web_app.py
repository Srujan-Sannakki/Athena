"""Local browser interface for Athena's saved CSV workflow."""

import argparse
from contextlib import closing
import csv
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from urllib.parse import unquote

from athena import MAX_INPUT_BYTES
from runs import POLICIES, SCHEMA, approve, describe, revise, submit, submit_bytes


ROOT = Path(__file__).resolve().parent
RUN_PATH = re.compile(r"/api/runs/([0-9a-f]{32})(?:/(revise|approve))?")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class RequestError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


class AthenaServer(ThreadingHTTPServer):
    def __init__(self, port: int, database: Path):
        self.database = database
        super().__init__(("127.0.0.1", port), AthenaHandler)


class AthenaHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.handle_request(write=False)

    def do_POST(self):
        self.handle_request(write=True)

    def handle_request(self, *, write: bool):
        try:
            allowed_hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            host = self.headers.get("Host")
            if host not in allowed_hosts:
                raise RequestError(HTTPStatus.FORBIDDEN, "Open Athena from its local address.")
            if write and (
                self.headers.get("X-Athena-Request") != "1"
                or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
            ):
                raise RequestError(HTTPStatus.FORBIDDEN, "This action must come from Athena.")

            if not write and self.path in ASSETS:
                name, content_type = ASSETS[self.path]
                self.send_data(HTTPStatus.OK, (ROOT / "web" / name).read_bytes(), content_type)
                return
            status, payload = self.api(write=write)
        except RequestError as error:
            status, payload = error.status, {"error": str(error)}
        except (ValueError, csv.Error) as error:
            status, payload = HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)}
        except (OSError, sqlite3.Error):
            status, payload = HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Local storage is unavailable."}

        self.send_data(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def send_data(self, status, data: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def read_body(self, limit: int) -> bytes:
        length_header = self.headers.get("Content-Length", "")
        if not length_header.isascii() or not length_header.isdecimal() or len(length_header) > 12:
            raise RequestError(HTTPStatus.BAD_REQUEST, "The request needs a valid content length.")
        length = int(length_header)
        if length > limit:
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request is too large.")
        self.connection.settimeout(10)
        body = self.rfile.read(length)
        if len(body) != length:
            raise RequestError(HTTPStatus.BAD_REQUEST, "The request body ended early.")
        return body

    def api(self, *, write: bool):
        match = RUN_PATH.fullmatch(self.path)
        if self.path not in {"/api/runs", "/api/runs/sample"} and match is None:
            raise RequestError(HTTPStatus.NOT_FOUND, "Page not found.")

        # Read request data before taking a database lock.
        if write and self.path == "/api/runs":
            name = unquote(self.headers.get("X-Athena-File", ""), errors="strict")
            if not name.lower().endswith(".csv") or len(name) > 255 or "/" in name or "\\" in name:
                raise ValueError("Choose a CSV file.")
            raw = self.read_body(MAX_INPUT_BYTES)
            goal = self.headers.get("X-Athena-Goal")
            key = self.headers.get("Idempotency-Key")
            if goal is not None:
                goal = unquote(goal, errors="strict")
                if not key or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", key):
                    raise ValueError("Provide an Idempotency-Key of 1–128 letters, digits or ._:-")

        elif write and match and match[2]:
            action = json.loads(self.read_body(1024))
            if not isinstance(action, dict) or type(action.get("version")) is not int:
                raise ValueError("Provide a plan version to act on.")

        with closing(sqlite3.connect(self.server.database)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if self.path == "/api/runs":
                if write:
                    if goal is not None:
                        existing = connection.execute(
                            """SELECT r.id, r.input_name, r.input_sha256, q.specification
                               FROM requests q JOIN runs r ON q.run_id = r.id
                               WHERE q.request_key = ?""", (key,),
                        ).fetchone()
                        if existing:
                            if (
                                existing["input_name"] != name
                                or existing["input_sha256"] != sha256(raw).hexdigest()
                                or json.loads(existing["specification"])["goal"] != goal
                            ):
                                raise RequestError(HTTPStatus.CONFLICT, "Key already used for a different request.")
                            return HTTPStatus.OK, describe(connection, existing["id"])
                    run_id = submit_bytes(connection, name, raw, goal, key)
                    return HTTPStatus.CREATED, describe(connection, run_id)
                rows = connection.execute(
                    "SELECT id, input_name, state FROM runs ORDER BY rowid DESC LIMIT 25",
                )
                return HTTPStatus.OK, [dict(row) for row in rows]

            if write and self.path == "/api/runs/sample":
                run_id = submit(connection, ROOT / "examples" / "sales.csv")
                return HTTPStatus.CREATED, describe(connection, run_id)

            if match is not None:
                run_id, operation = match.groups()
                run = connection.execute(
                    "SELECT id, current_version, state FROM runs WHERE id = ?", (run_id,),
                ).fetchone()
                if run is None:
                    raise RequestError(HTTPStatus.NOT_FOUND, "That run could not be found.")
                if not write and operation is None:
                    return HTTPStatus.OK, describe(connection, run_id)
                if write and operation is not None:
                    if operation == "revise" and action.get("blank_policy") not in POLICIES:
                        raise ValueError("Choose how to handle blank amounts.")
                    try:
                        if operation == "revise":
                            revise(connection, run, action["version"], action["blank_policy"])
                        else:
                            approve(connection, run, action["version"])
                    except ValueError as error:
                        raise RequestError(HTTPStatus.CONFLICT, str(error)) from error
                    return HTTPStatus.OK, describe(connection, run_id)

        raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "That action is unavailable.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", type=Path, default=Path(".athena.sqlite3"))
    args = parser.parse_args()
    try:
        with AthenaServer(args.port, args.db) as server:
            with closing(sqlite3.connect(server.database)) as connection:
                connection.executescript(SCHEMA)
            with subprocess.Popen(
                [sys.executable, str(ROOT / "runs.py"), "--db", str(server.database), "worker", "--watch"],
            ) as worker:
                print(f"Athena is ready at http://127.0.0.1:{server.server_port}", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    if worker.poll() is None:
                        worker.terminate()
                        try:
                            worker.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            worker.kill()
    except (OSError, sqlite3.Error) as error:
        parser.exit(1, f"Could not start Athena: {error}\n")


if __name__ == "__main__":
    main()
