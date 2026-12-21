# shellcheck shell=bash
# Dùng chung cho các script vận hành (source, không chạy trực tiếp).
#   TD_ENV=prod  (mặc định): VPS, deploy/compose.prod.yaml + .env.prod, image theo tag
#   TD_ENV=local           : máy local, compose.yaml (dùng để diễn tập backup/khôi phục)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

log() { echo "[$(date '+%F %T')] $*"; }

if [[ "${TD_ENV:-prod}" == "local" ]]; then
    compose() { docker compose "$@"; }
else
    [[ -f .env.prod ]] || { echo "Thiếu .env.prod (mẫu: deploy/env.prod.example)" >&2; exit 1; }
    # Tag image: tham số của deploy.sh, nếu không có thì lấy tag đang chạy
    export IMAGE_TAG="${IMAGE_TAG:-$(cat .deployed_tag 2>/dev/null || true)}"
    compose() { docker compose -f deploy/compose.prod.yaml --env-file .env.prod "$@"; }
fi
