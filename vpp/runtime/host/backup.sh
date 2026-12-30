#!/bin/sh
# Backups of the database. Fixed code that ships with the V++ compiler.
#   backup.sh          makes one every so often, for as long as it runs
#   backup.sh now      makes one now
#   backup.sh restore <file>   puts one back
set -eu
umask 077
keep=@@KEEP@@
gap=@@GAP@@

# Writes to a .part first and reads it back, so a file called .dump is always whole. mv -n never replaces a file.
save() {
  made="/backups/$1$(date -u +%Y-%m-%d-%H%M%S)"
  while [ -e "$made.dump" ] || [ -e "$made.part" ]; do  # never write over another backup
    sleep 1
    made="/backups/$1$(date -u +%Y-%m-%d-%H%M%S)"
  done
  pg_dump --format=custom --file="$made.part" && pg_restore --list "$made.part" > /dev/null && mv -n "$made.part" "$made.dump" || { rm -f "$made.part"; echo "error: the backup failed" >&2; return 1; }
  echo "saved $(basename "$made.dump"), $(du -h "$made.dump" | cut -f1)"
}

# Keeps the newest $2 files whose names start with $1.
trim() {
  find /backups -maxdepth 1 -name "$1*.dump" | sort -r | tail -n "+$(($2 + 1))" | while read -r old; do rm -f "$old"; done
}

case "${1:-}" in
now)
  save before-
  trim before- 5
  ;;
restore)
  file="/backups/$(basename "${2:?name a file in the backups folder}")"
  pg_restore --list "$file" > /dev/null
  save before-
  # The backup goes into a new database first. The old one is only replaced when that worked.
  psql -d postgres -qc 'DROP DATABASE IF EXISTS app_new WITH (FORCE)' -c 'CREATE DATABASE app_new'
  pg_restore --exit-on-error --no-owner --dbname=app_new "$file"
  psql -d postgres -v ON_ERROR_STOP=1 -qc 'DROP DATABASE IF EXISTS app_old WITH (FORCE)' -c 'ALTER DATABASE app ALLOW_CONNECTIONS false' \
    -c "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = 'app'" \
    -c 'ALTER DATABASE app RENAME TO app_old' -c 'ALTER DATABASE app_new RENAME TO app' -c 'DROP DATABASE app_old' > /dev/null
  echo "restored $(basename "$file")"
  ;;
"")
  trap 'exit 0' TERM INT
  while :; do
    pause=60
    newest=$(find /backups -maxdepth 1 -name '2*.dump' -printf '%T@\n' | sort -n | tail -n 1 | cut -d. -f1)
    if [ $(($(date +%s) - ${newest:-0})) -ge "$gap" ]; then
      # A new database without tables is not worth the first backup.
      if [ "$(psql -Atc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'" 2> /dev/null || echo 0)" = 0 ]; then pause=10
      elif save ""; then trim 2 "$keep"; else pause=10; fi
    fi
    sleep "$pause" &
    wait $!
  done
  ;;
*)
  echo "usage: backup.sh [now | restore <file>]" >&2
  exit 2
  ;;
esac
