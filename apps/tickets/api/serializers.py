from rest_framework import serializers

from apps.accounts.models import User
from apps.tickets.models import Category, Comment, Ticket


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]


class TicketSerializer(serializers.ModelSerializer):
    created_by = serializers.StringRelatedField(read_only=True)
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
    author = serializers.StringRelatedField(read_only=True)

    class Meta:
        model = Comment
        fields = ["id", "author", "content", "is_internal", "created_at"]
        # content: DRF tự cắt khoảng trắng và báo lỗi 400 nếu rỗng
        read_only_fields = ["created_at"]
