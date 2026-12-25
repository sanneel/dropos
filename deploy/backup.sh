#!/bin/sh
# One backup a day of the database and the photos. Old ones go only after a new one is complete.
set -u
umask 077
keep="${BACKUP_DAYS:-14}"
to="${BACKUP_DIR:-/backups}"
files="${FILES_DIR:-/data}"

backup() {
  name="$to/nore_$(date -u +%Y-%m-%d_%H%M)"
  pg_dump --format=custom --file="$name.dump.part" "$DATABASE_URL" &&
    tar -czf "$name.files.tar.gz.part" -C "$files" --exclude=./pg . &&
    mv "$name.dump.part" "$name.dump" &&
    mv "$name.files.tar.gz.part" "$name.files.tar.gz"
}

while true; do
  if backup; then
    find "$to" -name 'nore_*' -type f -mmin "+$((keep * 1440))" -delete
    echo "Backup saved: $name"
    wait_for=86400
  else
    rm -f "$to"/nore_*.part
    echo "Backup failed, next try in 15 minutes" >&2
    wait_for=900
  fi
  [ "${1:-}" = once ] && break
  sleep "$wait_for"
done
