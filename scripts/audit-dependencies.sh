#!/usr/bin/env bash
# Isolated scanner tooling; never install scanner packages into the runtime environment.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
[[ -x .venv/bin/python ]] || { echo 'Create the application virtual environment first.' >&2; exit 2; }
mkdir -p .athena-qa
scanner="$PWD/.athena-qa/dependency-scanner"
.venv/bin/python -m venv "$scanner"
"$scanner/bin/python" -m pip install --no-cache-dir --disable-pip-version-check pip-audit bandit
site="$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
report="$PWD/.athena-qa/dependency-audit-$(date +%Y%m%d-%H%M%S).json"
status=0
"$scanner/bin/python" -m pip_audit --cache-dir "$PWD/.athena-qa/pip-audit-cache" --path "$site" --strict --format json --output "$report" || status=$?
echo "Dependency audit status: $status; report: $report"
static="$PWD/.athena-qa/static-audit-$(date +%Y%m%d-%H%M%S).json"
"$scanner/bin/python" -m bandit -r studio core backend.py web_app.py runs.py athena.py -ll -ii --exit-zero -f json -o "$static" || status=1
"$scanner/bin/python" -m bandit -r studio core backend.py web_app.py runs.py athena.py -ll -iii -q || status=1
"$scanner/bin/python" -m bandit -r studio core backend.py web_app.py runs.py athena.py -lll -q || status=1
echo "Static findings report: $static (review each finding in context)"
exit "$status"
