import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx

from scripts.production_check import check, validate_origin


class ProductionCheckTests(unittest.TestCase):
    def test_origin(self):
        self.assertEqual(validate_origin("https://studio.example/"), "https://studio.example")
        for value in ("http://x", "https://user:pass@x", "https://x/a", "https://x?q=1", "https://x#frag"):
            with self.assertRaises(ValueError):
                validate_origin(value)

    def test_health_workers_and_backups(self):
        token = "x" * 32
        now = 1700000000
        def handler(request):
            if request.url.path == "/ops/metrics":
                self.assertEqual(request.headers.get("Authorization"), "Bearer " + token)
                return httpx.Response(200, json={"workers": {
                    "execution": {"last_at": now},
                    "memory": {"last_at": now - 601},
                }})
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(200, json={"status": "ok"})
        with TemporaryDirectory() as tmp, httpx.Client(transport=httpx.MockTransport(handler)) as client:
            folder = Path(tmp)
            path = folder / "athena-test.dump.age"
            path.write_bytes(b"encrypted")
            os.utime(path, (now, now))
            result = check(client, "https://studio.example", token, folder, 600, 3600, now)
            self.assertFalse(result["encrypted_backup_fresh"])
            path.with_name(path.name + ".sha256").write_text("checksum")
            result = check(client, "https://studio.example", token, folder, 600, 3600, now)
            self.assertTrue(result["livez"] and result["healthz"] and result["worker_execution"])
            self.assertFalse(result["worker_memory"] or result["worker_notification"])
            self.assertTrue(result["encrypted_backup_fresh"])
            os.utime(path, (now - 3601, now - 3601))
            self.assertFalse(check(client, "https://studio.example", token, folder, 600, 3600, now)["encrypted_backup_fresh"])

    def test_invalid_response_fails_closed(self):
        def handler(request):
            if request.url.path == "/livez":
                return httpx.Response(302, headers={"Location": "https://other.example"})
            if request.url.path == "/healthz":
                return httpx.Response(200, content=b"a" * 65537)
            return httpx.Response(200, json={"workers": None})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(check(client, "https://studio.example", "x"*32, None, 600, 3600, 0),
                             {"livez": False, "healthz": False, "ops/metrics": False})
