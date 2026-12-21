import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.db import models
from django.db.models.functions import Cast, Concat


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    # Ẩn danh mục không dùng nữa thay vì xoá (ticket cũ vẫn trỏ tới, FK là PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Ticket(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Mới"
        IN_PROGRESS = "in_progress", "Đang xử lý"
        RESOLVED = "resolved", "Đã xử lý"
        CLOSED = "closed", "Đã đóng"

    class Priority(models.IntegerChoices):
        LOW = 1, "Thấp"
        MEDIUM = 2, "Trung bình"
        HIGH = 3, "Cao"

    # Thời hạn xử lý theo mục 3.3 tài liệu yêu cầu, tính từ lúc tạo tới lúc "Đã xử lý"
    SLA_HOURS: dict[int, int] = {
        Priority.HIGH: 4,
        Priority.MEDIUM: 24,
        Priority.LOW: 72,
    }
    # Trạng thái được coi là đã xử lý xong, khi đó resolved_at phải có giá trị
    DONE_STATUSES = (Status.RESOLVED, Status.CLOSED)

    # Mã theo dõi dạng TD-42, do PostgreSQL tự sinh từ id (cột generated, không ghi tay được)
    code = models.GeneratedField(
        expression=Concat(models.Value("TD-"), Cast("id", models.CharField())),
        output_field=models.CharField(max_length=20),
        db_persist=True,
        unique=True,
    )
    title = models.CharField("Tiêu đề", max_length=200)
    description = models.TextField("Mô tả")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    priority = models.IntegerField(choices=Priority.choices, default=Priority.MEDIUM)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="tickets"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="created_tickets",
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tickets",
    )
    # ADR-002: lưu sẵn cờ quá hạn để lọc nhanh, job định kỳ sẽ cập nhật (tuần 8)
    is_sla_breached = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            # Trang danh sách của quản lý: ORDER BY created_at DESC LIMIT 20
            models.Index(fields=["-created_at"], name="ticket_created_idx"),
            # Lọc theo trạng thái rồi sắp xếp mới nhất trước
            models.Index(
                fields=["status", "-created_at"], name="ticket_status_created_idx"
            ),
            # Index một phần (partial): chỉ chứa ticket quá hạn, phục vụ lọc ?sla_breached=true
            models.Index(
                fields=["-created_at"],
                condition=models.Q(is_sla_breached=True),
                name="ticket_sla_breached_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(title=""), name="ticket_title_not_empty"
            ),
            models.CheckConstraint(
                condition=models.Q(priority__in=[1, 2, 3]),
                name="ticket_priority_valid",
            ),
            # Chỉ ticket đã xử lý / đã đóng mới được có resolved_at
            models.CheckConstraint(
                condition=models.Q(resolved_at__isnull=True)
                | models.Q(status__in=["resolved", "closed"]),
                name="ticket_resolved_at_only_when_done",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.title}" if self.pk else self.title

    @property
    def sla_deadline(self) -> datetime:
        return self.created_at + timedelta(hours=self.SLA_HOURS[self.priority])


class Comment(models.Model):
    """Bình luận trong ticket (US09). Không có ticket thì không có bình luận."""

    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name="comments"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="comments",
    )
    content = models.TextField("Nội dung")
    # Ghi chú nội bộ giữa nhân viên/quản lý, khách hàng không được thấy
    is_internal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            # Lấy bình luận của một ticket theo thứ tự thời gian
            models.Index(
                fields=["ticket", "created_at"], name="comment_ticket_created_idx"
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(content=""), name="comment_content_not_empty"
            ),
        ]

    def __str__(self) -> str:
        return f"Bình luận #{self.pk} của {self.ticket_id}"


class ExportJob(models.Model):
    """Một lần xuất danh sách ticket ra Excel (US15), chạy nền bằng Celery.

    id là UUID để không đoán được đường dẫn tải của người khác.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Đang tạo"
        SUCCESS = "success", "Hoàn tất"
        FAILURE = "failure", "Thất bại"

    # Báo cáo chỉ giữ 24 giờ (api-spec mục 5), sau đó xoá tệp
    EXPIRE_AFTER = timedelta(hours=24)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="export_jobs",
    )
    # Bộ lọc lúc bấm xuất (status, assignee, start_date...), task đọc lại để lọc
    filters = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING
    )
    file = models.FileField(upload_to="exports/%Y/%m/", blank=True)
    row_count = models.PositiveIntegerField(null=True, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Xuất Excel {self.id} ({self.get_status_display()})"

    @property
    def expires_at(self):
        return self.created_at + self.EXPIRE_AFTER

    @property
    def is_expired(self) -> bool:
        from django.utils import timezone

        return timezone.now() >= self.expires_at
