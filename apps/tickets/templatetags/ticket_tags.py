"""Tag/filter dùng trong template ticket (tuần 9: custom tag/filter).

Dùng:  {% load ticket_tags %}
       {{ ticket|status_badge }}  {{ ticket|priority_badge }}
       {% transition_button ticket value %}
"""

from django import template
from django.utils.html import format_html

from apps.tickets.models import Ticket

register = template.Library()

# Nhãn và kiểu nút cho từng bước chuyển, theo trạng thái đích
TRANSITION_BUTTONS: dict[str, tuple[str, str]] = {
    Ticket.Status.RESOLVED: ("Đánh dấu đã xử lý", "btn-primary"),
    Ticket.Status.CLOSED: ("Xác nhận và đóng ticket", "btn-outline"),
    Ticket.Status.IN_PROGRESS: ("Mở lại ticket", "btn-danger"),
}


@register.filter
def status_badge(ticket: Ticket):
    return format_html(
        '<span class="badge status-{}">{}</span>',
        ticket.status,
        ticket.get_status_display(),
    )


@register.filter
def priority_badge(ticket: Ticket):
    return format_html(
        '<span class="badge prio-{}">{}</span>',
        ticket.priority,
        ticket.get_priority_display(),
    )


@register.filter
def display_name(user) -> str:
    """Tên hiển thị của người dùng: họ tên nếu có, không thì username."""
    if not user:
        return ""
    return user.get_full_name() or user.username


@register.inclusion_tag("tickets/partials/transition_button.html")
def transition_button(ticket: Ticket, new_status: str):
    label, css = TRANSITION_BUTTONS[new_status]
    return {"ticket": ticket, "status": new_status, "label": label, "css": css}
