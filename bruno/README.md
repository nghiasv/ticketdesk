# Bộ request Bruno cho TicketDesk API

Mở bằng [Bruno](https://www.usebruno.com/): **Open Collection** → chọn thư mục `bruno/`.

## Chuẩn bị

1. Chạy server và worker:

   ```bash
   docker compose up -d                      # PostgreSQL, Redis, Mailpit
   uv run python manage.py runserver
   uv run celery -A config worker -l info    # cần cho thư mục 06 Xuất Excel
   ```

2. Chọn environment **local** (góc trên bên phải), điền mật khẩu của 3 tài khoản
   vào `customerPassword`, `agentPassword`, `managerPassword`. Đây là biến bí mật:
   Bruno chỉ lưu trên máy, không ghi vào file nên không bị commit.
   Tên tài khoản mặc định: `nghia` (khách hàng), `agent` (nhân viên), `admin` (quản lý),
   đổi trong `environments/local.bru` nếu dữ liệu của bạn khác.
3. Cần có ít nhất một danh mục đang dùng (tạo trong `/admin/`).

## Cách chạy

Chạy cả bộ bằng **Run Collection**, hoặc chạy lần lượt từng thư mục theo thứ tự số.
Các request sau dùng lại giá trị do request trước lưu lại (`bru.setVar`):

| Biến | Lưu ở request | Dùng cho |
|---|---|---|
| `customerToken`, `agentToken`, `managerToken` | 01 Xác thực | Header `Authorization: Bearer ...` |
| `categoryId` | 02 Danh mục | Tạo ticket |
| `ticketId`, `ticketId2` | 03 Ticket / 01, 02 | Các thao tác trên ticket |
| `agentId` | 04 Xử lý ticket / 01 | Quản lý gán ticket |
| `exportId` | 06 Xuất Excel / 01 | Xem trạng thái, tải file |

Mỗi request có khối `assert` kiểm tra mã HTTP, gồm cả các ca phải bị từ chối:
400 (dữ liệu sai), 401 (thiếu hoặc sai token), 403 (sai vai trò), 409 (xung đột nghiệp vụ).

| Thư mục | Nội dung |
|---|---|
| 01 Xác thực | Lấy JWT cho 3 vai trò, làm mới token, sai mật khẩu |
| 02 Danh mục | Danh sách danh mục đang dùng |
| 03 Ticket | Tạo, danh sách, lọc + tìm kiếm, chi tiết, các ca bị từ chối |
| 04 Xử lý ticket | Nhận, gán, chuyển trạng thái đủ vòng Mới → Đang xử lý → Đã xử lý → Đã đóng |
| 05 Bình luận | Bình luận, ghi chú nội bộ, khách không thấy ghi chú nội bộ |
| 06 Xuất Excel | Yêu cầu xuất (202), xem trạng thái, tải file, bộ lọc sai |
| 07 Tài liệu API | OpenAPI schema |

Bộ request tạo dữ liệu thật (ticket, bình luận). Nên chạy trên database local.
