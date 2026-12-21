"""View dùng chung cho vận hành (không thuộc nghiệp vụ ticket)."""

import logging

from django.core.cache import cache
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


@never_cache
@require_GET
def healthz(request: HttpRequest) -> JsonResponse:
    """Kiểm tra web còn nói chuyện được với PostgreSQL và Redis.

    Dùng cho healthcheck của Docker, script deploy và uptime monitor.
    Trả 200 khi mọi thứ ổn, 503 khi một thành phần lỗi. Không cần đăng nhập
    và không trả chi tiết lỗi ra ngoài (chi tiết nằm trong log).
    """
    checks: dict[str, str] = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:
        logger.exception("Healthcheck: không kết nối được database")
        checks["database"] = "error"
    try:
        cache.set("healthz", "ok", timeout=5)
        checks["cache"] = "ok" if cache.get("healthz") == "ok" else "error"
    except Exception:
        logger.exception("Healthcheck: không kết nối được cache (Redis)")
        checks["cache"] = "error"

    healthy = all(value == "ok" for value in checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "error", **checks},
        status=200 if healthy else 503,
    )
