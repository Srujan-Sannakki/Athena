import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.deployment_preflight import review


def configuration():
    admin, password, metrics = "a" * 64, "b" * 64, "c" * 64
    isolation = {"read_only": True, "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"]}
    return {
        "services": {
            "app": {**isolation, "environment": {
                "ATHENA_PUBLIC_ORIGIN": "https://studio.example.dev",
                "ATHENA_PRODUCTION": "1", "ATHENA_METRICS_TOKEN": metrics,
                "ATHENA_DATABASE_URL": f"postgresql://athena:{password}@db:5432/athena",
                "ATHENA_SMTP_HOST": "smtp.example.dev", "ATHENA_SMTP_FROM": "test@example.dev",
                "ATHENA_SMTP_USER": "test", "ATHENA_SMTP_PASSWORD": "synthetic",
                "ATHENA_SMTP_MODE": "starttls", "ATHENA_SMTP_PORT": "587",
                "ATHENA_GOOGLE_CLIENT_ID": "synthetic", "ATHENA_GOOGLE_CLIENT_SECRET": "synthetic",
                "GEMINI_API_KEY": "synthetic", "ATHENA_GEMINI_FREE_TIER": "1",
                "ATHENA_DAILY_RESERVED_PAISE": "0", "ATHENA_DAILY_MODEL_CALLS": "100",
            }},
            "db": {"security_opt": ["no-new-privileges:true"], "environment": {
                "POSTGRES_PASSWORD": admin, "ATHENA_DB_PASSWORD": password,
            }},
            "proxy": {**isolation, "environment": {"ATHENA_DOMAIN": "studio.example.dev"}},
        },
        "networks": {"storage": {"internal": True}},
    }


class DeploymentPreflightTests(unittest.TestCase):
    def test_valid_config(self):
        self.assertEqual(review(configuration()), [])

    def test_reject_incomplete_or_unsafe_configuration(self):
        for target, value in [
            ("ATHENA_PUBLIC_ORIGIN", "http://studio.example.dev"),
            ("ATHENA_METRICS_TOKEN", "short"),
            ("ATHENA_METRICS_TOKEN", "a" * 64),
            ("ATHENA_SMTP_PASSWORD", ""),
            ("ATHENA_SMTP_MODE", "plain"),
            ("ATHENA_SMTP_PORT", "0"),
            ("ATHENA_GOOGLE_CLIENT_SECRET", ""),
            ("ATHENA_GEMINI_FREE_TIER", ""),
            ("ATHENA_GEMINI_RESERVE_PAISE", "1"),
            ("ATHENA_DAILY_MODEL_CALLS", "0"),
        ]:
            with self.subTest(target=target):
                config = configuration()
                config["services"]["app"]["environment"][target] = value
                failures = review(config)
                self.assertTrue(failures)
                self.assertNotIn("synthetic", " ".join(failures))
                self.assertNotIn("a" * 64, " ".join(failures))

    def test_network_and_socket_boundaries(self):
        for update in ({"ports": [{"published": 8010}]}, {"privileged": True},
                       {"volumes": [{"source": "/var/run/docker.sock", "target": "/socket"}]},
                       {"read_only": False}, {"network_mode": "host"}):
            config = configuration()
            config["services"]["app"].update(update)
            self.assertTrue(review(config))
        config = configuration()
        config["networks"]["storage"]["internal"] = False
        self.assertTrue(review(config))

    def test_paid_provider_must_fit_budget(self):
        config = configuration()
        env = config["services"]["app"]["environment"]
        env.update(ATHENA_GEMINI_FREE_TIER="", ATHENA_GEMINI_RESERVE_PAISE="3",
                   ATHENA_DAILY_RESERVED_PAISE="3")
        self.assertEqual(review(config), [])
        env["ATHENA_DAILY_RESERVED_PAISE"] = "2"
        self.assertTrue(review(config))

    def test_runner_overlay(self):
        config = configuration()
        app = config["services"]["app"]
        app["environment"].update(ATHENA_SANDBOX="remote", ATHENA_RUNNER_URL="https://runner.internal:8443/execute")
        self.assertTrue(review(config, runner=True))
        with TemporaryDirectory() as tmp:
            for name in ("ca.pem", "client.pem", "client.key"):
                (Path(tmp) / name).touch()
            app["volumes"] = [{"source": tmp, "target": "/runner", "read_only": True}]
            self.assertEqual(review(config, runner=True), [])
            self.assertTrue(review(config))
            bad = copy.deepcopy(config)
            bad["services"]["app"]["volumes"][0]["read_only"] = False
            self.assertTrue(review(bad, runner=True))
