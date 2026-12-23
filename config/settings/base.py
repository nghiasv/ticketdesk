from pathlib import Path
from typing import Any

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.accounts",
    "apps.tickets",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    # Ticket và ExportJob đều có trường "status": đặt tên enum riêng cho Swagger
    "ENUM_NAME_OVERRIDES": {
        "TicketStatusEnum": "apps.tickets.models.Ticket.Status",
        "ExportStatusEnum": "apps.tickets.models.ExportJob.Status",
    },
}

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Phục vụ file static khi chạy bằng gunicorn (runserver tự làm việc này)
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Tệp do hệ thống tạo (báo cáo Excel). Không public: tải qua API có kiểm tra quyền
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "media/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SECRET_KEY = env("DJANGO_SECRET_KEY")
DATABASES = {"default": env.db("DATABASE_URL")}
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_REDIRECT_URL = "tickets:list"
LOGOUT_REDIRECT_URL = "login"

# Địa chỉ gốc để ghép link trong email (task chạy ngoài request nên không có request.host)
SITE_URL = env("SITE_URL")

# ---------------------------------------------------------------- Celery (tuần 8)
# Redis db 0 làm hàng đợi, db 1 làm cache: tách ra để xoá cache không mất task.
CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_TASK_TIME_LIMIT = 60
CELERY_BEAT_SCHEDULE = {
    # US14 / ADR-002: cập nhật cờ quá hạn SLA mỗi 15 phút
    "cap-nhat-qua-han-sla": {
        "task": "apps.tickets.tasks.update_sla_breaches",
        "schedule": crontab(minute="*/15"),
    },
    # Xoá tệp Excel đã quá 24 giờ, chạy đầu mỗi giờ
    "xoa-bao-cao-het-han": {
        "task": "apps.tickets.tasks.delete_expired_exports",
        "schedule": crontab(minute=0),
    },
}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": env("REDIS_CACHE_URL"),
    }
}

# ---------------------------------------------------------------- Email
# Django 6.1 dùng MAILERS thay cho EMAIL_BACKEND/EMAIL_HOST (đã deprecated).
# Mặc định in email ra console; dev.py chuyển sang Mailpit, test tự dùng locmem.
DEFAULT_FROM_EMAIL = "TicketDesk <no-reply@ticketdesk.local>"
MAILERS: dict[str, dict[str, Any]] = {
    "default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}
}
