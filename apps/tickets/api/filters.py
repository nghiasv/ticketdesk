import django_filters

from apps.tickets.models import Ticket


class TicketFilter(django_filters.FilterSet):
    """Bộ lọc danh sách ticket theo api-spec mục 3.2."""

    # Spec dùng ?sla_breached=true, còn tên cột trong model là is_sla_breached
    sla_breached = django_filters.BooleanFilter(field_name="is_sla_breached")

    class Meta:
        model = Ticket
        fields = ["status", "priority", "assignee", "category"]
