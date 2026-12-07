"""Test các action assign / claim / transition qua API (US06–US08).

Logic nghiệp vụ đã được test chi tiết ở test_services.py; ở đây kiểm tra lớp API:
ai được gọi, body sai thì sao, lỗi nghiệp vụ được đổi thành mã HTTP nào.
"""

import pytest

from apps.tickets.models import Ticket

from .factories import TicketFactory, UserFactory

pytestmark = pytest.mark.django_db

S = Ticket.Status


def url(ticket, action):
    return f"/api/tickets/{ticket.pk}/{action}/"


# ---------------------------------------------------------------- US06: assign
def test_us06_quan_ly_gan_thanh_cong(api_as, manager, agent):
    ticket = TicketFactory()

    resp = api_as(manager).post(url(ticket, "assign"), {"assignee": agent.id})

    assert resp.status_code == 200
    assert resp.data["assignee"] == agent.id
    assert resp.data["status"] == S.IN_PROGRESS


@pytest.mark.parametrize("role", ["customer", "agent"])
def test_us06_chi_quan_ly_duoc_gan(api_as, agent, role):
    ticket = TicketFactory()
    user = agent if role == "agent" else ticket.created_by

    resp = api_as(user).post(url(ticket, "assign"), {"assignee": agent.id})

    assert resp.status_code == 403


def test_only_manager_can_assign(api_as):
    ticket = TicketFactory()
    agent = UserFactory(role="agent")
    resp = api_as(agent).post(url(ticket, "assign"), {"assignee": agent.pk})
    assert resp.status_code == 403


def test_us06_gan_ticket_da_dong(api_as, manager, agent):
    ticket = TicketFactory(closed=True)

    resp = api_as(manager).post(url(ticket, "assign"), {"assignee": agent.id})

    assert resp.status_code == 409
    assert resp.data == {"detail": "Ticket đã đóng", "code": "ticket_closed"}


def test_us06_khong_gan_duoc_cho_khach_hang(api_as, manager, customer):
    ticket = TicketFactory()

    resp = api_as(manager).post(url(ticket, "assign"), {"assignee": customer.id})

    assert resp.status_code == 400
    assert resp.data["code"] == "invalid_assignee"


@pytest.mark.parametrize(
    "body",
    [{}, {"assignee": "abc"}, {"assignee": 999999}],
    ids=["thieu-truong", "sai-kieu", "khong-ton-tai"],
)
def test_us06_body_gan_khong_hop_le(api_as, manager, body):
    ticket = TicketFactory()

    resp = api_as(manager).post(url(ticket, "assign"), body, format="json")

    assert resp.status_code == 400
    assert "assignee" in resp.data
    ticket.refresh_from_db()
    assert ticket.assignee is None


def test_us06_khong_gan_duoc_cho_nhan_vien_da_nghi(api_as, manager):
    retired = UserFactory(role="agent", is_active=False)

    resp = api_as(manager).post(
        url(TicketFactory(), "assign"), {"assignee": retired.id}
    )

    assert resp.status_code == 400
    assert resp.data["code"] == "invalid_assignee"


# ---------------------------------------------------------------- US07: claim
def test_us07_nhan_vien_nhan_ticket(api_as, agent):
    ticket = TicketFactory()

    resp = api_as(agent).post(url(ticket, "claim"))

    assert resp.status_code == 200
    assert resp.data["assignee"] == agent.id
    assert resp.data["status"] == S.IN_PROGRESS


@pytest.mark.parametrize("role", ["customer", "manager"])
def test_us07_chi_nhan_vien_duoc_nhan(api_as, role):
    ticket = TicketFactory()

    resp = api_as(UserFactory(role=role)).post(url(ticket, "claim"))

    assert resp.status_code == 403


def test_us07_nhan_ticket_da_dong(api_as, agent):
    # Ticket đã đóng nhưng còn hiện với nhân viên này (chính họ từng phụ trách)
    ticket = TicketFactory(closed=True, assignee=agent)

    resp = api_as(agent).post(url(ticket, "claim"))

    assert resp.status_code == 409
    assert resp.data["code"] == "ticket_closed"


def test_us07_nhan_ticket_cua_chinh_minh_lan_nua(api_as, agent):
    ticket = TicketFactory(in_progress=True, assignee=agent)

    resp = api_as(agent).post(url(ticket, "claim"))

    assert resp.status_code == 409
    assert resp.data["code"] == "ticket_already_claimed"


def test_us07_nhan_ticket_nguoi_khac_vua_nhan(api_as, agent, other_agent):
    ticket = TicketFactory()
    api_as(agent).post(url(ticket, "claim"))

    resp = api_as(other_agent).post(url(ticket, "claim"))

    # Ticket đã có người nhận nên không còn trong danh sách của nhanvien02 → 404.
    # Trường hợp hai request đến cùng lúc (409) được test ở test_services.py.
    assert resp.status_code == 404
    ticket.refresh_from_db()
    assert ticket.assignee == agent


# ---------------------------------------------------------------- US08: transition
def post_status(client, ticket, status):
    return client.post(url(ticket, "transition"), {"status": status}, format="json")


def test_us08_nhan_vien_bao_da_xu_ly(api_as, agent):
    ticket = TicketFactory(in_progress=True, assignee=agent)

    resp = post_status(api_as(agent), ticket, "resolved")

    assert resp.status_code == 200
    assert resp.data["status"] == "resolved"
    assert resp.data["resolved_at"] is not None


def test_us08_khach_dong_ticket(api_as, customer):
    ticket = TicketFactory(resolved=True, created_by=customer)

    resp = post_status(api_as(customer), ticket, "closed")

    assert resp.status_code == 200
    assert resp.data["status"] == "closed"


def test_us08_khach_mo_lai_ticket(api_as, customer, agent):
    ticket = TicketFactory(resolved=True, created_by=customer, assignee=agent)

    resp = post_status(api_as(customer), ticket, "in_progress")

    assert resp.status_code == 200
    assert resp.data["status"] == "in_progress"
    assert resp.data["assignee"] == agent.id
    assert resp.data["resolved_at"] is None


def test_us08_chuyen_khong_hop_le(api_as, manager):
    ticket = TicketFactory()

    resp = post_status(api_as(manager), ticket, "closed")

    assert resp.status_code == 409
    assert resp.data["code"] == "invalid_transition"
    assert resp.data["detail"] == "Không thể chuyển từ Mới sang Đã đóng"


def test_us08_ticket_da_dong(api_as, manager):
    resp = post_status(api_as(manager), TicketFactory(closed=True), "in_progress")

    assert resp.status_code == 409
    assert resp.data["code"] == "ticket_closed"


def test_us08_sai_nguoi_thuc_hien(api_as, manager):
    ticket = TicketFactory(in_progress=True)

    resp = post_status(api_as(manager), ticket, "resolved")

    assert resp.status_code == 403
    assert resp.data["code"] == "transition_not_allowed"


@pytest.mark.parametrize("body", [{"status": "abc"}, {}])
def test_us08_body_sai(api_as, manager, body):
    resp = api_as(manager).post(url(TicketFactory(), "transition"), body, format="json")

    assert resp.status_code == 400
    assert "status" in resp.data


def test_us08_khach_khong_doi_duoc_ticket_cua_nguoi_khac(api_as, customer):
    ticket = TicketFactory(resolved=True)  # của khách khác

    resp = post_status(api_as(customer), ticket, "closed")

    assert resp.status_code == 404
    ticket.refresh_from_db()
    assert ticket.status == S.RESOLVED
