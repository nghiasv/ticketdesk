"""Settings production: chạy trong Docker, ở máy local (docker compose up) và trên VPS."""

import sentry_sdk
from django.core.exceptions import ImproperlyConfigured

from .base import *
from .base import env

DEBUG = False
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

# docker/compose.env (được commit) có sẵn một khoá "insecure-..." để máy local chạy ngay.
# Không cho khoá đó chạy khi đã mở cho tên miền thật: phải đặt khoá riêng trong .env.docker
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
if SECRET_KEY.startswith("insecure-") and set(ALLOWED_HOSTS) - LOCAL_HOSTS:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY đang là khoá mẫu của docker/compose.env. "
        "Đặt khoá riêng trong .env.docker trước khi chạy với tên miền thật."
    )

# ---------------------------------------------------------------- HTTPS
# Nginx nhận HTTPS rồi chuyển request thường (HTTP) cho Gunicorn, kèm header
# X-Forwarded-Proto: https. Header này cho Django biết request gốc là HTTPS
# để tạo URL https:// và gửi cookie secure đúng. Chỉ an toàn khi Gunicorn không
# mở thẳng ra Internet (compose.prod.yaml chỉ mở cổng 8000 trên 127.0.0.1).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Trên VPS đặt USE_HTTPS=true. Máy local chạy http://localhost nên để mặc định
# false: nếu bật, cookie secure sẽ không được gửi qua http và không đăng nhập được.
USE_HTTPS = env.bool("USE_HTTPS", default=False)
if USE_HTTPS:
    SECURE_SSL_REDIRECT = True
    # healthcheck của Docker gọi thẳng http://localhost:8000 bên trong container
    SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Bắt đầu với 1 giờ; chạy ổn định rồi mới tăng (HSTS khó rút lại khi đã gửi)
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool(
        "SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False
    )

# Form gửi từ https://ten-mien phải được tin cậy, nếu không Django chặn vì CSRF
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# Không đăng ký HSTS preload (security.W021): preload gần như không gỡ được và
# áp cho mọi tên miền con. Không bật includeSubDomains mặc định (security.W005)
# vì tên miền dùng chung với dịch vụ khác. Hai cảnh báo này được chấp nhận có chủ ý.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# ---------------------------------------------------------------- Email
# Local: Mailpit (không cần đăng nhập). VPS: SMTP thật, đặt user/mật khẩu/TLS qua biến môi trường
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": env("EMAIL_HOST", default="mailpit"),
            "port": env.int("EMAIL_PORT", default=1025),
            "username": env("EMAIL_HOST_USER", default=""),
            "password": env("EMAIL_HOST_PASSWORD", default=""),
            "use_tls": env.bool("EMAIL_USE_TLS", default=False),
            "timeout": 10,
        },
    }
}
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=DEFAULT_FROM_EMAIL)

# ---------------------------------------------------------------- Static
# Nơi collectstatic gom file static lại để WhiteNoise phục vụ (chỉ cần trong container)
STATIC_ROOT = BASE_DIR / "staticfiles"

# Nén và gắn mã băm vào tên file static để trình duyệt cache lâu dài.
# Chỉ bật ở prod vì cần chạy collectstatic trước (test và dev không chạy bước này)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

# ---------------------------------------------------------------- Log
# Ghi log ra stdout để xem bằng `docker compose logs`; Docker tự giữ và xoay vòng log
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},  # không in từng câu SQL
    },
}

# ---------------------------------------------------------------- Sentry
# Chỉ bật khi có SENTRY_DSN (VPS). Local và CI không gửi lỗi đi đâu cả.
# Tích hợp Django và Celery được sentry-sdk tự bật khi phát hiện thư viện.
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=env("SENTRY_ENVIRONMENT", default="production"),
        release=env("APP_VERSION", default=None),
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.1),
        # sentry-sdk 3.x: không gửi thông tin người dùng (email, IP) và nội dung form
        # (có thể chứa mật khẩu, nội dung ticket) lên Sentry
        data_collection={"user_info": False, "http_bodies": []},
    )
