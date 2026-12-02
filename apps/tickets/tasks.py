"""Tác vụ nền chạy bằng Celery (tuần 8).

Task chỉ nhận id rồi đọc lại từ database: tham số phải gửi qua Redis, và đối tượng
truyền vào có thể đã cũ khi worker chạy. Các task được gọi qua transaction.on_commit
(xem signals.py, services.py) để worker không chạy trước khi dữ liệu được commit.
"""

import logging
from datetime import timedelta

from celery import Task, shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .models import Ticket

logger = logging.getLogger(__name__)


class LoggedTask(Task):
    """Ghi log khi task thất bại hẳn (đã hết lượt thử lại), để bộ phận IT kiểm tra."""

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        logger.error(
            "Task %s thất bại sau %s lần thử lại: args=%s, lỗi=%r",
            self.name,
            self.max_retries,
            args,
            exc,
        )


def _ticket_url(ticket: Ticket) -> str:
    return settings.SITE_URL + reverse("tickets:detail", args=[ticket.pk])


def _build_email(ticket: Ticket, kind: str) -> tuple[str, str, str]:
    """Trả về (tiêu đề, nội dung, email người nhận) theo kịch bản US12."""
    url = _ticket_url(ticket)
    if kind == "created":  # US12 kịch bản 1: khách nhận email khi tạo ticket
        return (
            f"[TicketDesk] Đã nhận yêu cầu {ticket.code}",
            (
                f'Yêu cầu "{ticket.title}" của bạn đã được ghi nhận với mã {ticket.code}.\n'
                f"Theo dõi tại: {url}"
            ),
            ticket.created_by.email,
        )
    if kind == "assigned":  # Kịch bản 2: nhân viên nhận email khi được gán
        return (
            f"[TicketDesk] Bạn được giao {ticket.code}",
            (
                f"Tiêu đề: {ticket.title}\n"
                f"Mức ưu tiên: {ticket.get_priority_display()}\n"
                f"Xem ticket: {url}"
            ),
            ticket.assignee.email if ticket.assignee else "",
        )
    if kind == "resolved":  # Kịch bản 3: khách nhận email khi ticket xử lý xong
        return (
            f"[TicketDesk] {ticket.code} đã được xử lý",
            (
                f'Yêu cầu "{ticket.title}" đã được xử lý xong.\n'
                f"Vui lòng xác nhận đóng ticket, hoặc mở lại nếu vấn đề chưa được giải quyết:\n"
                f"{url}"
            ),
            ticket.created_by.email,
        )
    raise ValueError(f"Loại email không hợp lệ: {kind}")


# US12 kịch bản 4 / api-spec mục 5: thử lại tối đa 3 lần, giãn cách tăng dần.
# Lỗi SMTP (smtplib.SMTPException) và lỗi kết nối đều là con của OSError.
@shared_task(
    base=LoggedTask,
    autoretry_for=(OSError,),
    max_retries=3,
    retry_backoff=True,
    retry_jitter=False,
)
def send_ticket_email(ticket_id: int, kind: str) -> bool:
    """Gửi email thông báo cho ticket. Trả về True nếu đã gửi."""
    ticket = Ticket.objects.select_related("created_by", "assignee").get(pk=ticket_id)
    subject, body, recipient = _build_email(ticket, kind)
    if not recipient:
        logger.info(
            "Bỏ qua email %s cho %s: người nhận chưa có email", kind, ticket.code
        )
        return False
    send_mail(subject, body, from_email=None, recipient_list=[recipient])
    return True


@shared_task
def update_sla_breaches() -> int:
    """Đánh dấu ticket còn mở đã quá hạn SLA (US14, ADR-002). Celery Beat chạy mỗi 15 phút.

    Mỗi mức ưu tiên một câu UPDATE chạy thẳng trong database, không tải ticket về Python.
    Ticket đã xử lý xong được tính quá hạn ngay lúc chuyển trạng thái (services.py).
    """
    now = timezone.now()
    still_open = Q(status__in=[Ticket.Status.NEW, Ticket.Status.IN_PROGRESS])
    updated = 0
    for priority, hours in Ticket.SLA_HOURS.items():
        updated += Ticket.objects.filter(
            still_open,
            priority=priority,
            is_sla_breached=False,
            created_at__lt=now - timedelta(hours=hours),
        ).update(is_sla_breached=True)

    if updated:
        # update() không phát signal post_save nên phải tự xoá cache thống kê
        from .services import invalidate_stats

        invalidate_stats()
        logger.info("Đánh dấu %s ticket quá hạn SLA", updated)
    return updated
