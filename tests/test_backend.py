import os
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.getenv("ATHENA_TEST_DATABASE_URL"), "Requires a dedicated PostgreSQL test database")
class BackendTests(unittest.TestCase):
    def test_approval_to_result(self):
        from fastapi.testclient import TestClient
        from backend import app
        from uuid import uuid4

        headers = {
            "X-Athena-Request": "1", "X-Athena-File": "orders.csv",
            "X-Athena-Goal": "Sum revenue by city", "Idempotency-Key": uuid4().hex,
        }
        with patch.dict(os.environ, ATHENA_DATABASE_URL=os.environ["ATHENA_TEST_DATABASE_URL"]):
            with TestClient(app, headers=headers) as client:
                raw = b"City,Revenue\nGoa,5\nGoa,7\n"
                response = client.post("/api/runs", content=raw)
                self.assertEqual(response.status_code, 201, response.text)
                run = response.json()
                path = "/api/runs/" + run["id"]
                self.assertEqual(client.post("/api/runs", content=raw).json()["id"], run["id"])
                self.assertEqual(client.post(path + "/approve", json={"version": 2}).status_code, 409)
                self.assertEqual(client.post(path + "/approve", json={"version": 1}).status_code, 200)
                for _ in range(60):
                    saved = client.get(path).json()
                    if saved["state"] == "verified":
                        break
                    time.sleep(.1)
                self.assertEqual(saved["state"], "verified")
                self.assertEqual(saved["outcome"]["totals"][0]["total"], "12.00")
