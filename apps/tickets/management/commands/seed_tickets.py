import random
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.tickets.models import Category, Ticket

CATEGORY_NAMES = ["Phần cứng", "Phần mềm", "Mạng", "Tài khoản", "Khác"]
TITLES = [
    "Không đăng nhập được",
    "Máy in không hoạt động",
    "Mất kết nối mạng",
    "Lỗi khi xuất báo cáo",
    "Quên mật khẩu",
    "Phần mềm bị treo",
    "Yêu cầu cấp quyền truy cập",
    "Email không gửi được",
]
# Mật khẩu chung cho tài khoản do seed tạo, chỉ dùng ở môi trường dev
SEED_PASSWORD = "ticketdesk123"

# Trọng số trạng thái theo tuổi ticket: (tuổi tối đa tính bằng ngày, {trạng thái: trọng số}).
# Ticket mới tạo phần lớn còn Mới/Đang xử lý; ticket cũ hầu hết đã đóng,
# chỉ sót lại rất ít ticket tồn đọng — giống một hệ thống helpdesk đang vận hành.
STATUS_WEIGHTS_BY_AGE = [
    (1, {"new": 45, "in_progress": 35, "resolved": 15, "closed": 5}),
    (7, {"new": 8, "in_progress": 27, "resolved": 30, "closed": 35}),
    (None, {"new": 1, "in_progress": 3, "resolved": 6, "closed": 90}),
]
# Phần lớn yêu cầu ở mức Trung bình, ít yêu cầu khẩn cấp
PRIORITY_WEIGHTS = {
    Ticket.Priority.LOW: 30,
    Ticket.Priority.MEDIUM: 50,
    Ticket.Priority.HIGH: 20,
}
# Tỉ lệ ticket đã xử lý xong trong hạn SLA
ON_TIME_RATE = 0.85


def pick_status(rng, age_days):
    for max_age, weights in STATUS_WEIGHTS_BY_AGE:
        if max_age is None or age_days < max_age:
            return rng.choices(list(weights), weights=list(weights.values()))[0]
    raise AssertionError("STATUS_WEIGHTS_BY_AGE phải kết thúc bằng mức None")


class Command(BaseCommand):
    help = "Tạo dữ liệu ticket mẫu số lượng lớn để đo hiệu năng truy vấn"

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=10_000)
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Xoá ticket do lệnh này tạo trước đó rồi mới tạo lại",
        )
        parser.add_argument(
            "--agents",
            type=int,
            default=5,
            help="Số nhân viên hỗ trợ tối thiểu (tạo thêm nhanvien01, nhanvien02... nếu thiếu)",
        )
        parser.add_argument(
            "--customers",
            type=int,
            default=20,
            help="Số khách hàng tối thiểu (tạo thêm khach01, khach02... nếu thiếu)",
        )
        parser.add_argument(
            "--days",
            type=int,
            default=90,
            help="Ngày tạo ticket rải ngẫu nhiên trong bấy nhiêu ngày gần nhất",
        )
        parser.add_argument(
            "--seed",
            type=int,
            default=None,
            help="Hạt giống random, truyền cùng một số để lần nào cũng ra cùng dữ liệu",
        )

    @transaction.atomic
    def handle(self, *args, count, clear, agents, customers, days, seed, **options):
        rng = random.Random(seed)

        # Đủ nhiều khách để mỗi người có vài trăm ticket, giống dữ liệu thật hơn
        customer_users = self.ensure_users(
            User.Role.CUSTOMER, "khach", "Khách hàng", customers
        )
        agent_users = self.ensure_users(
            User.Role.AGENT, "nhanvien", "Nhân viên", agents
        )

        if clear:
            deleted, _ = Ticket.objects.filter(title__startswith="[seed]").delete()
            self.stdout.write(f"Đã xoá {deleted} ticket seed cũ")

        categories = [
            Category.objects.get_or_create(name=name)[0] for name in CATEGORY_NAMES
        ]

        now = timezone.now()
        tickets = []
        created_dates = []
        for i in range(1, count + 1):
            age = timedelta(seconds=rng.randint(0, days * 24 * 3600))
            created_at = now - age
            created_dates.append(created_at)
            status = pick_status(rng, age.total_seconds() / 86400)
            priority = rng.choices(
                list(PRIORITY_WEIGHTS), weights=list(PRIORITY_WEIGHTS.values())
            )[0]
            sla = timedelta(hours=Ticket.SLA_HOURS[priority])

            resolved_at = None
            if status in Ticket.DONE_STATUSES:
                # Thời gian xử lý tính theo SLA: ~85% xong trong hạn (10%–100% SLA),
                # số còn lại trễ 1–3 lần SLA. Không vượt quá thời điểm hiện tại.
                if rng.random() < ON_TIME_RATE:
                    took = sla * rng.uniform(0.1, 1.0)
                else:
                    took = sla * rng.uniform(1.0, 3.0)
                resolved_at = min(created_at + took, now)
                breached = resolved_at > created_at + sla
            else:
                breached = now > created_at + sla

            tickets.append(
                Ticket(
                    title=f"[seed] {rng.choice(TITLES)} #{i}",
                    description="Mô tả mẫu sinh bởi lệnh seed_tickets.",
                    status=status,
                    priority=priority,
                    category=rng.choice(categories),
                    created_by=rng.choice(customer_users),
                    # Ticket Mới chưa có người xử lý; các trạng thái khác đã được giao
                    assignee=rng.choice(agent_users)
                    if status != Ticket.Status.NEW
                    else None,
                    resolved_at=resolved_at,
                    is_sla_breached=breached,
                )
            )

        # bulk_create gom nhiều INSERT vào một câu, nhanh hơn rất nhiều so với save() từng ticket
        created = Ticket.objects.bulk_create(tickets, batch_size=1000)

        # auto_now_add luôn ghi đè created_at bằng thời điểm hiện tại khi INSERT,
        # nên phải gán lại ngày tạo ngẫu nhiên bằng một lượt UPDATE
        for obj, created_at in zip(created, created_dates, strict=True):
            obj.created_at = created_at
        Ticket.objects.bulk_update(created, ["created_at"], batch_size=1000)

        self.stdout.write(
            self.style.SUCCESS(
                f"Đã tạo {count} ticket, rải trong {days} ngày, "
                f"{len(customer_users)} khách hàng, {len(agent_users)} nhân viên"
            )
        )

    def ensure_users(self, role, prefix, label, minimum):
        """Lấy user theo vai trò; thiếu thì tạo thêm <prefix>01, <prefix>02..."""
        users = list(User.objects.filter(role=role).order_by("id"))
        # Tài khoản cũ chưa có email thì bổ sung, để thử gửi email (tuần 8) qua Mailpit
        for user in users:
            if not user.email:
                user.email = f"{user.username}@example.com"
                user.save(update_fields=["email"])
        password = make_password(SEED_PASSWORD)
        n = 1
        created_count = 0
        while len(users) < minimum:
            username = f"{prefix}{n:02d}"
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    "role": role,
                    "password": password,
                    "first_name": f"{label} {n:02d}",
                    "email": f"{username}@example.com",
                },
            )
            if created:
                users.append(user)
                created_count += 1
            n += 1
        if created_count:
            self.stdout.write(
                f"Tạo thêm {created_count} {label.lower()} "
                f"({prefix}01..., mật khẩu {SEED_PASSWORD})"
            )
        return users
