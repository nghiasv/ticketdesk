"""Nghiệp vụ của ticket. View và API (tuần 6) gọi vào đây, không tự sửa ticket."""

from collections.abc import Callable

from django.core.cache import cache
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.utils import timezone

from apps.accounts.models import User

from .attachments import validate_attachment
from .models import Attachment, ExportJob, Ticket, TicketEvent
from .tasks import export_tickets, send_ticket_email

STATS_KEY = "dashboard:stats"
STATS_TIMEOUT = 300  # 5 phút; dữ liệu thay đổi thì xoá cache ngay (signals.py)


def queue_ticket_email(ticket_id: int, kind: str) -> None:
    # Gửi sau khi commit: nếu transaction bị rollback thì không gửi email,
    # và worker chắc chắn đọc được dữ liệu mới. Người dùng không phải chờ gửi mail.
    transaction.on_commit(lambda: send_ticket_email.delay(ticket_id, kind))


# ------------------------------------------------------------------ Lịch sử (US10)
NOBODY = "chưa có"
FIELD_LABELS = {
    "status": "Trạng thái",
    "assignee": "Người xử lý",
    "title": "Tiêu đề",
    "description": "Mô tả",
    "category": "Danh mục",
    "priority": "Mức ưu tiên",
}


def person(user: User | None) -> str:
    return (user.get_full_name() or user.username) if user else NOBODY


def change(field: str, old: str, new: str) -> dict[str, str]:
    return {
        "field": field,
        "label": FIELD_LABELS.get(field, field),
        "old": old,
        "new": new,
    }


def record_event(
    ticket: Ticket,
    actor: User | None,
    kind: str,
    changes: list[dict[str, str]] | None = None,
) -> TicketEvent:
    """Ghi một dòng lịch sử. Gọi trong cùng transaction với thay đổi: thay đổi bị
    rollback thì lịch sử cũng không được ghi."""
    return TicketEvent.objects.create(
        ticket=ticket, actor=actor, kind=kind, changes=changes or []
    )


def describe_update(
    old: Ticket, new: Ticket, fields: list[str]
) -> list[dict[str, str]]:
    """Các trường nội dung khách đã sửa (US10). Mô tả có thể rất dài nên chỉ ghi là đã sửa."""
    changes = []
    for field in fields:
        if field == "description":
            changes.append(change(field, "", "đã sửa"))
        elif field == "priority":
            changes.append(
                change(field, old.get_priority_display(), new.get_priority_display())
            )
        else:
            changes.append(
                change(field, str(getattr(old, field)), str(getattr(new, field)))
            )
    return changes


class TicketClosedError(Exception):
    """Ticket đã đóng, không được thao tác nữa (api-spec: mã lỗi ticket_closed, HTTP 409)."""


class InvalidAssigneeError(Exception):
    """Người được gán không phải nhân viên hỗ trợ đang hoạt động."""


class TicketAlreadyClaimedError(Exception):
    """Ticket đã có người nhận (HTTP 409)."""


class InvalidTransitionError(Exception):
    """Bước chuyển không hợp lệ"""


class TransitionNotAllowedError(Exception):
    """Bước chuyển hợp lệ nhưng người này không được làm"""


@transaction.atomic
def assign_ticket(ticket_id: int, agent: User, actor: User | None = None) -> Ticket:
    """Gán ticket cho nhân viên hỗ trợ và chuyển sang Đang xử lý.

    select_for_update() khoá dòng ticket tới hết transaction: nếu hai quản lý gán
    cùng lúc, request sau phải chờ request trước commit rồi mới đọc được dữ liệu mới,
    nên không có chuyện hai lần gán ghi đè lên nhau.
    """
    if agent.role != User.Role.AGENT or not agent.is_active:
        raise InvalidAssigneeError("Chỉ gán được cho nhân viên hỗ trợ đang hoạt động")

    ticket = Ticket.objects.select_for_update().get(pk=ticket_id)
    if ticket.status == Ticket.Status.CLOSED:
        raise TicketClosedError("Ticket đã đóng")

    previous_assignee, previous_status = ticket.assignee, ticket.status
    ticket.assignee = agent
    if ticket.status == Ticket.Status.NEW:
        ticket.status = Ticket.Status.IN_PROGRESS
    # Chỉ UPDATE đúng các cột này, không ghi đè cột khác mà request khác vừa sửa
    ticket.save(update_fields=["assignee", "status", "updated_at"])

    changes = []
    if previous_assignee != agent:
        changes.append(change("assignee", person(previous_assignee), person(agent)))
    if previous_status != ticket.status:
        changes.append(_status_change(previous_status, ticket.status))
    if changes:  # gán lại đúng người cũ thì không có gì để ghi
        record_event(ticket, actor, TicketEvent.Kind.ASSIGNED, changes)
    if previous_assignee != agent:
        queue_ticket_email(ticket.pk, "assigned")  # US12 kịch bản 2
    return ticket


def _status_change(old: str, new: str) -> dict[str, str]:
    return change("status", Ticket.Status(old).label, Ticket.Status(new).label)


@transaction.atomic
def claim_ticket(ticket_id: int, agent: User) -> Ticket:
    """Nhân viên tự nhận ticket chưa có người xử lý (US07)."""
    if agent.role != User.Role.AGENT or not agent.is_active:
        raise InvalidAssigneeError(
            "Chỉ nhân viên hỗ trợ đang hoạt động mới có thể nhận ticket"
        )

    ticket = Ticket.objects.select_for_update().get(pk=ticket_id)
    if ticket.status == Ticket.Status.CLOSED:
        raise TicketClosedError("Ticket đã đóng")
    if ticket.assignee_id is not None:
        raise TicketAlreadyClaimedError("Ticket đã có người nhận")

    previous_status = ticket.status
    ticket.assignee = agent
    ticket.status = Ticket.Status.IN_PROGRESS
    ticket.save(update_fields=["assignee", "status", "updated_at"])
    changes = [change("assignee", NOBODY, person(agent))]
    if previous_status != ticket.status:
        changes.append(_status_change(previous_status, ticket.status))
    record_event(ticket, agent, TicketEvent.Kind.CLAIMED, changes)
    return ticket


# Hàm kiểm tra ai được thực hiện một bước chuyển trạng thái
Check = Callable[[Ticket, User], bool]


def _is_agent_in_charge(ticket: Ticket, user: User) -> bool:
    return user.role == User.Role.AGENT and ticket.assignee_id == user.id


def _is_owner(ticket: Ticket, user: User) -> bool:
    return user.role == User.Role.CUSTOMER and ticket.created_by_id == user.id


def _is_manager(ticket: Ticket, user: User) -> bool:
    return user.role == User.Role.MANAGER


ALLOWED_TRANSITIONS: dict[tuple[str, str], list[Check]] = {
    (Ticket.Status.IN_PROGRESS, Ticket.Status.RESOLVED): [_is_agent_in_charge],
    (Ticket.Status.RESOLVED, Ticket.Status.CLOSED): [_is_owner, _is_manager],
    (Ticket.Status.RESOLVED, Ticket.Status.IN_PROGRESS): [_is_owner],
}


def available_transitions(ticket: Ticket, user: User) -> list[str]:
    """Các trạng thái mà user được chuyển ticket sang, để giao diện chỉ hiện nút hợp lệ."""
    return [
        new_status
        for (old_status, new_status), checks in ALLOWED_TRANSITIONS.items()
        if old_status == ticket.status and any(check(ticket, user) for check in checks)
    ]


@transaction.atomic
def transition_ticket(ticket_id: int, user: User, new_status: str) -> Ticket:
    """Chuyển trạng thái theo bảng 3.2 tài liệu yêu cầu (US08)."""
    ticket = Ticket.objects.select_for_update().get(pk=ticket_id)
    if ticket.status == Ticket.Status.CLOSED:
        raise TicketClosedError("Ticket đã đóng")

    checks = ALLOWED_TRANSITIONS.get((ticket.status, new_status))
    if checks is None:
        raise InvalidTransitionError(
            f"Không thể chuyển từ {ticket.get_status_display()} "
            f"sang {Ticket.Status(new_status).label}"
        )
    if not any(check(ticket, user) for check in checks):
        raise TransitionNotAllowedError("Bạn không có quyền thực hiện bước chuyển này")

    previous_status = ticket.status
    ticket.status = new_status
    if new_status == Ticket.Status.RESOLVED:
        # Ghi thời điểm xử lý xong (US08 kịch bản 1)
        ticket.resolved_at = timezone.now()
        # Chốt cờ quá hạn ngay lúc xử lý xong (US14 kịch bản 3), không chờ job 15 phút
        ticket.is_sla_breached = (
            ticket.is_sla_breached or ticket.resolved_at > ticket.sla_deadline
        )
    elif new_status == Ticket.Status.IN_PROGRESS:
        # Mở lại: bắt buộc xoá, không sẽ vi phạm CheckConstraint ticket_resolved_at_only_when_done
        ticket.resolved_at = None
    ticket.save(
        update_fields=["status", "resolved_at", "is_sla_breached", "updated_at"]
    )
    record_event(
        ticket,
        user,
        TicketEvent.Kind.STATUS_CHANGED,
        [_status_change(previous_status, new_status)],
    )
    if new_status == Ticket.Status.RESOLVED:
        queue_ticket_email(ticket.pk, "resolved")  # US12 kịch bản 3
    return ticket


# ------------------------------------------------------------------ Đính kèm (US11)
@transaction.atomic
def add_attachment(ticket_id: int, user: User, file: UploadedFile) -> Attachment:
    """Đính kèm tệp vào ticket chưa đóng. Quyền xem ticket do view/API kiểm tra trước."""
    content_type = validate_attachment(file)  # sai loại / quá lớn: ValidationError
    ticket = Ticket.objects.select_for_update().get(pk=ticket_id)
    if ticket.status == Ticket.Status.CLOSED:
        raise TicketClosedError("Ticket đã đóng, không đính kèm thêm được")

    attachment = Attachment.objects.create(
        ticket=ticket,
        uploaded_by=user,
        file=file,
        original_name=(file.name or "tep")[:255],
        size=file.size or 0,
        content_type=content_type,
    )
    record_event(
        ticket,
        user,
        TicketEvent.Kind.ATTACHMENT_ADDED,
        [
            {
                "field": "attachment",
                "label": "Tệp",
                "old": "",
                "new": attachment.original_name,
            }
        ],
    )
    return attachment


# ------------------------------------------------------------------ Xuất Excel (US15)
def start_export(user: User, filters: dict) -> ExportJob:
    """Tạo job xuất Excel; Celery tạo tệp sau khi commit. API và trang web cùng gọi."""
    job = ExportJob.objects.create(created_by=user, filters=filters)
    # Worker chỉ chạy khi job đã thật sự nằm trong database
    transaction.on_commit(lambda: export_tickets.delay(str(job.pk)))
    return job


# ------------------------------------------------------------------ Thống kê có cache
def compute_stats() -> dict:
    """Số liệu trang thống kê. Chỉ trả kiểu dữ liệu đơn giản (dict, list, số)
    để lưu được vào Redis, không lưu đối tượng model."""
    by_status = (
        Ticket.objects.values("status").annotate(total=Count("id")).order_by("status")
    )
    totals = Ticket.objects.aggregate(
        total=Count("id"),
        unassigned=Count("id", filter=Q(assignee__isnull=True)),
        breached=Count("id", filter=Q(is_sla_breached=True)),
    )

    # 3 ticket chưa đóng mới nhất của mỗi nhân viên: Prefetch có cắt [:3] được Django
    # dịch thành ROW_NUMBER() OVER (PARTITION BY assignee_id), chỉ 1 query (tuần 5)
    recent_open = Prefetch(
        "assigned_tickets",
        queryset=Ticket.objects.exclude(status=Ticket.Status.CLOSED).order_by(
            "-created_at"
        )[:3],
        to_attr="recent_open",
    )
    agents = (
        User.objects.filter(role=User.Role.AGENT)
        .annotate(
            total=Count("assigned_tickets"),
            open_count=Count(
                "assigned_tickets",
                filter=~Q(assigned_tickets__status=Ticket.Status.CLOSED),
            ),
        )
        .prefetch_related(recent_open)
        .order_by("-open_count")
    )

    return {
        **totals,
        "status_rows": [
            (row["status"], Ticket.Status(row["status"]).label, row["total"])
            for row in by_status
        ],
        "agents": [
            {
                "name": agent.get_full_name() or agent.username,
                "total": agent.total,
                "open_count": agent.open_count,
                "recent_open": [
                    {"pk": t.pk, "code": t.code, "title": t.title}
                    for t in agent.recent_open
                ],
            }
            for agent in agents
        ],
        "computed_at": timezone.now(),
    }


def dashboard_stats() -> dict:
    stats = cache.get_or_set(STATS_KEY, compute_stats, timeout=STATS_TIMEOUT)
    return stats if stats is not None else compute_stats()


def invalidate_stats() -> None:
    cache.delete(STATS_KEY)
