from django.urls import reverse
from rest_framework import serializers

from apps.accounts.models import User
from apps.tickets.models import (
    Attachment,
    Category,
    Comment,
    ExportJob,
    Ticket,
    TicketEvent,
)


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]


class TicketSerializer(serializers.ModelSerializer):
    created_by: "serializers.StringRelatedField[User]" = serializers.StringRelatedField(
        read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    priority_display = serializers.CharField(
        source="get_priority_display", read_only=True
    )

    class Meta:
        model = Ticket
        fields = [
            "id",
            "code",
            "title",
            "description",
            "status",
            "status_display",
            "priority",
            "priority_display",
            "category",
            "created_by",
            "assignee",
            "is_sla_breached",
            "sla_deadline",
            "created_at",
            "updated_at",
            "resolved_at",
        ]
        read_only_fields = [
            "code",
            "status",
            "assignee",
            "is_sla_breached",
            "sla_deadline",
            "created_at",
            "updated_at",
            "resolved_at",
        ]

    def validate_title(self, value: str) -> str:
        if len(value.strip()) < 5:
            raise serializers.ValidationError("Tiêu đề tối thiểu 5 kí tự")
        return value.strip()


class AssignSerializer(serializers.Serializer):
    # Nhận mọi user: thiếu trường, sai kiểu, id không tồn tại -> 400.
    # Kiểm tra vai trò/đang hoạt động để services.assign_ticket làm (invalid_assignee).
    assignee = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())


class TransitionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Ticket.Status.choices)


class CommentSerializer(serializers.ModelSerializer):
    author: "serializers.StringRelatedField[User]" = serializers.StringRelatedField(
        read_only=True
    )

    class Meta:
        model = Comment
        fields = ["id", "author", "content", "is_internal", "created_at"]
        # content: DRF tự cắt khoảng trắng và báo lỗi 400 nếu rỗng
        read_only_fields = ["created_at"]


class ExportRequestSerializer(serializers.Serializer):
    """Body của POST /api/reports/exports/ (chỉ để mô tả trên Swagger).

    Kiểm tra thật do TicketFilter làm, để bộ lọc khi xuất giống hệt danh sách ticket.
    Mọi trường đều không bắt buộc; bỏ trống là xuất tất cả.
    """

    status = serializers.ChoiceField(choices=Ticket.Status.choices, required=False)
    priority = serializers.ChoiceField(choices=Ticket.Priority.choices, required=False)
    assignee = serializers.IntegerField(required=False)
    category = serializers.IntegerField(required=False)
    sla_breached = serializers.BooleanField(required=False)
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)


class ExportJobSerializer(serializers.ModelSerializer):
    """Trạng thái một lần xuất Excel (api-spec mục 3.4)."""

    is_expired = serializers.BooleanField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = ExportJob
        fields = [
            "id",
            "status",
            "filters",
            "row_count",
            "created_at",
            "finished_at",
            "expires_at",
            "is_expired",
            "download_url",
        ]
        read_only_fields = fields

    def get_download_url(self, job) -> str | None:
        # Chỉ có link khi đã tạo xong và chưa hết hạn (US15 kịch bản 2)
        if job.status != ExportJob.Status.SUCCESS or job.is_expired or not job.file:
            return None
        url = reverse("export-download", args=[job.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url


class TicketEventSerializer(serializers.ModelSerializer):
    """Một dòng lịch sử hoạt động (US10). Chỉ đọc."""

    actor: "serializers.StringRelatedField[User]" = serializers.StringRelatedField(
        read_only=True
    )
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)

    class Meta:
        model = TicketEvent
        fields = ["id", "actor", "kind", "kind_display", "changes", "created_at"]
        read_only_fields = fields


class AttachmentSerializer(serializers.ModelSerializer):
    """Tệp đính kèm (US11). Không trả đường dẫn thật của tệp, chỉ trả link tải có kiểm tra quyền."""

    uploaded_by: "serializers.StringRelatedField[User]" = (
        serializers.StringRelatedField(read_only=True)
    )
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = Attachment
        fields = [
            "id",
            "original_name",
            "size",
            "content_type",
            "uploaded_by",
            "created_at",
            "download_url",
        ]
        read_only_fields = fields

    def get_download_url(self, attachment) -> str:
        url = reverse(
            "ticket-attachment-download", args=[attachment.ticket_id, attachment.pk]
        )
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url


class AttachmentUploadSerializer(serializers.Serializer):
    """Body multipart của POST /api/tickets/{id}/attachments/. Kiểm tra thật trong services."""

    file = serializers.FileField()
