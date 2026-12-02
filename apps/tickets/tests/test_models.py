from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.tickets.models import Ticket

from .factories import CommentFactory, TicketFactory

pytestmark = pytest.mark.django_db


def test_us04_ticket_moi_co_ma_theo_doi_va_trang_thai_moi():
    ticket = TicketFactory()

    ticket.refresh_from_db()

    assert ticket.code == f"TD-{ticket.pk}"
    assert ticket.status == Ticket.Status.NEW
    assert ticket.assignee is None


@pytest.mark.parametrize(
    ("priority", "hours"),
    [
        (Ticket.Priority.HIGH, 4),
        (Ticket.Priority.MEDIUM, 24),
        (Ticket.Priority.LOW, 72),
    ],
)
def test_sla_deadline_tinh_theo_muc_uu_tien(priority, hours):
    ticket = TicketFactory(priority=priority)

    assert ticket.sla_deadline == ticket.created_at + timedelta(hours=hours)


# Các ràng buộc dưới đây do PostgreSQL chặn, không phụ thuộc code Python
@pytest.mark.parametrize(
    "fields",
    [
        {"title": ""},
        {"priority": 9},
        {"status": Ticket.Status.NEW, "resolved_at": timezone.now()},
    ],
    ids=["tieu-de-rong", "uu-tien-sai", "ticket-moi-co-resolved-at"],
)
def test_database_chan_du_lieu_sai(fields):
    with pytest.raises(IntegrityError):
        TicketFactory(**fields)


def test_binh_luan_rong_bi_database_chan():
    with pytest.raises(IntegrityError):
        CommentFactory(content="")


def test_xoa_ticket_xoa_luon_binh_luan():
    comment = CommentFactory()

    comment.ticket.delete()

    assert not type(comment).objects.filter(pk=comment.pk).exists()
