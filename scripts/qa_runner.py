"""Run synthetic tests against the operator-configured private runner."""
import argparse
import os
import json
import shutil
import subprocess
from uuid import uuid4
from studio import remote_runner, sandbox


def local_preflight():
    """Exercise the exact production sandbox command with trusted synthetic code."""
    remote_runner.validate_worker()
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("Docker is unavailable on the isolated runner.")
    image, seconds = sandbox.settings()
    name = "athena-preflight-" + uuid4().hex
    payload = json.dumps({"files": {"solution.py": "print('athena-preflight-ok')"},
                          "mode": "script", "nonce": uuid4().hex, "doctests": False})
    try:
        result = subprocess.run(sandbox.command(docker, name, image), input=payload,
                                text=True, capture_output=True, timeout=seconds)
        if (result.returncode or "ATHENA-SANDBOX-STARTED" not in result.stderr
                or result.stdout.strip() != "athena-preflight-ok"):
            # The payload is synthetic, not a user objective. Report bounded
            # Docker diagnostics here, not through the production API.
            print(result.stderr[-4096:], flush=True)
            raise SystemExit(f"FAIL: isolated Docker/runsc preflight (exit {result.returncode})")
    except subprocess.TimeoutExpired:
        raise SystemExit("FAIL: isolated Docker/runsc startup timed out") from None
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True, timeout=10)
    print("PASS: actual Docker/runsc sandbox startup", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isolation", action="store_true", help="Also exercise filesystem, identity, network and timeout limits.")
    parser.add_argument("--local-preflight", action="store_true",
                        help="Run a trusted synthetic job using the exact Docker/runsc command.")
    args = parser.parse_args()
    if args.local_preflight:
        if args.isolation:
            parser.error("Select either local preflight or remote isolation testing.")
        local_preflight()
        return
    if not sandbox.remote() or os.getenv("ATHENA_OFFLINE") == "1":
        raise SystemExit("Set ATHENA_SANDBOX=remote and configure the runner's mutual TLS client.")
    source = '"""Example:\n>>> add(1, 2)\n3\n"""\ndef add(a,b): return a+b'
    tests = """import unittest, solution
class Example(unittest.TestCase):
    def test_add(self): self.assertEqual(solution.add(3,4), 7)
"""
    files = {"solution.py":source,"test_solution.py":tests}
    result = sandbox.run(files,"tests")
    if not result["passed"] or result["tests"] != 1 or result["doctests"] != 1:
        raise SystemExit("FAIL: valid tests or doctest missing")
    failed = sandbox.run({**files,"solution.py":sandbox.hollow(source)},"tests",include_doctests=False)
    if failed["passed"] or failed["tests"] != 1 or failed["exit"] != 1:
        raise SystemExit("FAIL: negative control did not produce one failing test")
    print("PASS: remote tests, doctest and negative control", flush=True)
    if args.isolation:
        # Use synthetic, non-sensitive probes. The reserved documentation address
        # must not be reachable; the immutable filesystem must reject writes.
        probe = """import errno, os, socket
assert os.getuid() == 65534 and os.getgid() == 65534
with open('/proc/net/dev') as f:
    assert all(line.split(':')[0].strip() == 'lo' for line in f if ':' in line)
try:
    with open('/isolation-probe', 'w') as f:
        f.write('probe')
except OSError as exc:
    assert exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
else:
    raise AssertionError('root filesystem writable')
with open('/tmp/isolation-probe', 'w') as f:
    f.write('temporary')
try:
    with socket.create_connection(('192.0.2.1', 80), timeout=2):
        raise AssertionError('unexpected egress')
except OSError:
    pass
print('isolation checks passed')
"""
        result = sandbox.run({"solution.py":probe}, "script")
        if not result["passed"] or "isolation checks passed" not in result["output"]:
            raise SystemExit("FAIL: sandbox isolation checks")
        result = sandbox.run({"solution.py":"import time; time.sleep(90)"}, "script")
        if result["passed"] or "[stopped: exceeded" not in result["output"]:
            raise SystemExit("FAIL: sandbox wall-clock timeout")
        print("PASS: identity, filesystem, network and timeout checks", flush=True)


if __name__ == "__main__":
    main()
