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
compose=(docker compose --env-file "${ATHENA_BACKUP_ENV_FILE:-production.env}" -f compose.yml)
recipient="${ATHENA_BACKUP_AGE_RECIPIENT:-}"
if [[ -n "$recipient" ]]; then
    command -v age >/dev/null || { echo "Install age before enabling encrypted backups." >&2; exit 2; }
    [[ "$recipient" =~ ^age1[0-9a-z]+$ ]] || { echo "Use an age public recipient." >&2; exit 2; }
fi
scratch="$(mktemp -d "${TMPDIR:-/tmp}/athena-backup.XXXXXXXX")"
archive="$scratch/backup.dump"
published=""
trap 'rm -rf -- "$scratch"; if [[ -n "$published" ]]; then rm -f -- "$published"; fi' EXIT
# Keep plaintext on local private scratch, never on the offsite destination.
"${compose[@]}" exec -T db pg_dump -U postgres -d athena --format=custom --no-owner --no-privileges > "$archive"
[[ -s "$archive" ]] || { echo "Database dump is empty." >&2; exit 1; }
"${compose[@]}" exec -T db pg_restore --list < "$archive" >/dev/null
published="$(mktemp "$dest/.athena-$(date -u +%Y%m%dT%H%M%SZ).XXXXXX")"
final="$dest/${published##*/.}.dump"
if [[ -n "$recipient" ]]; then
    age -r "$recipient" "$archive" > "$published"
    final="$final.age"
else
    cat "$archive" > "$published"
fi
[[ -s "$published" ]] || exit 1
chmod 600 "$published"
mv -- "$published" "$final"
published=""
if command -v sha256sum >/dev/null 2>&1; then
    (cd "$dest"; sha256sum "${final##*/}" > "${final##*/}.sha256")
else
    (cd "$dest"; shasum -a 256 "${final##*/}" > "${final##*/}.sha256")
fi
echo "Verified archive listing and checksum: $final"
if [[ -n "$recipient" ]]; then
    echo "Encrypted archive published. Rehearse decryption and restoration with the offline identity."
else
    echo "Plaintext backup. Keep local and encrypt before copying off-host."
fi
