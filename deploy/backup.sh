#!/usr/bin/env bash
# Create a private PostgreSQL logical backup. This never modifies the database.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [[ $# != 1 ]]; then
    echo "Usage: bash deploy/backup.sh /absolute/path/to/private-backup-directory" >&2
    exit 2
fi
dest="$1"
[[ "$dest" = /* ]] || { echo "Use an absolute backup directory." >&2; exit 2; }
mkdir -p -- "$dest"
cd "$dest"
[[ -O . && ! -L "$dest" ]] || { echo "Backup directory must be owned by the operator and not a symlink." >&2; exit 2; }
chmod 700 .
dest="$PWD"
cd - >/dev/null
compose=(docker compose --env-file production.env -f compose.yml)
archive="$(mktemp "$dest/athena-$(date -u +%Y%m%dT%H%M%SZ).XXXXXX")"
trap 'rm -f -- "$archive"' EXIT
"${compose[@]}" exec -T db pg_dump -U postgres -d athena --format=custom --no-owner --no-privileges > "$archive"
[[ -s "$archive" ]] || { echo "Database dump is empty." >&2; exit 1; }
# Verify the archive can be read before publishing; archive listing is not a restore test.
"${compose[@]}" exec -T db pg_restore --list < "$archive" >/dev/null
final="$archive.dump"
mv -- "$archive" "$final"
trap - EXIT
chmod 600 "$final"
if command -v sha256sum >/dev/null 2>&1; then
    (cd "$dest"; sha256sum "${final##*/}" > "${final##*/}.sha256")
else
    (cd "$dest"; shasum -a 256 "${final##*/}" > "${final##*/}.sha256")
fi
echo "Verified archive listing and checksum: $final"
echo "Backups may contain private data. Encrypt before copying off-host and rehearse a staging restore."
