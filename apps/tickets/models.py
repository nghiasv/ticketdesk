import uuid
from datetime import datetime, timedelta
from pathlib import Path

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


class ImmutableRecordError(Exception):
    """Lịch sử hoạt động chỉ được thêm mới, không được sửa hay xoá (US10 kịch bản 3)."""


class TicketEvent(models.Model):
    """Một dòng lịch sử hoạt động của ticket (US10): ai, làm gì, lúc nào, đổi từ gì sang gì.

    Giá trị cũ/mới lưu sẵn dạng chữ để hiển thị (ví dụ tên nhân viên lúc đó), nên
    lịch sử không đổi theo khi về sau người dùng đổi tên hay bị xoá.
    """

    class Kind(models.TextChoices):
        CREATED = "created", "Tạo ticket"
        UPDATED = "updated", "Sửa nội dung"
        ASSIGNED = "assigned", "Giao người xử lý"
        CLAIMED = "claimed", "Nhận xử lý"
        STATUS_CHANGED = "status_changed", "Đổi trạng thái"
        ATTACHMENT_ADDED = "attachment_added", "Đính kèm tệp"

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="events")
    # Người thực hiện; để trống nếu tài khoản đã bị xoá (lịch sử vẫn giữ lại)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ticket_events",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # [{"field": "status", "label": "Trạng thái", "old": "Mới", "new": "Đang xử lý"}, ...]
    changes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]  # mới nhất trước (US10 kịch bản 2)
        indexes = [
            models.Index(
                fields=["ticket", "-created_at"], name="event_ticket_created_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.ticket_id} lúc {self.created_at}"

    def save(self, *args, **kwargs):
        # Chỉ cho INSERT: bản ghi đã có thì không được ghi đè
        if self.pk is not None:
            raise ImmutableRecordError("Không được sửa lịch sử hoạt động")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableRecordError("Không được xoá lịch sử hoạt động")


def attachment_upload_to(instance: "Attachment", filename: str) -> str:
    # Lưu bằng tên ngẫu nhiên, giữ đuôi file: không đoán được đường dẫn, không trùng
    # tên, không dính ký tự lạ trong tên gốc. Tên gốc lưu riêng ở original_name.
    return f"attachments/{instance.ticket_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class Attachment(models.Model):
    """Tệp đính kèm của ticket (US11). Chỉ tải được qua view có kiểm tra quyền."""

    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name="attachments"
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="attachments",
    )
    file = models.FileField(upload_to=attachment_upload_to)
    original_name = models.CharField("Tên tệp", max_length=255)
    size = models.PositiveIntegerField("Dung lượng (byte)")
    content_type = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.original_name} ({self.ticket_id})"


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
