import django_filters

from apps.tickets.models import Ticket


class TicketFilter(django_filters.FilterSet):
    """Bộ lọc danh sách ticket theo api-spec mục 3.2."""

    # Spec dùng ?sla_breached=true, còn tên cột trong model là is_sla_breached
    sla_breached = django_filters.BooleanFilter(field_name="is_sla_breached")
    # Khoảng ngày tạo, tính cả 2 đầu (US15 lọc theo khoảng thời gian)
    start_date = django_filters.DateFilter(
        field_name="created_at", lookup_expr="date__gte"
    )
    end_date = django_filters.DateFilter(
        field_name="created_at", lookup_expr="date__lte"
    )

    class Meta:
        model = Ticket
        fields = ["status", "priority", "assignee", "category"]


def clean_export_filters(data) -> tuple[dict, dict]:
    """Kiểm tra bộ lọc xuất Excel, trả về (bộ lọc hợp lệ, lỗi).

    Dùng chính TicketFilter để bộ lọc khi xuất giống hệt danh sách ticket.
    """
    filterset = TicketFilter(data, queryset=Ticket.objects.none())
    if not filterset.is_valid():
        return {}, filterset.errors
    cleaned = filterset.form.cleaned_data
    start, end = cleaned.get("start_date"), cleaned.get("end_date")
    if start and end and start > end:
        return {}, {"end_date": ["Ngày kết thúc phải sau hoặc bằng ngày bắt đầu."]}
    filters = {
        name: str(data[name])
        for name in TicketFilter.base_filters
        if data.get(name) not in (None, "")
    }
    return filters, {}
