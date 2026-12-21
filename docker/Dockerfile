# 1. Image gốc: Python 3.12 bản gọn
FROM python:3.12-slim

# 2. Lấy sẵn file chạy uv từ image chính thức, khỏi phải pip install uv
#    (đổi số phiên bản cho khớp `uv --version` trên máy bạn)
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /bin/

# 3. Biến môi trường
ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod
#   PYTHONUNBUFFERED: log in ra ngay, không bị giữ lại trong bộ đệm
#   PATH: gọi thẳng `gunicorn`, `celery` không cần `uv run`
#   DJANGO_SETTINGS_MODULE: image luôn chạy settings prod (không có debug toolbar)

WORKDIR /app

# Tạo user sớm, chỉ cấp quyền ghi cho 2 thư mục cần ghi
RUN useradd --create-home app \
 && mkdir -p /app/media /app/staticfiles \
 && chown app /app/media /app/staticfiles

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev

USER app

EXPOSE 8000

# 7. Lệnh mặc định khi chạy container (worker/beat sẽ ghi đè trong compose)
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
