#!/bin/sh
# Piezario's backup and restore, in phases (NFR-024).
#
#   backup.sh dump       pg_dump into $WORK              (postgres image)
#   backup.sh upload     dump + file store to $REMOTE    (rclone image)
#   backup.sh download   a dump + the file store back    (rclone image)
#   backup.sh restore    pg_restore the downloaded dump  (postgres image)
#
# The dump is taken before the files are copied. Blobs are written before
# the rows that point at them, so every file the dump references is
# already on disk when the copy starts: a backup is always consistent,
# never a dump pointing at a blob the copy missed.
#
# The file store is content-addressed and a blob never changes once
# written, so `rclone copy --immutable` adds new blobs and touches
# nothing else: a damaged local store can never overwrite a good copy.
#
# Environment: REMOTE (rclone path, e.g. "piezario-crypt:dev"), WORK (a
# scratch folder), FILES (the file store), RCLONE_CONF (the config file,
# read-only), KEEP_DAYS, and for the postgres phases PGHOST, PGPORT,
# PGUSER, PGPASSWORD, PGDATABASE. `restore` reads DUMP: a dump name, or
# "latest".
set -eu

phase=${1:?phase: dump, upload, download or restore}

rclone_setup() {
  # rclone rewrites its config when an OAuth token refreshes; a Secret
  # is read-only, so work on a copy.
  cp "$RCLONE_CONF" /tmp/rclone.conf
  export RCLONE_CONFIG=/tmp/rclone.conf
  : "${REMOTE:?REMOTE is not set}"
}

case "$phase" in
dump)
  pg_dump --format=custom --no-owner --file="$WORK/piezario.dump"
  pg_restore --list "$WORK/piezario.dump" >/dev/null # readable, or fail now
  date -u +%Y%m%dT%H%M%SZ >"$WORK/stamp"
  echo "dumped $(wc -c <"$WORK/piezario.dump") bytes"
  ;;
upload)
  rclone_setup
  stamp=$(cat "$WORK/stamp")
  rclone copyto "$WORK/piezario.dump" "$REMOTE/db/piezario-$stamp.dump"
  rclone copy "$FILES" "$REMOTE/files" --immutable \
    --exclude "staging/**" --exclude "**/.incoming-*" --stats-one-line -v
  rclone delete "$REMOTE/db" --min-age "${KEEP_DAYS:-30}d"
  # The last thing written: its date is the date of the last good backup.
  echo "$stamp" | rclone rcat "$REMOTE/last-success"
  echo "backup $stamp complete"
  ;;
download)
  rclone_setup
  name=${DUMP:-latest}
  if [ "$name" = latest ]; then
    name=$(rclone lsf "$REMOTE/db" --include "piezario-*.dump" | sort | tail -n 1)
  fi
  [ -n "$name" ] || { echo "no dump found under $REMOTE/db" >&2; exit 1; }
  rclone copyto "$REMOTE/db/$name" "$WORK/piezario.dump"
  rclone copy "$REMOTE/files" "$FILES" --stats-one-line -v
  echo "$name" >"$WORK/stamp"
  echo "downloaded $name and the file store"
  ;;
restore)
  pg_restore --clean --if-exists --no-owner --single-transaction \
    --dbname="$PGDATABASE" "$WORK/piezario.dump"
  echo "restored $(cat "$WORK/stamp")"
  ;;
*)
  echo "unknown phase $phase" >&2
  exit 2
  ;;
esac
