# Changelog

Ghi lại các thay đổi đáng chú ý của TicketDesk, theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/).
Số phiên bản theo [Semantic Versioning](https://semver.org/lang/vi/); số phụ (minor) ứng với tuần của chương trình thực tập.

Phát hành một phiên bản: cập nhật file này và `version` trong `pyproject.toml`, merge vào `main`, rồi gắn tag:

```bash
git switch main && git pull
git tag -a v0.10.0 -m "TicketDesk 0.10.0"
git push origin v0.10.0
```

CI build và đẩy image `ghcr.io/nghiasv/ticketdesk:0.10.0` lên GitHub Container Registry.

Tag `v0.1.0` (14/12/2026) được gắn trước khi thống nhất đánh số theo tuần; nó trỏ đúng tới trạng thái
của 0.9.0 bên dưới. Tag đã push nên giữ nguyên, các phiên bản từ `v0.10.0` đánh số theo tuần.

## [Chưa phát hành] - Tuần 11, 12

### Thêm
- `GET /healthz/` kiểm tra PostgreSQL và Redis, trả 503 khi một thành phần lỗi; healthcheck của Docker dùng endpoint này.
- Settings `prod` cho chạy sau Nginx: `SECURE_PROXY_SSL_HEADER`, `CSRF_TRUSTED_ORIGINS`; khi `USE_HTTPS=true` thì chuyển hướng HTTPS, cookie secure, HSTS. `check --deploy` sạch cảnh báo.
- Sentry (bật khi có `SENTRY_DSN`, không gửi thông tin người dùng); log ra stdout; SMTP có đăng nhập và TLS.
- `deploy/compose.prod.yaml`, mẫu `.env.prod`, cấu hình Nginx cho VPS.
- Script `deploy.sh` (backup → migrate → khởi động lại → kiểm tra, tự quay về image cũ khi lỗi), `rollback.sh`, `backup.sh`, `restore.sh`.
- CI: chạy thử cấu hình production, diễn tập backup → xoá → khôi phục; job deploy qua SSH khi merge vào `main`.
- Runbook vận hành `docs/runbook.md`.
- Lịch sử hoạt động của ticket (US10): ghi tự động khi tạo, sửa, gán, nhận việc, đổi trạng thái, đính kèm tệp; xem ở
  trang chi tiết và `GET /api/tickets/{id}/history/`, mới nhất trước. Không ai sửa hay xoá được, kể cả trong admin.
- Đính kèm tệp (US11): PNG, JPG, PDF, Word tối đa 10 MB, kiểm tra cả đuôi tệp lẫn nội dung (tệp `.exe` đổi đuôi
  vẫn bị chặn). Tệp lưu bằng tên ngẫu nhiên, tải về đúng tên gốc, chỉ người xem được ticket mới tải được.
  API: `GET`/`POST /api/tickets/{id}/attachments/`, `GET /api/tickets/{id}/attachments/{attachment_id}/download/`.
- `backup.sh` backup thêm tệp đính kèm (`.media.tar.gz` cạnh file `.dump`), `restore.sh` khôi phục cả hai;
  diễn tập trong CI kiểm tra lại tệp sau khi khôi phục.
- README: bảng tính năng theo user story.

- Số worker của Gunicorn và Celery chỉnh được qua `.env.prod` (`GUNICORN_WORKERS`, `CELERY_CONCURRENCY`) cho server ít RAM.

### Sửa
- Nginx nhận request tới 12 MB để tệp đính kèm 10 MB cộng phần đầu multipart không bị chặn; Django kiểm tra đúng 10 MB.
- CI: bỏ quyền thực thi của file không phải script (ruff `EXE002` trên máy Linux), thêm hook pre-commit kiểm tra.
- CI: khai báo biến môi trường cho job lint để mypy (django-stubs) nạp được settings.
- `beat` đợi PostgreSQL sẵn sàng: Celery kiểm tra model Django (`GeneratedField`) lúc khởi động.
- CI: nâng `actions/checkout`, `actions/upload-artifact`, `astral-sh/setup-uv` và các action của Docker lên bản chạy Node 24.
- Kiểu trả về của `Ticket.sla_deadline` để tài liệu OpenAPI ghi đúng là ngày giờ.
- CI không huỷ lần chạy đang dở trên `develop`/`main` (tránh đứt một lần deploy).

## [0.10.0] - 2026-12-21

### Thêm
- Dockerfile nhiều stage (builder có uv, runtime không có công cụ build), chạy bằng user không phải root, gom file static lúc build.
- `docker compose up` chạy toàn hệ thống: web (gunicorn), worker, beat, PostgreSQL, Redis, Mailpit; giá trị mặc định trong `docker/compose.env`, ghi đè bằng `.env.docker`.
- Settings `prod`: DEBUG tắt, cấu hình lấy từ biến môi trường, WhiteNoise phục vụ file static.
- GitHub Actions: lint (ruff, mypy), test trên PostgreSQL 16, chạy thử compose trên máy sạch, build và đẩy image lên GHCR.
- README hướng dẫn chạy bằng Docker, phát triển ở máy và CI.

### Sửa
- Khai báo phụ thuộc `packaging` mà kombu (Celery + Redis) cần nhưng không tự khai báo.
- Test tranh chấp nhận ticket tự bỏ qua khi không chạy trên PostgreSQL (SQLite không khoá dòng).

## [0.9.0] - 2026-12-14

### Thêm
- Giao diện web theo vai trò bằng Django template + HTMX: lọc, tìm kiếm động, bình luận, đổi trạng thái, gán ticket, xuất Excel (#12).
- Kiểm tra kiểu bằng mypy + django-stubs (#13); pre-commit chạy ruff và mypy; bộ request Bruno cho API (#14, #15).

## [0.8.0] - 2026-12-07

### Thêm
- Celery + Redis: email thông báo có thử lại, Celery Beat cập nhật quá hạn SLA, cache trang thống kê, xuất báo cáo Excel chạy nền (#11).

## [0.7.0] - 2026-12-02

### Thêm
- Bộ test pytest + factory_boy cho model, service, API; coverage 92% (#10).

## [0.6.0] - 2026-11-30

### Thêm
- REST API bằng Django REST Framework: JWT, bộ lọc, phân quyền, gán/nhận/chuyển trạng thái, bình luận, Swagger (#9).

## [0.5.0] - 2026-11-23

### Thêm
- PostgreSQL, trường theo ERD, dữ liệu mẫu 10.000 ticket, index và constraint, trang thống kê (#7).

### Sửa
- Lỗi N+1 ở danh sách ticket, trang admin và trang thống kê.

## [0.4.0] - 2026-11-04

### Thêm
- Phần lõi Django: custom User 3 vai trò, model Category và Ticket, admin, CRUD ticket có phân quyền (#5).
