#!/usr/bin/env bash
# Deploy một phiên bản image lên VPS.
#   scripts/deploy.sh sha-1a2b3c4     # tag theo commit (GitHub Actions gọi kiểu này)
#   scripts/deploy.sh 0.11.0          # tag theo phiên bản
# Rollback = deploy lại tag cũ: scripts/rollback.sh
#
# Thứ tự: tải image -> backup DB -> migrate -> khởi động lại -> kiểm tra /healthz/.
# Kiểm tra thất bại thì tự quay về image trước đó (database giữ nguyên, xem runbook).
TAG="${1:?Cần tag image, ví dụ: scripts/deploy.sh sha-1a2b3c4}"
export IMAGE_TAG="$TAG"
# shellcheck source=scripts/_compose.sh
source "$(dirname "$0")/_compose.sh"

PREVIOUS="$(cat .deployed_tag 2>/dev/null || true)"
DOMAIN="$(grep -E '^ALLOWED_HOSTS=' .env.prod | cut -d= -f2 | cut -d, -f1)"
log "Deploy $TAG (đang chạy: ${PREVIOUS:-chưa có})"

log "1/5 Tải image ghcr.io/nghiasv/ticketdesk:$TAG"
compose pull --quiet web worker beat db redis

log "2/5 Khởi động database, backup trước khi migrate"
compose up -d --wait db redis
scripts/backup.sh

log "3/5 Chạy migration"
compose run --rm --no-deps web python manage.py migrate --noinput

log "4/5 Khởi động lại web, worker, beat"
compose up -d --remove-orphans --wait --wait-timeout 120

log "5/5 Kiểm tra https://$DOMAIN/healthz/"
healthy=false
for _ in 1 2 3 4 5 6; do
    if curl -fsS --max-time 5 "https://$DOMAIN/healthz/"; then healthy=true; break; fi
    sleep 5
done
echo

if [[ "$healthy" != true ]]; then
    log "Health check FAIL với $TAG"
    if [[ -n "$PREVIOUS" && "$PREVIOUS" != "$TAG" ]]; then
        log "Quay về image $PREVIOUS"
        IMAGE_TAG="$PREVIOUS" compose up -d --remove-orphans --wait --wait-timeout 120
    fi
    exit 1
fi

if [[ "$PREVIOUS" != "$TAG" ]]; then echo "$PREVIOUS" > .previous_tag; fi
echo "$TAG" > .deployed_tag
log "Deploy xong $TAG"
compose ps
