"""Lịch sử hoạt động của ticket (US10)."""

import pytest
from django.contrib.admin.sites import site
from django.test import RequestFactory
from django.urls import reverse

from apps.tickets.models import ImmutableRecordError, Ticket, TicketEvent
from apps.tickets.services import assign_ticket, claim_ticket, transition_ticket

from .factories import TicketFactory

pytestmark = pytest.mark.django_db

Kind = TicketEvent.Kind


def kinds(ticket: Ticket) -> list[str]:
    return list(ticket.events.values_list("kind", flat=True))


# ------------------------------------------------------- Kịch bản 1: ghi tự động
def test_us10_tao_ticket_ghi_lich_su(customer):
    ticket = TicketFactory(created_by=customer)

    event = ticket.events.get()
    assert event.kind == Kind.CREATED
    assert event.actor == customer


def test_us10_gan_ticket_ghi_nguoi_gan_nguoi_xu_ly_va_trang_thai(manager, agent):
    ticket = TicketFactory()

    assign_ticket(ticket.pk, agent, actor=manager)

    event = ticket.events.first()
    assert event.kind == Kind.ASSIGNED
    assert event.actor == manager
    assert event.changes == [
        {
            "field": "assignee",
            "label": "Người xử lý",
            "old": "chưa có",
            "new": "nhanvien01",
        },
        {"field": "status", "label": "Trạng thái", "old": "Mới", "new": "Đang xử lý"},
    ]


def test_us10_gan_lai_cung_nguoi_khong_ghi_them(manager, agent):
    ticket = TicketFactory()
    assign_ticket(ticket.pk, agent, actor=manager)

    assign_ticket(ticket.pk, agent, actor=manager)

    assert kinds(ticket).count(Kind.ASSIGNED) == 1


def test_us10_nhan_viec_va_doi_trang_thai_ghi_lich_su(agent):
    ticket = TicketFactory()

    claim_ticket(ticket.pk, agent)
    transition_ticket(ticket.pk, agent, Ticket.Status.RESOLVED)

    assert kinds(ticket) == [Kind.STATUS_CHANGED, Kind.CLAIMED, Kind.CREATED]
    resolved = ticket.events.first()
    assert resolved.actor == agent
    assert resolved.changes == [
        {
            "field": "status",
            "label": "Trạng thái",
            "old": "Đang xử lý",
            "new": "Đã xử lý",
        }
    ]


def test_us10_khach_sua_ticket_ghi_truong_da_sua(client, customer):
    ticket = TicketFactory(created_by=customer, title="Cũ")
    client.force_login(customer)

    client.post(
        reverse("tickets:update", args=[ticket.pk]),
        {
            "title": "Mới hơn",
            "description": "Nội dung khác hẳn",
            "category": ticket.category.pk,
            "priority": ticket.priority,
        },
    )

    event = ticket.events.first()
    assert event.kind == Kind.UPDATED
    assert event.actor == customer
    assert {c["field"]: (c["old"], c["new"]) for c in event.changes} == {
        "title": ("Cũ", "Mới hơn"),
        "description": ("", "đã sửa"),
    }


# ------------------------------------------------------------ Kịch bản 2: xem
def test_us10_trang_chi_tiet_hien_lich_su_moi_nhat_truoc(client, manager, agent):
    ticket = TicketFactory()
    assign_ticket(ticket.pk, agent, actor=manager)
    client.force_login(manager)

    response = client.get(reverse("tickets:detail", args=[ticket.pk]))

    assert response.status_code == 200
    events = list(response.context["events"])
    assert [e.kind for e in events] == [Kind.ASSIGNED, Kind.CREATED]
    html = response.content.decode()
    assert '<span class="muted">chưa có</span> → <strong>nhanvien01</strong>' in html


def test_us10_nguoi_khong_co_quyen_xem_ticket_khong_thay_lich_su(
    client, customer, other_customer, api_as
):
    ticket = TicketFactory(created_by=customer)
    client.force_login(other_customer)

    web = client.get(reverse("tickets:detail", args=[ticket.pk]))
    api = api_as(other_customer).get(f"/api/tickets/{ticket.pk}/history/")

    assert web.status_code == 404
    assert api.status_code == 404


def test_us10_api_lich_su(api_as, manager, agent):
    ticket = TicketFactory()
    assign_ticket(ticket.pk, agent, actor=manager)

    response = api_as(manager).get(f"/api/tickets/{ticket.pk}/history/")

    assert response.status_code == 200
    rows = response.data["results"]
    assert [r["kind"] for r in rows] == [Kind.ASSIGNED, Kind.CREATED]
    assert rows[0]["kind_display"] == Kind.ASSIGNED.label
    assert rows[0]["changes"][0]["new"] == "nhanvien01"


# ------------------------------------------------------ Kịch bản 3: không sửa được
def test_us10_lich_su_khong_sua_khong_xoa_duoc():
    event = TicketFactory().events.get()

    event.changes = [{"field": "status", "old": "", "new": "giả mạo"}]
    with pytest.raises(ImmutableRecordError):
        event.save()
    with pytest.raises(ImmutableRecordError):
        event.delete()
    assert TicketEvent.objects.get(pk=event.pk).changes == []


def test_us10_admin_khong_cho_quan_ly_sua_xoa(manager):
    request = RequestFactory().get("/")
    request.user = manager
    manager.is_superuser = True  # kể cả tài khoản cao nhất
    admin = site._registry[TicketEvent]

    assert not admin.has_add_permission(request)
    assert not admin.has_change_permission(request)
    assert not admin.has_delete_permission(request)
