"""Validate the resolved production Compose configuration without starting services."""
import argparse
import json
from pathlib import Path
import re
import stat
import subprocess
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SECRET = re.compile(r"[a-fA-F0-9]{64,128}")
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}")
PROVIDERS = {"Gemini": "GEMINI_API_KEY", "OpenAI": "OPENAI_API_KEY", "Claude": "ANTHROPIC_API_KEY"}


def integer(value, maximum):
    value = str(value)
    if not value.isascii() or not value.isdigit() or len(value) > 12:
        return None
    number = int(value)
    return number if number <= maximum else None


def review(config, *, runner=False):
    """Return static, secret-free failure messages, never configuration values."""
    failures = []
    services = config.get("services", {})
    app = services.get("app", {})
    proxy = services.get("proxy", {})
    db = services.get("db", {})
    env = app.get("environment", {})
    db_env = db.get("environment", {})
    domain = proxy.get("environment", {}).get("ATHENA_DOMAIN", "")
    if (not DOMAIN.fullmatch(domain or "") or domain.lower().endswith(
            (".example.com", ".example.org", ".example.net", ".invalid", ".localhost", ".test", ".local"))
            or domain.lower() in ("example.com", "example.org", "example.net")):
        failures.append("Set a real public ATHENA_DOMAIN.")
    if env.get("ATHENA_PUBLIC_ORIGIN") != "https://" + (domain or ""):
        failures.append("ATHENA_PUBLIC_ORIGIN must exactly match the HTTPS domain.")
    if str(env.get("ATHENA_PRODUCTION")) != "1":
        failures.append("Production mode must be enabled.")
    secrets = (db_env.get("POSTGRES_PASSWORD"), db_env.get("ATHENA_DB_PASSWORD"), env.get("ATHENA_METRICS_TOKEN"))
    if not all(isinstance(x, str) and SECRET.fullmatch(x) for x in secrets) or len(set(secrets)) != 3:
        failures.append("Use three distinct 64+ character random hex database and metrics secrets.")
    if env.get("ATHENA_DATABASE_URL") != f"postgresql://athena:{secrets[1]}@db:5432/athena":
        failures.append("Application must use the restricted database role and matching password.")
    if not all(env.get(key) for key in ("ATHENA_SMTP_HOST", "ATHENA_SMTP_FROM", "ATHENA_SMTP_USER", "ATHENA_SMTP_PASSWORD")):
        failures.append("Configure authenticated SMTP for verification and recovery.")
    if env.get("ATHENA_SMTP_MODE") not in ("ssl", "starttls") or not integer(env.get("ATHENA_SMTP_PORT"), 65535):
        failures.append("Configure a valid SMTP port and mandatory TLS mode.")
    if not env.get("ATHENA_GOOGLE_CLIENT_ID") or not env.get("ATHENA_GOOGLE_CLIENT_SECRET"):
        failures.append("Configure both Google OAuth credentials.")
    budget = integer(env.get("ATHENA_DAILY_RESERVED_PAISE"), 10**9)
    if budget is None:
        failures.append("Set a valid installation reservation ceiling.")
    if not integer(env.get("ATHENA_DAILY_MODEL_CALLS"), 100000):
        failures.append("Set a positive daily model-call ceiling for launch.")
    authorized = False
    for provider, key in PROVIDERS.items():
        if not env.get(key):
            continue
        prefix = "ATHENA_" + provider.upper()
        rate = integer(env.get(prefix + "_RESERVE_PAISE") or "0", 100000)
        free = env.get(prefix + "_FREE_TIER") == "1"
        if rate is None or (rate > 0 and free) or (not rate and not free) or (rate and (budget is None or rate > budget)):
            failures.append(f"Review {provider} free-tier or paid reservation settings.")
        else:
            authorized = True
    try:
        local = urlsplit(env.get("ATHENA_OLLAMA_URL", ""))
        local_ready = (local.scheme in ("http", "https") and local.hostname
                       and local.hostname not in ("localhost", "127.0.0.1", "::1", "0.0.0.0")
                       and local.username is None and not local.query and not local.fragment)
    except ValueError:
        local_ready = False
    if not authorized and not local_ready:
        failures.append("Configure at least one authorized cloud provider or a reachable private Ollama host.")
    for name, service in (("app", app), ("db", db), ("proxy", proxy)):
        if service.get("privileged") or service.get("network_mode") == "host":
            failures.append(f"{name} must not run privileged or use the host network.")
        if name != "proxy" and service.get("ports"):
            failures.append(f"{name} must not publish ports.")
        if name != "db" and (not service.get("read_only") or "ALL" not in service.get("cap_drop", [])):
            failures.append(f"{name} must retain its read-only filesystem and dropped capabilities.")
        if "no-new-privileges:true" not in service.get("security_opt", []):
            failures.append(f"{name} must retain its no-new-privileges policy.")
        for mount in service.get("volumes", []):
            if isinstance(mount, dict) and any("docker.sock" in str(mount.get(k, "")) for k in ("source", "target")):
                failures.append(f"{name} must not mount a Docker socket.")
    if not config.get("networks", {}).get("storage", {}).get("internal"):
        failures.append("The database storage network must be internal.")
    if runner:
        try:
            url = urlsplit(env.get("ATHENA_RUNNER_URL", ""))
            valid = (url.scheme == "https" and url.hostname and url.path == "/execute"
                     and url.username is None and not url.query and not url.fragment)
        except ValueError:
            valid = False
        if env.get("ATHENA_SANDBOX") != "remote" or not valid:
            failures.append("Configure the dedicated HTTPS private runner endpoint.")
        mounts = [m for m in app.get("volumes", []) if isinstance(m, dict) and m.get("target") == "/runner"]
        if len(mounts) != 1 or not mounts[0].get("read_only"):
            failures.append("Mount the private runner client certificate directory read-only.")
        else:
            folder = Path(mounts[0]["source"])
            if not all((folder / filename).is_file() for filename in ("ca.pem", "client.pem", "client.key")):
                failures.append("Supply the three private runner client certificate files.")
    elif env.get("ATHENA_SANDBOX"):
        failures.append("Execution must remain disabled unless the private runner overlay is selected.")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / "deploy/production.env")
    parser.add_argument("--runner", action="store_true")
    args = parser.parse_args()
    path = args.env_file
    try:
        secure = path.is_file() and not path.is_symlink() and not stat.S_IMODE(path.stat().st_mode) & 0o077
    except OSError:
        secure = False
    if not secure:
        print("FAIL: create a private regular production env file (chmod 600).")
        return 1
    command = ["docker", "compose", "--env-file", str(path.resolve()), "-f", str(ROOT / "deploy/compose.yml")]
    if args.runner:
        command += ["-f", str(ROOT / "deploy/runner-client.yml")]
    try:
        # Compose resolves variables; never echo stdout/stderr because they may contain secrets.
        process = subprocess.run(command + ["config", "--format", "json"], capture_output=True, timeout=30, check=True)
        failures = review(json.loads(process.stdout), runner=args.runner)
    except (subprocess.SubprocessError, OSError, ValueError, TypeError, KeyError, AttributeError):
        print("FAIL: could not resolve or validate Compose configuration. Inspect it privately.")
        return 1
    for failure in failures:
        print("FAIL:", failure)
    if failures:
        return 1
    print("PASS: static deployment configuration. Live DNS, TLS, SMTP, providers, sandbox and recovery still require staging verification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
