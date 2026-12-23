from django.contrib import admin
from django.db.models import Count

from .models import Attachment, Category, Comment, ExportJob, Ticket, TicketEvent


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = [
        "code",
        "title",
        "status",
        "priority",
        "category_name",
        "customer_name",
        "assignee",
        "is_sla_breached",
        "created_at",
    ]
    # Cột dạng hàm (category_name, customer_name) làm admin không tự JOIN được nữa,
    # thiếu dòng này mỗi trang 100 ticket sinh thêm khoảng 200 query (N+1)
    list_select_related = ["category", "created_by", "assignee"]
    list_filter = ["status", "priority", "is_sla_breached", "category"]
    search_fields = ["code", "title", "description"]
    autocomplete_fields = ["assignee"]
    readonly_fields = ["code", "resolved_at", "is_sla_breached"]

    @admin.display(description="Danh mục", ordering="category__name")
    def category_name(self, obj):
        return obj.category.name

    @admin.display(description="Khách hàng", ordering="created_by__username")
    def customer_name(self, obj):
        return obj.created_by.get_full_name() or obj.created_by.username


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active", "ticket_count"]
    list_filter = ["is_active"]
    search_fields = ["name"]

    def get_queryset(self, request):
        # Đếm sẵn bằng một câu GROUP BY, thay vì mỗi dòng gọi obj.tickets.count()
        return super().get_queryset(request).annotate(_ticket_count=Count("tickets"))

    @admin.display(description="Số ticket", ordering="_ticket_count")
    def ticket_count(self, obj):
        return obj._ticket_count


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ["id", "ticket", "author", "is_internal", "created_at"]
    # ticket và author hiện bằng __str__, thiếu dòng này mỗi dòng thêm 2 query (N+1)
    list_select_related = ["ticket", "author"]
    list_filter = ["is_internal"]
    search_fields = ["content", "ticket__title"]
    raw_id_fields = ["ticket"]


@admin.register(ExportJob)
class ExportJobAdmin(admin.ModelAdmin):
    list_display = ["id", "created_by", "status", "row_count", "created_at"]
    list_filter = ["status"]
    list_select_related = ["created_by"]
    readonly_fields = [f.name for f in ExportJob._meta.fields]


@admin.register(TicketEvent)
class TicketEventAdmin(admin.ModelAdmin):
    """Lịch sử chỉ để xem: kể cả quản trị viên cũng không thêm, sửa, xoá được (US10)."""

    list_display = ["created_at", "ticket", "actor", "kind"]
    list_select_related = ["ticket", "actor"]
    list_filter = ["kind"]
    search_fields = ["ticket__code", "ticket__title"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ["original_name", "ticket", "uploaded_by", "size", "created_at"]
    list_select_related = ["ticket", "uploaded_by"]
    search_fields = ["original_name", "ticket__code"]
    readonly_fields = [f.name for f in Attachment._meta.fields]

    def has_add_permission(self, request):
        return False  # đính kèm qua trang ticket để đi qua bước kiểm tra tệp
