"""Settings khi chạy bằng Docker (docker compose up)."""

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

# Gửi email qua SMTP; host và cổng lấy từ biến môi trường (trong compose là mailpit)
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": env("EMAIL_HOST", default="mailpit"),
            "port": env.int("EMAIL_PORT", default=1025),
        },
    }
}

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
