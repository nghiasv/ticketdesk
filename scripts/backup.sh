#!/usr/bin/env bash
# Backup PostgreSQL ra file .dump (định dạng custom của pg_dump, nén sẵn).
# Cron trên VPS, 2 giờ sáng mỗi ngày (crontab -e của user deploy):
#   0 2 * * * /srv/ticketdesk/scripts/backup.sh >> /srv/backup/ticketdesk/backup.log 2>&1
# Biến tuỳ chọn:
#   BACKUP_DIR    nơi lưu (mặc định /srv/backup/ticketdesk; local: ./backups)
#   KEEP_DAYS     số ngày giữ lại (mặc định 14)
#   BACKUP_REMOTE đích rsync ngoài VPS, ví dụ backup@nas:/data/ticketdesk/
# Không backup media: chỉ có file Excel tạm, tự xoá sau 24 giờ và tạo lại được.
# shellcheck source=scripts/_compose.sh
source "$(dirname "$0")/_compose.sh"

if [[ "${TD_ENV:-prod}" == "local" ]]; then DEFAULT_DIR="./backups"; else DEFAULT_DIR="/srv/backup/ticketdesk"; fi
BACKUP_DIR="${BACKUP_DIR:-$DEFAULT_DIR}"
KEEP_DAYS="${KEEP_DAYS:-14}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"   # file dump chứa toàn bộ dữ liệu người dùng

FILE="$BACKUP_DIR/ticketdesk_$(date +%F_%H%M%S).dump"
log "Backup database -> $FILE"
compose exec -T db pg_dump -U ticketdesk -Fc ticketdesk > "$FILE.tmp"

# File phải đọc lại được thì mới tính là backup (tránh giữ file rỗng/hỏng)
compose exec -T db pg_restore --list < "$FILE.tmp" > /dev/null
mv "$FILE.tmp" "$FILE"
log "Xong: $(du -h "$FILE" | cut -f1)"

find "$BACKUP_DIR" -name 'ticketdesk_*.dump' -mtime +"$KEEP_DAYS" -print -delete

if [[ -n "${BACKUP_REMOTE:-}" ]]; then
    log "Chép ra ngoài VPS: $BACKUP_REMOTE"
    rsync -a "$FILE" "$BACKUP_REMOTE"
fi
