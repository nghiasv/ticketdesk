# TicketDesk

[![CI](https://github.com/nghiasv/ticketdesk/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/nghiasv/ticketdesk/actions/workflows/ci.yml)

Hệ thống tiếp nhận và xử lý yêu cầu hỗ trợ nội bộ: khách hàng tạo ticket, quản lý phân công,
nhân viên hỗ trợ nhận và xử lý, có hạn xử lý (SLA) theo mức ưu tiên, email thông báo và xuất báo cáo Excel.

Dự án capstone của Chương trình thực tập Full-stack Python/Django.

## Tính năng

Đủ 15 user story trong [docs/user-stories.md](docs/user-stories.md), mỗi story có ở cả giao diện web và REST API.

| Nhóm | User story |
|---|---|
| Tài khoản | US01 đăng ký, đăng nhập (web và JWT) · US02 quản lý tài khoản, vai trò · US03 hồ sơ, đổi mật khẩu |
| Ticket | US04 tạo ticket · US05 xem, tìm, lọc · US06 quản lý gán việc · US07 nhân viên tự nhận · US08 chuyển trạng thái theo quy trình |
| Trao đổi | US09 bình luận và ghi chú nội bộ · US10 lịch sử hoạt động, không sửa xoá được · US11 đính kèm ảnh, PDF, Word (tối đa 10 MB) |
| Thông báo | US12 email khi tạo, gán, đổi trạng thái, có bình luận mới (gửi nền qua Celery) |
| Quản lý | US13 thống kê khối lượng công việc · US14 cảnh báo quá hạn SLA · US15 xuất báo cáo Excel chạy nền |

Ba vai trò: **khách hàng** chỉ thấy ticket của mình, **nhân viên** thấy ticket được giao và ticket chưa ai nhận,
**quản lý** thấy tất cả. Quyền lọc ở `get_queryset` cho cả web và API: mở ticket hay tải tệp của người khác đều nhận 404.

## Công nghệ

| Thành phần | Công nghệ |
|---|---|
| Backend | Python 3.12, Django 6.1, Django REST Framework, SimpleJWT, django-filter, drf-spectacular |
| Giao diện | Django template + HTMX |
| Cơ sở dữ liệu | PostgreSQL 16 |
| Tác vụ nền | Celery 5 + Redis 7 (email, cập nhật quá hạn SLA, xuất Excel) |
| Chạy, đóng gói | uv, Docker, Docker Compose, gunicorn, WhiteNoise |
| Chất lượng | pytest, factory_boy, ruff, mypy, pre-commit, GitHub Actions |

## Chạy toàn hệ thống bằng Docker

Cần Docker và Docker Compose (bản 2.24 trở lên). Clone về là chạy được, không phải tạo file cấu hình nào:

```bash
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Giá trị mặc định nằm trong [docker/compose.env](docker/compose.env) (được commit, không chứa bí mật thật).
Muốn đổi giá trị, hoặc khi chạy trên server thật, tạo file `.env.docker` (không commit) chỉ với các biến cần đổi,
file này ghi đè `docker/compose.env`:

```
DJANGO_SECRET_KEY=<chuỗi ngẫu nhiên dài>
ALLOWED_HOSTS=ticketdesk.example.com
SITE_URL=https://ticketdesk.example.com
```

Sinh `DJANGO_SECRET_KEY`: `python -c "import secrets; print(secrets.token_urlsafe(50))"`.
Khoá mẫu trong `docker/compose.env` chỉ dùng được với `localhost`: nếu `ALLOWED_HOSTS` có tên miền thật mà
vẫn dùng khoá mẫu, Django từ chối khởi động.

| Địa chỉ | Nội dung |
|---|---|
| http://localhost:8000 | Giao diện web |
| http://localhost:8000/api/docs/ | Tài liệu API (Swagger UI) |
| http://localhost:8000/admin/ | Trang quản trị |
| http://localhost:8025 | Mailpit: xem email hệ thống gửi |

Các container:

| Service | Vai trò |
|---|---|
| `web` | Django chạy bằng gunicorn; tự chạy `migrate` và `collectstatic` khi khởi động |
| `worker` | Celery worker: gửi email, tạo file Excel |
| `beat` | Celery Beat: cập nhật ticket quá hạn SLA mỗi 15 phút, dọn file Excel hết hạn mỗi giờ |
| `db`, `redis`, `mailpit` | PostgreSQL, Redis, hộp thư thử nghiệm |

`web`, `worker`, `beat` dùng chung một image build từ [docker/Dockerfile](docker/Dockerfile).
Dữ liệu nằm trong volume `pgdata` (database) và `media` (tệp đính kèm, file Excel), không mất khi xoá container.

Lệnh thường dùng:

```bash
docker compose logs -f web worker     # xem log
docker compose down                   # dừng (giữ dữ liệu)
docker compose up -d --build          # build lại sau khi sửa code
```

## Phát triển ở máy (không đóng gói Django)

```bash
uv sync                                   # cài thư viện, gồm nhóm dev
cp .env.example .env                      # DATABASE_URL trỏ localhost
docker compose up -d db redis mailpit     # chỉ chạy các dịch vụ phụ trợ
uv run python manage.py migrate
uv run python manage.py seed_tickets --seed 2026   # 10.000 ticket mẫu, tài khoản khach01, nhanvien01... mật khẩu ticketdesk123 (chỉ dev)
uv run python manage.py runserver
uv run celery -A config worker -l info    # terminal khác
uv run celery -A config beat -l info      # terminal khác
uv run pre-commit install                 # chạy ruff, mypy trước mỗi commit
```

## Kiểm thử và kiểm tra chất lượng

```bash
uv run pytest --cov       # cần PostgreSQL đang chạy
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

Bộ request [Bruno](bruno/README.md) dùng để gọi thử toàn bộ REST API.

## CI/CD

[.github/workflows/ci.yml](.github/workflows/ci.yml) chạy trên mỗi pull request và mỗi lần push vào `develop`, `main`:

1. **Lint**: ruff (lint, format) và mypy.
2. **Test**: pytest + coverage trên PostgreSQL 16; kiểm tra không thiếu migration.
3. **Compose**: trên máy sạch, không có file `.env`, chạy `docker compose up` rồi gọi thử web, file static, API
   và một tác vụ nền qua worker.
4. **Docker**: build image từ `docker/Dockerfile` (chỉ chạy khi lint và test đạt). Khi merge vào
   `develop` hoặc `main`, image được push lên GitHub Container Registry:
   `ghcr.io/nghiasv/ticketdesk:<tên nhánh>` và `ghcr.io/nghiasv/ticketdesk:sha-<commit>`.
   Khi đẩy tag phiên bản (`v0.10.0`), image có thêm tag `0.10.0`. Cách phát hành xem [CHANGELOG.md](CHANGELOG.md).
5. **Deploy**: merge vào `main` thì SSH vào VPS chạy `scripts/deploy.sh sha-<commit>`. Chỉ chạy khi đã bật
   biến `DEPLOY_ENABLED` và cấu hình các secret `DEPLOY_*` (xem runbook).

Job Compose còn chạy thử cấu hình production ([deploy/compose.prod.yaml](deploy/compose.prod.yaml)): chuyển hướng
HTTPS, cookie secure, HSTS, chặn Host lạ, không mở cổng Postgres/Redis, `check --deploy` sạch, và diễn tập
backup → xoá dữ liệu và tệp đính kèm → khôi phục bằng các script trong `scripts/`.

## Deploy lên VPS

Nginx (HTTPS, Let's Encrypt) trên máy host đứng trước Gunicorn trong Docker; image lấy từ GHCR theo tag.

| File | Vai trò |
|---|---|
| [deploy/compose.prod.yaml](deploy/compose.prod.yaml) | web, worker, beat, db, redis trên VPS; Gunicorn chỉ mở `127.0.0.1:8000` |
| [deploy/env.prod.example](deploy/env.prod.example) | mẫu `.env.prod` (bí mật của server, không commit) |
| [deploy/nginx/ticketdesk.conf](deploy/nginx/ticketdesk.conf) | reverse proxy, giới hạn upload, chặn Host lạ |
| [scripts/deploy.sh](scripts/deploy.sh), [rollback.sh](scripts/rollback.sh) | deploy một tag (backup → migrate → khởi động lại → kiểm tra `/healthz/`), quay về tag trước |
| [scripts/backup.sh](scripts/backup.sh), [restore.sh](scripts/restore.sh) | backup PostgreSQL và tệp đính kèm hằng ngày, khôi phục |
| [docs/runbook.md](docs/runbook.md) | cài VPS, deploy, rollback, log, backup, xử lý sự cố |

`GET /healthz/` trả `{"status": "ok", "database": "ok", "cache": "ok"}` (503 khi Postgres hoặc Redis lỗi), dùng cho
healthcheck của Docker, script deploy và uptime monitor. Lỗi được gửi lên Sentry khi đặt `SENTRY_DSN`.

## Cấu trúc thư mục

```
config/            settings (base, dev, test, prod), urls, celery
apps/accounts/     User có vai trò: khách hàng, nhân viên, quản lý
apps/tickets/      model, services (nghiệp vụ), views (web + HTMX), api/, tasks (Celery), tests/
templates/ static/ giao diện
apps/core/         /healthz/ (kiểm tra database và Redis)
docker/            Dockerfile, compose.env (giá trị mặc định cho máy local)
deploy/            compose.prod.yaml, mẫu .env.prod, cấu hình Nginx cho VPS
scripts/           deploy, rollback, backup, restore
bruno/             bộ request gọi thử API
docs/              tài liệu yêu cầu, đặc tả API, ADR, runbook vận hành
```
