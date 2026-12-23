#!/usr/bin/env bash
# Khôi phục database từ file backup. GHI ĐÈ toàn bộ dữ liệu hiện tại.
# Nếu cạnh file .dump có file .media.tar.gz cùng tên thì khôi phục luôn tệp đính kèm.
#   scripts/restore.sh /srv/backup/ticketdesk/ticketdesk_2026-12-21_020000.dump
#   TD_ENV=local scripts/restore.sh backups/ticketdesk_....dump     # diễn tập ở máy local
# Đặt YES=1 để bỏ qua câu hỏi xác nhận (chỉ dùng khi diễn tập tự động).
FILE="$(realpath "${1:?Cần đường dẫn file .dump}")"   # đổi sang đường dẫn tuyệt đối trước khi cd
# shellcheck source=scripts/_compose.sh
source "$(dirname "$0")/_compose.sh"
[[ -f "$FILE" ]] || { echo "Không thấy file $FILE" >&2; exit 1; }
MEDIA="${FILE%.dump}.media.tar.gz"

if [[ "${YES:-}" != 1 ]]; then
    read -r -p "Ghi đè database bằng $FILE? Gõ 'khoi phuc' để tiếp tục: " answer
    [[ "$answer" == "khoi phuc" ]] || { echo "Huỷ."; exit 1; }
fi

start=$(date +%s)
log "Dừng web, worker, beat để không ai ghi vào database trong lúc khôi phục"
compose stop web worker beat

log "Khôi phục từ $FILE"
compose exec -T db pg_restore -U ticketdesk -d ticketdesk --clean --if-exists --no-owner < "$FILE"

if [[ -f "$MEDIA" ]]; then
    log "Khôi phục tệp đính kèm từ $MEDIA"
    # web đang dừng nên chạy container tạm, dùng chung volume media
    compose run --rm --no-deps -T web sh -c 'rm -rf /app/media/attachments && tar -xzf - -C /app/media' < "$MEDIA"
else
    log "Không có $MEDIA: giữ nguyên tệp đính kèm hiện tại"
fi

log "Khởi động lại"
compose up -d --wait web worker beat
log "Khôi phục xong sau $(( $(date +%s) - start )) giây"
