from .base import *

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # test chạy nhanh
CELERY_TASK_ALWAYS_EAGER = True
# JWT ký bằng HMAC-SHA256, khoá dưới 32 byte bị PyJWT cảnh báo. Chỉ dùng cho test.
SECRET_KEY = "test-only-secret-key-not-for-production-0123456789"
# Không đặt EMAIL_BACKEND: Django 6.1 đã deprecate setting này, và khi chạy test
# Django tự dùng backend locmem (mail.outbox), không gửi mail thật.
CELERY_TASK_EAGER_PROPAGATES = True  # task lỗi thì test thấy lỗi ngay
# Cache trong bộ nhớ: test không cần Redis và không dính dữ liệu của dev
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
