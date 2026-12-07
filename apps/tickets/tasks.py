"""Tác vụ nền chạy bằng Celery (tuần 8).

Task chỉ nhận id rồi đọc lại từ database: tham số phải gửi qua Redis, và đối tượng
truyền vào có thể đã cũ khi worker chạy. Các task được gọi qua transaction.on_commit
(xem signals.py, services.py) để worker không chạy trước khi dữ liệu được commit.
"""

import logging
from datetime import timedelta
from io import BytesIO

from celery import Task, shared_task
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

from .models import ExportJob, Ticket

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


# ------------------------------------------------------------------ Xuất Excel US15
EXPORT_COLUMNS = [
    # (tiêu đề cột, độ rộng)
    ("Mã", 12),
    ("Tiêu đề", 50),
    ("Trạng thái", 14),
    ("Mức ưu tiên", 12),
    ("Danh mục", 20),
    ("Khách hàng", 22),
    ("Người xử lý", 22),
    ("Ngày tạo", 18),
    ("Xử lý xong", 18),
    ("Quá hạn SLA", 12),
]


def _local(dt):
    # Excel không lưu múi giờ: đổi sang giờ Việt Nam rồi bỏ tzinfo
    return timezone.localtime(dt).replace(tzinfo=None) if dt else None


def _ticket_row(ticket: Ticket) -> list:
    return [
        ticket.code,
        ticket.title,
        ticket.get_status_display(),
        ticket.get_priority_display(),
        ticket.category.name,
        ticket.created_by.get_full_name() or ticket.created_by.username,
        (ticket.assignee.get_full_name() or ticket.assignee.username)
        if ticket.assignee
        else "",
        _local(ticket.created_at),
        _local(ticket.resolved_at),
        "Có" if ticket.is_sla_breached else "",
    ]


def build_ticket_workbook(tickets) -> tuple[bytes, int]:
    """Ghi danh sách ticket ra tệp xlsx, trả về (nội dung tệp, số dòng)."""
    # write_only: ghi từng dòng ra luôn, không giữ cả bảng trong bộ nhớ
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Ticket")
    for index, (_, width) in enumerate(EXPORT_COLUMNS):
        ws.column_dimensions[chr(ord("A") + index)].width = width
    ws.freeze_panes = "A2"

    header = []
    for title, _ in EXPORT_COLUMNS:
        cell = WriteOnlyCell(ws, value=title)
        cell.font = Font(bold=True)
        header.append(cell)
    ws.append(header)

    count = 0
    for ticket in tickets:
        ws.append(_ticket_row(ticket))
        count += 1

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue(), count


@shared_task
def export_tickets(job_id: str) -> str:
    """Tạo tệp Excel cho ExportJob, lọc ticket theo bộ lọc đã lưu lúc bấm xuất."""
    from .api.filters import TicketFilter

    job = ExportJob.objects.get(pk=job_id)
    if job.status != ExportJob.Status.PENDING:
        # Task có thể bị chạy lại (worker chết, gửi trùng): job đã xong thì bỏ qua
        return job.status

    try:
        queryset = Ticket.objects.select_related(
            "category", "created_by", "assignee"
        ).order_by("-created_at")
        tickets = TicketFilter(job.filters, queryset=queryset).qs
        # iterator(): đọc từng lô từ database thay vì tải 10.000 ticket một lúc
        content, count = build_ticket_workbook(tickets.iterator(chunk_size=2000))
        filename = f"ticket-{timezone.localdate():%Y%m%d}-{str(job.pk)[:8]}.xlsx"
        job.file.save(filename, ContentFile(content), save=False)
        job.row_count = count
        job.status = ExportJob.Status.SUCCESS
    except Exception as exc:
        logger.exception("Xuất Excel %s thất bại", job.pk)
        job.status = ExportJob.Status.FAILURE
        job.error = repr(exc)
    job.finished_at = timezone.now()
    job.save(update_fields=["file", "row_count", "status", "error", "finished_at"])
    return job.status


@shared_task
def delete_expired_exports() -> int:
    """Xoá tệp báo cáo quá 24 giờ (api-spec mục 5). Celery Beat chạy mỗi giờ.

    Chỉ xoá tệp, giữ lại bản ghi để mở lại link vẫn báo "hết hạn" (US15 kịch bản 3).
    """
    deadline = timezone.now() - ExportJob.EXPIRE_AFTER
    deleted = 0
    for job in ExportJob.objects.filter(created_at__lte=deadline).exclude(file=""):
        job.file.delete(save=False)
        job.save(update_fields=["file"])
        deleted += 1
    if deleted:
        logger.info("Đã xoá %s tệp báo cáo hết hạn", deleted)
    return deleted
