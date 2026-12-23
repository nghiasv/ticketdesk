# Runbook vận hành TicketDesk

Tài liệu cho người trực hệ thống. Mỗi mục có lệnh chạy được ngay trên VPS. Mọi lệnh
chạy bằng user `deploy`, trong thư mục `/srv/ticketdesk`.

## 1. Thông tin hệ thống

| Mục | Giá trị |
|---|---|
| Tên miền | `ticketdesk.example.com` (thay bằng tên miền thật) |
| Server | VPS Ubuntu 24.04, user `deploy`, đăng nhập bằng SSH key. Root không đăng nhập được |
| Cổng mở ra Internet | 22 (SSH), 80, 443. Postgres, Redis, Gunicorn không mở ra ngoài |
| Mã nguồn trên server | `/srv/ticketdesk` (clone từ GitHub, chỉ dùng `deploy/` và `scripts/`) |
| Image | `ghcr.io/nghiasv/ticketdesk:<tag>` do GitHub Actions build. Tag `sha-xxxxxxx` theo commit, `0.11.0` theo phiên bản |
| Phiên bản đang chạy | `cat /srv/ticketdesk/.deployed_tag`; bản trước đó: `.previous_tag` |
| Bí mật | `/srv/ticketdesk/.env.prod` (quyền 600, không commit). Mẫu: `deploy/env.prod.example`. Secret của GitHub Actions: Settings > Secrets and variables > Actions |
| Backup | `/srv/backup/ticketdesk/`, chạy 2 giờ sáng mỗi ngày, giữ 14 ngày, có bản chép ra ngoài VPS |
| Giám sát | Sentry (lỗi), uptime monitor gọi `https://<tên miền>/healthz/` mỗi 5 phút |
| Người phụ trách | Đoàn Kim Nghĩa (thực tập sinh); mentor Rainscales |

Kiến trúc: Internet → Nginx (HTTPS, máy host) → Gunicorn trong container `web` (127.0.0.1:8000)
→ PostgreSQL, Redis. Container `worker` (Celery) xử lý email và xuất Excel, `beat` chạy lịch định kỳ.

## 2. Cài đặt lần đầu (chỉ làm một lần)

### 2.1. Bảo mật VPS

```bash
# Đăng nhập bằng root lần đầu, tạo user deploy và chép SSH key sang
adduser deploy
usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy

# Tắt đăng nhập root và đăng nhập bằng mật khẩu: sửa /etc/ssh/sshd_config
#   PermitRootLogin no
#   PasswordAuthentication no
sudo systemctl restart ssh     # mở thêm một cửa sổ SSH bằng user deploy để thử trước khi thoát root

# Firewall: chỉ mở SSH, HTTP, HTTPS
sudo ufw allow OpenSSH
sudo ufw allow 80,443/tcp
sudo ufw enable
sudo ufw status

# Tự cài bản vá bảo mật
sudo apt install -y unattended-upgrades
```

Lưu ý: Docker tự thêm luật iptables và có thể vượt qua ufw với cổng publish dạng `"8000:8000"`.
Vì vậy `deploy/compose.prod.yaml` chỉ publish `127.0.0.1:8000` và không publish cổng của db, redis.

### 2.2. Cài Docker, Nginx, Certbot

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker deploy          # đăng xuất, đăng nhập lại để có hiệu lực
sudo apt install -y nginx certbot python3-certbot-nginx
```

### 2.3. Lấy mã nguồn, tạo file bí mật

```bash
sudo mkdir -p /srv/ticketdesk /srv/backup/ticketdesk
sudo chown deploy:deploy /srv/ticketdesk /srv/backup/ticketdesk
git clone https://github.com/nghiasv/ticketdesk.git /srv/ticketdesk
cd /srv/ticketdesk
cp deploy/env.prod.example .env.prod && chmod 600 .env.prod
nano .env.prod      # điền DJANGO_SECRET_KEY, POSTGRES_PASSWORD (openssl rand -hex 32), tên miền, SMTP, SENTRY_DSN
```

Nếu package trên GHCR để private, VPS cần đăng nhập để pull image (token chỉ cần quyền `read:packages`):

```bash
echo "<token>" | docker login ghcr.io -u nghiasv --password-stdin
```

### 2.4. Nginx và HTTPS

Trỏ bản ghi DNS `A` của tên miền về IP của VPS trước.

```bash
sudo cp deploy/nginx/ticketdesk.conf /etc/nginx/sites-available/ticketdesk
sudo sed -i 's/ticketdesk.example.com/<tên miền>/g' /etc/nginx/sites-available/ticketdesk
sudo ln -s /etc/nginx/sites-available/ticketdesk /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d <tên miền>          # cấp chứng chỉ, tự thêm listen 443 và chuyển http -> https
sudo certbot renew --dry-run                 # kiểm tra tự gia hạn
```

### 2.5. Deploy lần đầu, tạo tài khoản quản trị, cron backup

```bash
scripts/deploy.sh sha-xxxxxxx               # tag của commit mới nhất trên main (xem tab Packages trên GitHub)
source scripts/_compose.sh && compose exec web python manage.py createsuperuser
crontab -e
#   0 2 * * * /srv/ticketdesk/scripts/backup.sh >> /srv/backup/ticketdesk/backup.log 2>&1
```

### 2.6. Bật deploy tự động từ GitHub Actions

1. Trên máy cá nhân, tạo key riêng cho CI: `ssh-keygen -t ed25519 -f ci_deploy -N ""`. Thêm `ci_deploy.pub` vào `/home/deploy/.ssh/authorized_keys` trên VPS.
2. Lấy known_hosts: `ssh-keyscan -t ed25519 <IP VPS>`.
3. GitHub > Settings > Secrets and variables > Actions:
   - Secrets: `DEPLOY_HOST` (IP), `DEPLOY_USER` (`deploy`), `DEPLOY_SSH_KEY` (nội dung file `ci_deploy`), `DEPLOY_KNOWN_HOSTS` (kết quả bước 2).
   - Variables: `DEPLOY_ENABLED` = `true`, `DEPLOY_URL` = `https://<tên miền>`.
4. Từ đó, mỗi lần merge vào `main`: CI chạy lint, test, build và push image `sha-xxxxxxx`, rồi SSH vào VPS chạy `scripts/deploy.sh sha-xxxxxxx`.

### 2.7. Giám sát

- **Sentry**: tạo project Django trên sentry.io, chép DSN vào `SENTRY_DSN` trong `.env.prod`, rồi `scripts/deploy.sh $(cat .deployed_tag)` để nạp lại. Trong Sentry > Alerts, tạo luật "A new issue is created" gửi email. Thử: `compose exec web python -c "import django,os; django.setup(); import sentry_sdk; sentry_sdk.capture_message('Thử cảnh báo TicketDesk')"`.
- **Uptime monitor** (UptimeRobot hoặc Better Stack, gói miễn phí): kiểu HTTP(s), URL `https://<tên miền>/healthz/`, 5 phút một lần, cảnh báo qua email. `/healthz/` trả 503 khi Postgres hoặc Redis lỗi, nên monitor báo cả khi web còn sống nhưng database chết.

## 3. Deploy và rollback

### Deploy

Bình thường: merge PR vào `main`, GitHub Actions tự deploy. Theo dõi ở tab Actions, job "Deploy lên VPS".

Deploy tay (ví dụ khi CI hỏng):

```bash
cd /srv/ticketdesk && git pull
scripts/deploy.sh sha-1a2b3c4
```

`deploy.sh` làm theo thứ tự: tải image → backup database → `migrate` → khởi động lại web, worker,
beat → gọi `https://<tên miền>/healthz/`. Nếu bước cuối thất bại, script tự chạy lại image cũ
và báo lỗi (exit 1), job CI chuyển đỏ.

### Rollback

```bash
scripts/rollback.sh                 # về tag trong .previous_tag
scripts/rollback.sh sha-9f8e7d6     # hoặc về một tag cụ thể
```

Rollback chỉ đổi image, **không** đảo ngược migration. Vì vậy migration phải tương thích
ngược (code cũ vẫn chạy được với schema mới):

- Thêm cột: cho phép `null` hoặc có `default`.
- Xoá hay đổi tên cột: làm qua hai lần deploy. Lần 1 bỏ mọi chỗ code dùng cột. Lần 2 mới xoá cột.
- Nếu bắt buộc quay về schema cũ: khôi phục bản backup mà `deploy.sh` vừa tạo trước khi migrate (mục 5). Dữ liệu ghi sau thời điểm đó sẽ mất, nên phải báo trước cho team.

## 4. Xem log và trạng thái

```bash
source scripts/_compose.sh
compose ps                              # trạng thái, cột STATUS phải có (healthy) ở web
compose logs -f web worker              # theo dõi log trực tiếp
compose logs --since 30m web | grep -i error
compose logs --tail 200 beat
sudo tail -f /var/log/nginx/ticketdesk.error.log
curl -s https://<tên miền>/healthz/      # {"status": "ok", "database": "ok", "cache": "ok"}
df -h / && docker system df             # dung lượng ổ đĩa
```

Mỗi container giữ tối đa 50 MB log (5 file × 10 MB), tự xoay vòng.

## 5. Backup và khôi phục

```bash
scripts/backup.sh                                       # backup ngay
ls -lh /srv/backup/ticketdesk/
scripts/restore.sh /srv/backup/ticketdesk/ticketdesk_2026-12-21_020000.dump
```

- `backup.sh` dùng `pg_dump -Fc`, đọc lại file bằng `pg_restore --list` để chắc file không hỏng,
  xoá bản cũ hơn 14 ngày, và chép ra ngoài VPS nếu đặt `BACKUP_REMOTE`.
- Mỗi lần backup tạo một cặp file cùng tên: `.dump` (database) và `.media.tar.gz` (thư mục `media/attachments`,
  tệp khách đính kèm). Không backup `media/exports`: file Excel tạm, tự xoá sau 24 giờ.
- `restore.sh` hỏi xác nhận, dừng web/worker/beat, khôi phục database (`--clean`), khôi phục tệp đính kèm nếu có
  file `.media.tar.gz` cạnh file `.dump`, rồi bật lại. Database và tệp phải lấy cùng một lần backup, nếu không
  sẽ có dòng đính kèm trỏ tới tệp không tồn tại.
- Bản backup chỉ nằm trên VPS thì mất VPS là mất luôn. Cần đặt `BACKUP_REMOTE` hoặc tải về định kỳ: `scp 'deploy@<IP>:/srv/backup/ticketdesk/ticketdesk_*' .`

### Diễn tập backup → xoá → khôi phục

Diễn tập ít nhất mỗi tháng một lần và ghi kết quả vào bảng dưới.

```bash
source scripts/_compose.sh
compose exec web python manage.py shell -c "from apps.tickets.models import Ticket; print(Ticket.objects.count())"
scripts/backup.sh
# Xoá dữ liệu (CHỈ làm trên môi trường diễn tập)
compose exec web python manage.py shell -c "from apps.tickets.models import Ticket; Ticket.objects.all().delete()"
scripts/restore.sh /srv/backup/ticketdesk/<file vừa tạo>.dump
# Đếm lại: phải bằng con số ban đầu
```

Cách diễn tập ở máy local bằng `compose.yaml`: thêm `TD_ENV=local` trước mỗi lệnh script.
Ví dụ: `TD_ENV=local scripts/backup.sh` (file lưu trong `./backups`).

| Ngày | Môi trường | Dữ liệu | Thời gian khôi phục | Kết quả | Người làm |
|---|---|---|---|---|---|
| 23/12/2026 | GitHub Actions, máy sạch ([run 51223259945](https://github.com/nghiasv/ticketdesk/actions/runs/51223259945), `deploy/compose.prod.yaml`) | 300 ticket | Cả bước (tạo dữ liệu, backup, xoá, khôi phục) 15 giây | Đạt: số ticket sau khôi phục bằng trước khi xoá; `/healthz/` trả 200 | Nghĩa |

## 6. Sự cố thường gặp

| Triệu chứng | Kiểm tra | Xử lý |
|---|---|---|
| **Site lỗi 500 sau deploy** | Sentry (lỗi mới), `compose logs --tail 200 web` | Không sửa nhanh được thì `scripts/rollback.sh` ngay, báo team, điều tra sau |
| **502 Bad Gateway** | `compose ps`: web không chạy hoặc unhealthy | `compose logs web`; `compose up -d web`. Nếu do thiếu biến môi trường thì sửa `.env.prod` rồi deploy lại tag hiện tại |
| **`/healthz/` trả 503 `cache: error`** (Redis chết) | `compose ps redis`, `compose logs redis` | `compose restart redis`. Email và xuất Excel đang chờ sẽ chạy lại khi worker kết nối được |
| **`/healthz/` trả 503 `database: error`** | `compose ps db`, `compose logs db`, `df -h` | Ổ đầy thì xem dòng dưới; không thì `compose restart db` |
| **Hết ổ đĩa** | `df -h /`, `docker system df`, `du -sh /srv/backup/ticketdesk` | `docker image prune -a` (xoá image cũ, giữ lại tag của `.previous_tag` để còn rollback); giảm `KEEP_DAYS`; xoá log Nginx cũ |
| **Migration lỗi khi deploy** | Log của job deploy, bước "3/5 Chạy migration" | Container cũ vẫn chạy vì `deploy.sh` dừng trước bước khởi động lại. Sửa migration, merge lại. Nếu migration chạy dở thì khôi phục bản backup vừa tạo |
| **Email không gửi** | `compose logs worker \| grep -i smtp` | Kiểm tra `EMAIL_*` trong `.env.prod` (Gmail cần App Password) |
| **Chứng chỉ HTTPS sắp hết hạn** | `sudo certbot certificates` | `sudo certbot renew`; kiểm tra timer: `systemctl list-timers \| grep certbot` |
| **Lộ SECRET_KEY hoặc mật khẩu** | — | Đổi giá trị trong `.env.prod`, deploy lại tag hiện tại. Người dùng sẽ phải đăng nhập lại |

## 7. Checklist trước khi mở cho người dùng

- [ ] `DEBUG=False` (luôn đúng với `config.settings.prod`)
- [ ] `ALLOWED_HOSTS` chỉ có tên miền thật
- [ ] `DJANGO_SECRET_KEY` riêng, đọc từ `.env.prod` (khoá mẫu `insecure-...` bị chặn khi có tên miền thật)
- [ ] `compose exec web python manage.py check --deploy --fail-level WARNING` không còn cảnh báo
- [ ] `sudo ufw status` chỉ mở 22, 80, 443
- [ ] `https://` có khoá xanh; `http://` chuyển sang `https://`
- [ ] Sentry nhận được lỗi thử; uptime monitor đang chạy
- [ ] Cron backup đã có và đã diễn tập khôi phục ít nhất một lần
