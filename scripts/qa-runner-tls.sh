#!/usr/bin/env bash
# Disposable loopback transport drill. No generated code or Docker involved.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=TestCA -keyout "$tmp/ca.key" -out "$tmp/ca.pem" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
for name in client server; do
  openssl req -newkey rsa:2048 -nodes -subj /CN=$name -out "$tmp/$name.csr" -keyout "$tmp/$name.key" 2>/dev/null
  printf 'subjectAltName=IP:127.0.0.1\nextendedKeyUsage=%sAuth\nauthorityKeyIdentifier=keyid,issuer\n' "$name" > "$tmp/$name.ext"
  openssl x509 -req -in "$tmp/$name.csr" -CA "$tmp/ca.pem" -CAkey "$tmp/ca.key" -CAcreateserial -days 1 -extfile "$tmp/$name.ext" -out "$tmp/$name.pem" 2>/dev/null
done
.venv/bin/python - "$tmp" <<'PY'
import os, ssl, socket, threading, sys, time, uvicorn, httpx
from unittest.mock import patch
from studio import remote_runner as runner
d = sys.argv[1]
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
