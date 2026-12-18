from contextlib import closing, redirect_stderr
from http.client import HTTPResponse
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest

from runs import SCHEMA
from web_app import AthenaHandler


ROOT = Path(__file__).resolve().parents[1]


class BufferedSocket:
    """Provide byte streams for HTTP request and response tests."""

    def __init__(self, request):
        self.request = BytesIO(request)
        self.response = BytesIO()

    def makefile(self, *_args):
        return self.request

    def sendall(self, data):
        self.response.write(data)

    def settimeout(self, _seconds):
        pass


class ResponseReader:
    def __init__(self, data):
        self.data = data

    def makefile(self, *_args):
        return BytesIO(self.data)


class BrowserApiTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "athena.sqlite3"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript(SCHEMA)
        self.server = SimpleNamespace(database=self.database, server_port=8000)

    def http(self, method, path, body=b"", headers=None):
        request_headers = {
            "Host": "127.0.0.1:8000",
            "Content-Length": str(len(body)),
            "X-Athena-Request": "1",
            **(headers or {}),
        }
        head = f"{method} {path} HTTP/1.1\r\n" + "".join(
            f"{key}: {value}\r\n" for key, value in request_headers.items()
        )
        socket = BufferedSocket(head.encode() + b"\r\n" + body)
        with redirect_stderr(StringIO()):
            AthenaHandler(socket, ("127.0.0.1", 30000), self.server)
        with closing(HTTPResponse(ResponseReader(socket.response.getvalue()))) as response:
            response.begin()
            status = response.status
            content = response.read()
            return status, json.loads(content) if response.getheader("Content-Type").startswith(
                "application/json",
            ) else content

    def test_page_and_assets(self):
        status, html = self.http("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"New CSV run", html)
        self.assertEqual(self.http("GET", "/app.js")[0], 200)
        self.assertEqual(self.http("GET", "/styles.css")[0], 200)

    def test_review_and_result_across_http_and_worker(self):
        created, run = self.http("POST", "/api/runs/sample")
        self.assertEqual(created, 201)
        path = "/api/runs/" + run["id"]
        revised, revision = self.http(
            "POST", path + "/revise", b'{"version":1,"blank_policy":"exclude"}',
        )
        self.assertEqual(revised, 200)
        self.assertEqual(revision["current_version"], 2)
        self.assertEqual(self.http("POST", path + "/approve", b'{"version":1}')[0], 409)
        status, approved = self.http("POST", path + "/approve", b'{"version":2}')
        self.assertEqual((status, approved["state"]), (200, "approved"))

        with subprocess.Popen(
            [sys.executable, "runs.py", "--db", str(self.database), "worker", "--watch"],
            cwd=ROOT, stdout=subprocess.DEVNULL,
        ) as worker:
            try:
                deadline = time.monotonic() + 5
                status, final = self.http("GET", path)
                while final["state"] != "verified" and worker.poll() is None and time.monotonic() < deadline:
                    time.sleep(.05)
                    status, final = self.http("GET", path)
            finally:
                if worker.poll() is None:
                    worker.terminate()
        self.assertEqual((status, final["state"]), (200, "verified"))
        self.assertEqual(final["outcome"]["totals"][1], {"region": "West", "total": "17.00"})
        self.assertEqual(self.http("GET", "/api/runs")[1][0]["id"], run["id"])

    def test_upload_validation_and_cross_origin_write(self):
        self.assertEqual(self.http("POST", "/api/runs/sample", headers={"Origin": "https://example.org"})[0], 403)
        self.assertEqual(self.http("POST", "/api/runs/sample", headers={"X-Athena-Request": ""})[0], 403)
        headers = {"X-Athena-File": "my%20sales.csv"}
        self.assertEqual(self.http("POST", "/api/runs", b"invalid", headers)[0], 422)
        status, run = self.http("POST", "/api/runs", b"region,amount\nWest,7\n", headers)
        self.assertEqual((status, run["input_name"], run["state"]), (201, "my sales.csv", "awaiting_approval"))

    def test_custom_goal_uses_saved_columns_and_replays_safely(self):
        headers = {
            "X-Athena-File": "orders.csv",
            "X-Athena-Goal": "Sum%20revenue%20by%20city",
            "Idempotency-Key": "orders-1",
        }
        raw = b"City,Order,Revenue\nGoa,1,12.50\nGoa,2,2.25\nPune,3,9\nPune,4,\n"
        status, run = self.http("POST", "/api/runs", raw, headers)
        self.assertEqual(status, 201)
        self.assertEqual(run["request"]["group_by"], "City")
        self.assertEqual(run["request"]["amount"], "Revenue")
        self.assertEqual(self.http("POST", "/api/runs", raw, headers), (200, run))
        self.assertEqual(self.http("POST", "/api/runs", raw + b"Goa,5,2\n", headers)[0], 409)
        self.assertEqual(len(self.http("GET", "/api/runs")[1]), 1)
        path = "/api/runs/" + run["id"]
        self.assertEqual(self.http("POST", path + "/approve", b'{"version":1}')[0], 200)
        subprocess.run(
            [sys.executable, "runs.py", "--db", str(self.database), "worker"],
            cwd=ROOT, check=True, capture_output=True,
        )
        final = self.http("GET", path)[1]
        self.assertEqual(final["state"], "verified")
        self.assertEqual(final["outcome"]["excluded"], 1)
        self.assertEqual(final["outcome"]["totals"], [
            {"region": "Goa", "total": "14.75"}, {"region": "Pune", "total": "9.00"},
        ])

    def test_unsupported_requests_do_not_create_runs(self):
        for goal in ("Average revenue by city", "Sum cost by city", "Sum city by city"):
            headers = {"X-Athena-File": "orders.csv", "X-Athena-Goal": goal, "Idempotency-Key": "a"}
            status, _ = self.http("POST", "/api/runs", b"city,revenue\nPune,9\n", headers)
            self.assertEqual(status, 422)
        self.assertEqual(self.http("GET", "/api/runs")[1], [])
