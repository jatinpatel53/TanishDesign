#!/bin/sh
# Runs inside the backup container. Once a day after BACKUP_HOUR_UTC (default 21:00 UTC,
# which is 02:30 IST), dump the database and archive uploaded files.
# Run once now:  docker compose -f docker-compose.selfhost.yml exec backup sh /backup.sh once
set -eu

run_backup() {
  stamp=$(date -u +%Y%m%d-%H%M)
  tmp="/backups/.tmp-$stamp"
  mkdir -p "$tmp"
  pg_dump --format=custom --no-owner --file="$tmp/db-$stamp.dump"
  tar -czf "$tmp/files-$stamp.tar.gz" -C /data/files .
  mv "$tmp/db-$stamp.dump" "$tmp/files-$stamp.tar.gz" /backups/
  rmdir "$tmp"
  find /backups -maxdepth 1 -type f \( -name 'db-*.dump' -o -name 'files-*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete
  echo "backup $stamp done: $(ls -1 /backups | wc -l) files in the backup folder"
}

if [ "${1:-}" = "once" ]; then
  run_backup
  exit 0
fi

last=""
while true; do
  today=$(date -u +%Y%m%d)
  hour=$(date -u +%H)
  if [ "$hour" -ge "$BACKUP_HOUR_UTC" ] && [ "$last" != "$today" ]; then
    run_backup || echo "backup FAILED"
    last="$today"
  fi
  sleep 300
done
