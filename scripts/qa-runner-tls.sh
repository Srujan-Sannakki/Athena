#!/usr/bin/env bash
# Disposable loopback transport drill; --execute uses a real, preconfigured runsc daemon.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mode="${1:-}"
[[ -z "$mode" || "$mode" == --execute ]] && [[ $# -le 1 ]] || exit 2
if [[ "$mode" == --execute ]]; then
    : "${ATHENA_SANDBOX_IMAGE:?set a reviewed digest-pinned Python image}"
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=TestCA -keyout "$tmp/ca.key" -out "$tmp/ca.pem" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
for name in client server; do
  openssl req -newkey rsa:2048 -nodes -subj /CN=$name -out "$tmp/$name.csr" -keyout "$tmp/$name.key" 2>/dev/null
  printf 'subjectAltName=IP:127.0.0.1\nextendedKeyUsage=%sAuth\nauthorityKeyIdentifier=keyid,issuer\n' "$name" > "$tmp/$name.ext"
  openssl x509 -req -in "$tmp/$name.csr" -CA "$tmp/ca.pem" -CAkey "$tmp/ca.key" -CAcreateserial -days 1 -extfile "$tmp/$name.ext" -out "$tmp/$name.pem" 2>/dev/null
done
.venv/bin/python - "$tmp" "$mode" <<'PY'
import os, ssl, socket, subprocess, threading, sys, time, uvicorn, httpx
from unittest.mock import patch
from studio import remote_runner as runner
d, mode = sys.argv[1:]
if mode == "--execute":
    env = {**os.environ, "ATHENA_SANDBOX":"docker", "ATHENA_SANDBOX_RUNTIME":"runsc",
           "ATHENA_SANDBOX_SECONDS":"30", "ATHENA_PRODUCTION":"0", "ATHENA_RUNNER_BIND":"127.0.0.1",
           "ATHENA_RUNNER_CA":d+"/ca.pem", "ATHENA_RUNNER_CERT":d+"/server.pem",
           "ATHENA_RUNNER_KEY":d+"/server.key"}
    client = {**os.environ, "ATHENA_SANDBOX":"remote", "ATHENA_OFFLINE":"0",
              "ATHENA_RUNNER_URL":"https://127.0.0.1:8443/execute", "ATHENA_RUNNER_CA":d+"/ca.pem",
              "ATHENA_RUNNER_CERT":d+"/client.pem", "ATHENA_RUNNER_KEY":d+"/client.key"}
    # Prove the exact isolated Docker command can start before testing TLS.
    subprocess.run([sys.executable,"-m","scripts.qa_runner","--local-preflight"],env=env,check=True)
    # Refuse to use an existing listener.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1",8443))
    with subprocess.Popen([sys.executable,"-m","studio.remote_runner"],env=env) as worker:
        try:
            for _ in range(100):
                if worker.poll() is not None:
                    raise RuntimeError("Worker exited")
                try:
                    with socket.create_connection(("127.0.0.1",8443), timeout=.2):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError("Worker unavailable")
            try:
                httpx.post(client["ATHENA_RUNNER_URL"],json={},verify=ssl.create_default_context(cafile=d+"/ca.pem"),
                           trust_env=False,timeout=2)
                raise AssertionError("Anonymous request accepted")
            except httpx.TransportError:
                pass
            context = ssl.create_default_context(cafile=client["ATHENA_RUNNER_CA"])
            context.load_cert_chain(client["ATHENA_RUNNER_CERT"], client["ATHENA_RUNNER_KEY"])
            response = httpx.post(client["ATHENA_RUNNER_URL"],
                                  json=dict(files={"solution.py":"print('tls-ok')"},mode="script",doctests=False),
                                  verify=context,trust_env=False,timeout=55)
            print(f"Authenticated synthetic execution HTTP {response.status_code}", flush=True)
            response.raise_for_status()
            result = response.json()
            if not result["passed"] or result["output"] != "tls-ok":
                raise AssertionError("Authenticated synthetic execution failed")
            subprocess.run([sys.executable,"-m","scripts.qa_runner","--isolation"],env=client,check=True)
        finally:
            worker.terminate()
            try:
                worker.wait(timeout=15)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
    sys.exit(0)
os.environ.update(ATHENA_RUNNER_CA=d+'/ca.pem', ATHENA_RUNNER_KEY=d+'/client.key', ATHENA_RUNNER_CERT=d+'/client.pem',
                  ATHENA_SANDBOX='docker', ATHENA_SANDBOX_RUNTIME='runsc', ATHENA_SANDBOX_IMAGE='python@sha256:'+'a'*64,
                  ATHENA_PRODUCTION='0', ATHENA_SANDBOX_SECONDS='30')
sock = socket.socket()
sock.bind(('127.0.0.1',0))
url = f'https://127.0.0.1:{sock.getsockname()[1]}/execute'
os.environ['ATHENA_RUNNER_URL'] = url
server = uvicorn.Server(uvicorn.Config(runner.app, ssl_cert_reqs=ssl.CERT_REQUIRED, ssl_ca_certs=d+'/ca.pem',
                        ssl_certfile=d+'/server.pem', ssl_keyfile=d+'/server.key', log_level='error', ws='none', proxy_headers=False))
thread = threading.Thread(target=server.run, kwargs={'sockets':[sock]}, daemon=True)
thread.start()
try:
    for i in range(100):
        if server.started:
            break
        time.sleep(.02)
    if not server.started:
        raise RuntimeError("Loopback listener unavailable")
    with patch.object(runner.sandbox,'run',return_value=dict(passed=True,exit=0,tests=0,doctests=0,output='ok')) as call:
        try:
            httpx.post(url,json={},verify=ssl.create_default_context(cafile=d+'/ca.pem'),trust_env=False,timeout=2)
            raise AssertionError('unexpected anonymous response')
        except httpx.TransportError:
            pass
        if not runner.execute({'solution.py':'pass'},'script',False)['passed'] or call.call_count != 1:
            raise AssertionError("Client request failed")
        print('Mutual TLS loopback passed with mocked execution')
finally:
    server.should_exit = True
    thread.join(3)
PY
