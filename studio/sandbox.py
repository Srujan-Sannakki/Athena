"""Run generated Python in a throwaway container. There is no host fallback."""
import ast
import json
import os
import re
import shutil
import subprocess
from threading import Thread
from uuid import uuid4

OUTPUT_LIMIT = 64 * 1024

# Files arrive on stdin, so nothing from the host is mounted into the container.
BOOTSTRAP = """
import doctest, importlib, json, os, runpy, sys, unittest
print("ATHENA-SANDBOX-STARTED", file=sys.stderr, flush=True)
job = json.load(sys.stdin)
os.chdir("/tmp")
for name, body in job["files"].items():
    with open(name, "w", encoding="utf-8") as handle:
        handle.write(body)
sys.path.insert(0, "/tmp")
sys.stdin = open(os.devnull)
if job["mode"] == "tests":
    nonce = job.pop("nonce")
    found = unittest.TextTestRunner(stream=sys.stderr).run(unittest.defaultTestLoader.loadTestsFromName("test_solution"))
    examples = doctest.testmod(importlib.import_module("solution")) if job["doctests"] else doctest.TestResults(0, 0)
    print(f"Docstring examples: {examples.attempted} attempted, {examples.failed} failed", file=sys.stderr)
    print("\\nATHENA-RESULT", nonce, found.testsRun - len(found.skipped), len(found.failures) + len(found.errors) + len(found.unexpectedSuccesses),
          examples.attempted, examples.failed,
          file=sys.__stderr__, flush=True)
    sys.exit(0 if found.wasSuccessful() and not examples.failed else 1)
else:
    runpy.run_path("solution.py", run_name="__main__")
"""


class SandboxUnavailable(PermissionError):
    pass


class RemoteRunnerUnavailable(SandboxUnavailable):
    """The private runner is busy or temporarily unreachable; safe to retry isolated execution."""


REMOTE_RETRY_MESSAGE = "Private runner busy or temporarily unavailable."


def remote():
    return os.getenv("ATHENA_SANDBOX") == "remote"


def enabled():
    return (remote() and os.getenv("ATHENA_OFFLINE") != "1") or (os.getenv("ATHENA_SANDBOX") == "docker" and os.getenv("ATHENA_PRODUCTION") != "1")


def settings():
    seconds = int(os.getenv("ATHENA_SANDBOX_SECONDS", "30"))
    if not 1 <= seconds <= 600:
        raise ValueError("ATHENA_SANDBOX_SECONDS must be between 1 and 600.")
    return os.getenv("ATHENA_SANDBOX_IMAGE", "python:3.12-slim"), seconds


def hollow(source):
    """The same module with every function body removed."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.body = [ast.Return(ast.Constant(None))]
    return ast.unparse(ast.fix_missing_locations(tree))


def command(docker, name, image):
    runtime = os.getenv("ATHENA_SANDBOX_RUNTIME", "")
    if not re.fullmatch(r"[\w.-]{0,40}", runtime):
        raise ValueError("Invalid ATHENA_SANDBOX_RUNTIME.")
    return [docker, "run", *(["--runtime", runtime] if runtime else []), "--rm", "-i", "--name", name, "--pull", "never",
            "--network", "none", "--ipc", "none", "--hostname", "sandbox", "--read-only",
            "--ulimit", "nofile=128", "--ulimit", "core=0", "--ulimit", "fsize=8388608", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--memory", "256m", "--memory-swap", "256m", "--cpus", "1", "--pids-limit", "64",
            "--tmpfs", "/tmp:rw,size=16m,noexec,nosuid,nodev,mode=1777", "--log-driver", "none",
            "--env", "HOME=/tmp", "--entrypoint", "python", image, "-I", "-B", "-u", "-c", BOOTSTRAP]


def run(files, mode, *, include_doctests=True):
    """Return {passed, exit, output, tests, doctests}. The code's own output is untrusted text."""
    expected = {"solution.py", "test_solution.py"} if mode == "tests" else {"solution.py"}
    if not isinstance(mode, str) or mode not in {"tests", "script"} or not isinstance(files, dict) or set(files) != expected:
        raise ValueError("Sandbox accepts only the expected source and test files.")
    if any(not isinstance(body, str) for body in files.values()):
        raise ValueError("Sandbox source must be text.")
    nonce = uuid4().hex
    payload = json.dumps({"files": files, "mode": mode, "nonce": nonce, "doctests": include_doctests}).encode()
    if len(payload) > 262144:
        raise ValueError("Sandbox input exceeds 256 KiB.")
    if not enabled():
        raise SandboxUnavailable("Code execution is off. Configure an isolated runner.")
    if remote():
        from .remote_runner import execute
        return execute(files, mode, include_doctests)
    docker = shutil.which("docker")
    if not docker:
        raise SandboxUnavailable("Docker is not installed.")
    image, seconds = settings()
    name = "athena-" + uuid4().hex
    process = subprocess.Popen(command(docker, name, image), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    buffers = {"out": bytearray(), "err": bytearray()}
    overflow = []

    def kill():
        # Stop the CLI immediately, including a blocked stdin write, then remove any container.
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        try:
            subprocess.run([docker, "rm", "-f", name], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def drain(stream, key):
        while chunk := stream.read1(4096):
            room = OUTPUT_LIMIT - len(buffers[key])
            buffers[key].extend(chunk[:room])
            if len(chunk) > room and not overflow:
                overflow.append(True)
                # Killing from another thread keeps this pipe draining, or the kill can stall.
                Thread(target=kill, daemon=True).start()

    readers = [Thread(target=drain, args=(process.stdout, "out"), daemon=True),
               Thread(target=drain, args=(process.stderr, "err"), daemon=True)]
    for reader in readers:
        reader.start()
    def send():
        try:
            process.stdin.write(payload)
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    # Include the transfer itself in the wall-clock limit.
    writer = Thread(target=send, daemon=True)
    writer.start()
    timed_out = False
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        if process.poll() is None or timed_out or overflow:
            kill()
            process.wait(timeout=10)
        writer.join(timeout=2)
        for reader in readers:
            reader.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
    out, err = (buffers[k].decode("utf-8", "replace") for k in ("out", "err"))
    if "ATHENA-SANDBOX-STARTED" not in err and not timed_out:
        raise SandboxUnavailable(f"Sandbox did not start. Check the Docker service and run: docker pull {image}")
    err = err.replace("ATHENA-SANDBOX-STARTED\n", "")
    # A result line without this run's one-time code was printed by the program, not the runner.
    verdict = re.search(rf"^ATHENA-RESULT {nonce} (\d+) (\d+) (\d+) (\d+)$", err, re.M)
    err = re.sub(r"\n?^ATHENA-RESULT .*$\n?", "", err, flags=re.M)
    output = out + ("\n" if out and err else "") + err
    if timed_out:
        output += f"\n[stopped: exceeded {seconds} seconds]"
    if overflow:
        output += "\n[stopped: output limit reached]"
    tests = int(verdict[1]) if verdict else 0
    passed = not timed_out and not overflow and process.returncode == 0
    if mode == "tests":
        passed = passed and tests > 0 and verdict[2] == "0" and verdict[4] == "0"
    return {"passed": passed, "exit": process.returncode, "output": output.strip(), "tests": tests, "doctests": int(verdict[3]) if verdict else 0}
