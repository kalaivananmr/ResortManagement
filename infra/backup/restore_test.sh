#!/usr/bin/env bash
# Restore test (A19 "restore tested at least quarterly", B11.1, D-37 RTO 30 minutes).
# Restores the latest base backup plus all archived WAL into a separate, temporary PostgreSQL container,
# replays to the end of the archive, then compares it with the live database:
#   restore_minutes   = time from start to a database answering queries (RTO; must be <= 30)
#   data_loss_minutes = newest audit record in the live database minus newest restored one (RPO; must be <= 30)
# The result is recorded in resort_app.backup_runs and shown on System health. Nothing in the live database changes.
# Usage: infra/backup/restore_test.sh    (run from the repository root)
set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash on Windows: do not rewrite /backups/... into Windows paths
cd "$(dirname "$0")/../.."
NAME=lakshmi-restore-test
VOL=lakshmi-resort_dbbackups
IMAGE=postgres:16-alpine
DB="docker compose exec -T db"
START=$(date -u +%Y-%m-%dT%H:%M:%SZ); T0=$(date +%s)
# 1. close the current WAL segment so the most recent changes are in the archive
$DB psql -q -U resort_migrator -d resort -c "SELECT pg_switch_wal()" >/dev/null
sleep 3
LATEST=$($DB cat /backups/base/LATEST | tr -d '\r')
docker rm -f $NAME >/dev/null 2>&1 || true
# 2. restore: copy the base backup into a fresh data directory, replay the archived WAL, then promote
docker run -d --name $NAME -v $VOL:/backups:ro -e POSTGRES_PASSWORD=unused --entrypoint sh $IMAGE -c "
  set -e
  mkdir -p /var/lib/postgresql/data && cp -a /backups/base/$LATEST/. /var/lib/postgresql/data/
  rm -f /var/lib/postgresql/data/postmaster.pid
  touch /var/lib/postgresql/data/recovery.signal
  printf \"restore_command = 'cp /backups/wal/%%f %%p'\\narchive_mode = off\\n\" >> /var/lib/postgresql/data/postgresql.auto.conf
  chown -R postgres:postgres /var/lib/postgresql/data && chmod 700 /var/lib/postgresql/data
  exec su-exec postgres postgres -D /var/lib/postgresql/data" >/dev/null
ready=false
for i in $(seq 1 360); do
  if docker exec $NAME psql -U resort_migrator -d resort -tAc "SELECT NOT pg_is_in_recovery()" 2>/dev/null | grep -q t; then
    ready=true; break
  fi
  sleep 5
done
T1=$(date +%s)
RESTORE_MIN=$(awk "BEGIN {printf \"%.1f\", ($T1 - $T0) / 60}")
q() { docker exec $NAME psql -U resort_migrator -d resort -tAc "$1" | tr -d '\r'; }
live() { $DB psql -U resort_migrator -d resort -tAc "$1" | tr -d '\r'; }
if $ready; then
  R_BOOK=$(q "SELECT count(*) FROM resort_app.bookings"); L_BOOK=$(live "SELECT count(*) FROM resort_app.bookings")
  R_PAY=$(q "SELECT count(*) FROM resort_app.payments");  L_PAY=$(live "SELECT count(*) FROM resort_app.payments")
  R_LAST=$(q "SELECT extract(epoch FROM max(created_at)) FROM resort_app.audit_logs")
  L_LAST=$(live "SELECT extract(epoch FROM max(created_at)) FROM resort_app.audit_logs")
  LOSS_MIN=$(awk "BEGIN {printf \"%.1f\", ($L_LAST - $R_LAST) / 60}")
  OK=$(awk "BEGIN {print ($RESTORE_MIN <= 30 && $LOSS_MIN <= 30) ? \"true\" : \"false\"}")
else
  R_BOOK=0; L_BOOK=0; R_PAY=0; L_PAY=0; LOSS_MIN=-1; OK=false
fi
docker rm -f $NAME >/dev/null 2>&1 || true
END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
DETAILS="{\"base_backup\": \"$LATEST\", \"restore_minutes\": $RESTORE_MIN, \"data_loss_minutes\": $LOSS_MIN, \"bookings_restored\": $R_BOOK, \"bookings_live\": $L_BOOK, \"payments_restored\": $R_PAY, \"payments_live\": $L_PAY}"
$DB psql -q -U resort_migrator -d resort -c "INSERT INTO resort_app.backup_runs (kind, started_at, finished_at, succeeded, details) VALUES ('RESTORE_TEST', '$START', '$END', $OK, '$DETAILS')"
echo "restore test: succeeded=$OK $DETAILS"
