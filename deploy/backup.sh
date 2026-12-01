#!/usr/bin/env bash
# Cadangan harian database SQLite dan folder unggahan. Simpan 30 cadangan terakhir.
# Pasang di cron:  15 1 * * *  /opt/lms-mr/deploy/backup.sh
set -euo pipefail
APP=/opt/lms-mr
TUJUAN=/opt/lms-mr-backup
TGL=$(date +%Y%m%d-%H%M)
mkdir -p "$TUJUAN"
# .backup aman dipakai walau aplikasi sedang berjalan (tidak menyalin file yang setengah tertulis)
sqlite3 "$APP/instance/lms.sqlite3" ".backup '$TUJUAN/lms-$TGL.sqlite3'"
tar -czf "$TUJUAN/uploads-$TGL.tar.gz" -C "$APP/instance" uploads
gzip -f "$TUJUAN/lms-$TGL.sqlite3"
ls -1t "$TUJUAN"/lms-*.sqlite3.gz | tail -n +31 | xargs -r rm -f
ls -1t "$TUJUAN"/uploads-*.tar.gz | tail -n +31 | xargs -r rm -f
