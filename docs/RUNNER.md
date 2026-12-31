# Private Python runner

Studio's default deployment disables execution. The optional overlay sends generated Python to
a dedicated Linux worker over mutually authenticated HTTPS after the user approves that destination.
The worker receives source, tests, mode and a doctest flag. Generated code may contain user data.
Keep the worker inside your trust boundary. Treat all program output and test claims as untrusted.

## Worker

Use a dedicated disposable VM, separate from the app and database. Allow inbound TCP 8443 only
from the Studio host over a private network. Deny access to metadata, production credentials,
backups, application services and the database. Use a dedicated Docker daemon on this worker.
Access to its socket grants powerful host privileges. Never share it with the Studio app or a job.
Install [gVisor runsc for Docker](https://gvisor.dev/docs/user_guide/quick_start/docker/)
and verify the runtime. Scan the exact Python image with Trivy, review all outstanding findings,
then pre-pull by digest. Use the same revision of Athena on both hosts.

Use a dedicated CA for this installation. Issue a server certificate with the worker DNS name
in its SAN and serverAuth usage. Issue a separate clientAuth certificate only for Studio.
The worker trusts any valid client certificate from its configured CA. Keep signing keys offline.
Keep credentials outside this checkout. Install Python 3.12 and the project requirements in a
virtual environment. Supply these settings through a restricted service environment on the worker.

```sh
ATHENA_SANDBOX=docker
ATHENA_SANDBOX_RUNTIME=runsc
ATHENA_SANDBOX_SECONDS=30
ATHENA_SANDBOX_IMAGE=python@sha256:<reviewed digest>
ATHENA_RUNNER_BIND=<worker private IP>
ATHENA_RUNNER_CA=/etc/athena/client-ca.pem
ATHENA_RUNNER_CERT=/etc/athena/server.pem
ATHENA_RUNNER_KEY=/etc/athena/server.key
```

Run `.venv/bin/python -m studio.remote_runner` under a service manager with one process,
a dedicated account and restart on failure. Do not launch the ASGI app separately or terminate
TLS upstream. The module entry point enforces client certificates. Do not set ATHENA_PRODUCTION
on this dedicated worker. It disables direct Docker execution in Studio. One job can run at a time.
Concurrent requests may receive 429. Monitor capacity, failed jobs and orphaned containers.
Rotate client and server certificates before expiry. Keep the kernel, runsc and image patched.

## Studio

Set ATHENA_RUNNER_URL to https://runner.internal:8443/execute using your private DNS name.
Set ATHENA_RUNNER_CLIENT_DIR to a dedicated absolute directory containing only ca.pem (server CA),
client.pem and client.key, readable by the app user. Supply both settings in deploy/production.env.
Validate the configuration before using it.

```sh
docker compose --env-file deploy/production.env -f deploy/compose.yml -f deploy/runner-client.yml config --quiet
```

From a trusted staging client with the same URL and exported ATHENA_SANDBOX=remote,
ATHENA_RUNNER_CA, ATHENA_RUNNER_CERT and ATHENA_RUNNER_KEY pointing to the client files,
run `.venv/bin/python -m scripts.qa_runner`. Check that missing or untrusted client certificates
cannot connect. Confirm network isolation, read-only filesystem, runtime selection, timeouts,
resource limits and cleanup on the actual worker. Repeat after upgrades. Use the same two
Compose files with up -d --build on staging and approve a synthetic Python run.
Remove the overlay and recreate the app to disable remote execution.

Run `bash scripts/qa-runner-tls.sh` with OpenSSL 3 for the local transport drill.
It generates temporary certificates, rejects an anonymous client, accepts the application
client and mocks the Docker call. It does not exercise runsc. The deployment host must
still pass the separate runner smoke test and isolation checks.

When the private runner is busy (429), temporarily unavailable or unreachable,
Studio retains the already-approved run and retries only the sandbox task
after 5, 15 and 30 seconds. It does not repeat the developer/tester model
calls. Retries respect the run's time budget, pause/cancel state, approval and
original runner destination; the scheduler waits without occupying an agent
slot. A permanent request/protocol failure or four unsuccessful attempts
requires human review. An interrupted response can result in duplicate
isolated execution, but the runner has no network or host file access.


The hosted `--execute` drill first checks the installed runsc Docker
runtime using the exact sandbox flags and a synthetic payload. It reports
bounded startup diagnostics on failure, then checks anonymous TLS rejection,
authenticated execution and the existing positive/negative isolation tests.
No host or runc fallback is allowed. Run the real drill on the dedicated
Linux worker; a passing mocked transport drill is not evidence of isolation.
