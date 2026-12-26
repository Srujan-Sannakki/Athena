#!/bin/bash
# Build the extension against the exact PostgreSQL installation Athena uses.
set -euo pipefail
pg_config="${1:?Pass the PostgreSQL 17 pg_config path}"
version="v1.0.0"
sharedir="$("$pg_config" --sharedir)"
pkglibdir="$("$pg_config" --pkglibdir)"

installed() {
    [[ -f "$sharedir/extension/vector.control" ]] &&
        [[ -f "$pkglibdir/vector.dylib" || -f "$pkglibdir/vector.so" ]]
}

if installed; then
    exit 0
fi
# Homebrew's pgvector bottle may target newer PostgreSQL majors. Never copy
# their compiled libraries or upgrade/move an existing PostgreSQL cluster.
if [[ ! -f "$("$pg_config" --includedir-server)/postgres.h" ||
      ! -f "$("$pg_config" --pgxs)" ]]; then
    echo "Missing PostgreSQL development files for $("$pg_config" --version)." >&2
    exit 1
fi

echo "Building pgvector $version for $("$pg_config" --version) (one-time setup)."
echo "This keeps your existing database and PostgreSQL version unchanged."
build="$(mktemp -d "${TMPDIR:-/tmp}/athena-pgvector.XXXXXXXX")"
trap 'rm -rf -- "$build"' EXIT
git clone --depth 1 --branch "$version" https://github.com/pgvector/pgvector.git "$build/pgvector"
# Limit parallel compilation on laptops; PG_CONFIG selects the correct ABI.
make -C "$build/pgvector" -j2 PG_CONFIG="$pg_config"
make -C "$build/pgvector" PG_CONFIG="$pg_config" install

if ! installed; then
    echo "pgvector installation did not produce the expected files for $("$pg_config" --version)." >&2
    exit 1
fi
echo "pgvector installed for $("$pg_config" --version)."
