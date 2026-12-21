#!/usr/bin/env bash
# Quay về phiên bản deploy trước đó (hoặc một tag chỉ định): scripts/rollback.sh [tag]
# Chỉ đổi image. Nếu bản mới đã chạy migration không tương thích ngược, xem runbook mục Rollback.
set -euo pipefail
cd "$(dirname "$0")/.."
TARGET="${1:-$(cat .previous_tag 2>/dev/null || true)}"
[[ -n "$TARGET" ]] || { echo "Không có tag trước đó trong .previous_tag, hãy truyền tag: scripts/rollback.sh sha-xxxxxxx" >&2; exit 1; }
echo "Rollback từ $(cat .deployed_tag 2>/dev/null || echo '?') về $TARGET"
exec scripts/deploy.sh "$TARGET"
