# Dockerfile nhiều stage cho TicketDesk
#   builder: có uv, cài thư viện vào /app/.venv
#   runtime: chỉ chép .venv đã cài và code; không có uv, không có công cụ build
# Build: docker build -f docker/Dockerfile -t ticketdesk .

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1
WORKDIR /app


FROM base AS builder
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
# UV_PYTHON_DOWNLOADS=never: dùng Python của image gốc, không tải Python riêng,
# để .venv chép sang stage runtime (cùng image gốc) vẫn chạy được
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Cài thư viện trước, chỉ cần 2 file khai báo -> sửa code không phải cài lại (cache)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# Rồi mới chép code và cài nốt chính dự án
COPY . .
RUN uv sync --frozen --no-dev


FROM base AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod
#   PATH: gọi thẳng `gunicorn`, `celery`, `python` của .venv
#   DJANGO_SETTINGS_MODULE: image luôn chạy settings prod (không có debug toolbar)

RUN useradd --create-home app
COPY --from=builder /app/.venv /app/.venv
COPY . .

# Gom file static ngay lúc build để container khởi động nhanh.
# collectstatic không kết nối database hay Redis, các giá trị dưới chỉ để settings nạp được.
RUN DJANGO_SECRET_KEY=build-only \
    DATABASE_URL=sqlite:////tmp/build.db \
    SITE_URL=http://localhost \
    CELERY_BROKER_URL=memory:// \
    REDIS_CACHE_URL=redis://localhost:6379/1 \
    python manage.py collectstatic --noinput \
 && mkdir -p /app/media \
 && chown app /app/media
# Chỉ media/ (file Excel xuất ra) cần quyền ghi; code và .venv chỉ cần đọc

USER app
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
