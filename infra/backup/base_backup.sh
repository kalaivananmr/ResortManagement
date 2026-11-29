#!/usr/bin/env bash
# Daily base backup (A19, B11.1, D-37). Together with the archived WAL (every <= 5 minutes) it allows a
# point-in-time restore with at most 30 minutes of data loss. Keeps the last 7 base backups and the WAL
# needed by the oldest one. Records the run in resort_app.backup_runs (shown on System health).
# Usage: infra/backup/base_backup.sh            (run from the repository root; schedule daily, e.g. 02:00)
set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash on Windows: do not rewrite /backups/... into Windows paths
cd "$(dirname "$0")/../.."
DB="docker compose exec -T db"
TS=$(date -u +%Y%m%dT%H%M%SZ)
START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
ok=true
if ! $DB sh -c "pg_basebackup -U resort_migrator -D /backups/base/$TS -Fp -Xs -c fast && echo $TS > /backups/base/LATEST"; then
  ok=false
fi
SIZE=$($DB sh -c "du -sm /backups/base/$TS 2>/dev/null | cut -f1" || echo 0)
# keep the last 7 base backups
$DB sh -c "ls -1d /backups/base/2* | sort | head -n -7 | xargs -r rm -rf"
# drop WAL older than the oldest kept backup (its start segment is in backup_label)
$DB sh -c 'OLDEST=$(ls -1d /backups/base/2* | sort | head -1); SEG=$(sed -n "s/^START WAL LOCATION: .* (file \([0-9A-F]*\))/\1/p" $OLDEST/backup_label); [ -n "$SEG" ] && pg_archivecleanup /backups/wal $SEG || true'
END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
$DB psql -q -U resort_migrator -d resort -c "INSERT INTO resort_app.backup_runs (kind, started_at, finished_at, succeeded, details) VALUES ('BASE_BACKUP', '$START', '$END', $ok, '{\"label\": \"$TS\", \"size_mb\": ${SIZE:-0}}')"
echo "base backup $TS: succeeded=$ok size=${SIZE:-0} MB"
$ok
