# Source from a launcher after changing into the Athena directory.
# An explicit DSN always takes precedence over the private local cluster.
if [[ -z "${ATHENA_DATABASE_URL:-}" ]]; then
    if ! brew list --versions postgresql@17 >/dev/null; then
        brew install postgresql@17
    fi
    pg="$(brew --prefix postgresql@17)/bin"
    # The Homebrew pgvector bottle only supports selected PostgreSQL majors.
    # Build from the pinned upstream release if our PG17 files are missing.
    bash scripts/install-pgvector.sh "$pg/pg_config"
    base="$PWD/.athena-pg"
    mkdir -p -m 700 "$base"
    if [[ ! -f "$base/data/PG_VERSION" ]]; then
        "$pg/initdb" -D "$base/data" --encoding=UTF8 --locale=C -A trust
    fi
    if ! "$pg/pg_ctl" -D "$base/data" status >/dev/null; then
        "$pg/pg_ctl" -D "$base/data" -l "$base/server.log" -o "-k '$base' -c listen_addresses='' -p 55432" -w start
        trap '"$pg/pg_ctl" -D "$base/data" -m fast -w stop' EXIT
    fi
    export PGHOST="$base" PGPORT=55432
    export ATHENA_DATABASE_URL="dbname=postgres"
    if [[ -s "${ATHENA_STUDIO_DB:-.athena-studio.sqlite3}" || -s .athena.sqlite3 ]]; then
        .venv/bin/python -m studio.migrate
    fi
fi
