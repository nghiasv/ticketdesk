"""Test tầng nghiệp vụ (services.py), viết từ kịch bản US06–US08."""

import threading

import pytest
from django.db import close_old_connections, connection

from apps.tickets.models import Ticket
from apps.tickets.services import (
    ALLOWED_TRANSITIONS,
    InvalidAssigneeError,
    InvalidTransitionError,
    TicketAlreadyClaimedError,
    TicketClosedError,
    TransitionNotAllowedError,
    assign_ticket,
    claim_ticket,
    transition_ticket,
)

from .factories import AgentFactory, TicketFactory, UserFactory

pytestmark = pytest.mark.django_db

S = Ticket.Status


# ---------------------------------------------------------------- US06: gán ticket
def test_assign_ticket_sets_agent_and_status():
    ticket = TicketFactory()  # Arrange
    agent = AgentFactory()

    result = assign_ticket(ticket.pk, agent)  # Act

    assert result.assignee == agent  # Assert
    assert result.status == Ticket.Status.IN_PROGRESS


def test_us06_gan_lai_cho_nhan_vien_khac(agent, other_agent):
    ticket = TicketFactory(in_progress=True, assignee=agent)

    result = assign_ticket(ticket.pk, other_agent)

    assert result.assignee == other_agent
    assert result.status == S.IN_PROGRESS


def test_cannot_assign_closed_ticket():
    ticket = TicketFactory(status=Ticket.Status.CLOSED)
    with pytest.raises(TicketClosedError):
        assign_ticket(ticket.pk, AgentFactory())


def test_us06_gan_ticket_da_dong_thi_ticket_khong_doi(agent):
    ticket = TicketFactory(closed=True)
    before = ticket.assignee_id

    with pytest.raises(TicketClosedError):
        assign_ticket(ticket.pk, agent)

    ticket.refresh_from_db()
    assert ticket.assignee_id == before


@pytest.mark.parametrize(
    "user_kwargs",
    [{"role": "customer"}, {"role": "manager"}, {"role": "agent", "is_active": False}],
    ids=["khach-hang", "quan-ly", "nhan-vien-da-nghi"],
)
def test_us06_chi_gan_duoc_cho_nhan_vien_dang_hoat_dong(user_kwargs):
    ticket = TicketFactory()

    with pytest.raises(InvalidAssigneeError):
        assign_ticket(ticket.pk, UserFactory(**user_kwargs))


# ---------------------------------------------------------------- US07: tự nhận
def test_us07_nhan_ticket_thanh_cong(agent):
    ticket = TicketFactory()

    result = claim_ticket(ticket.pk, agent)

    assert result.assignee == agent
    assert result.status == S.IN_PROGRESS


def test_us07_nhan_ticket_da_co_nguoi_nhan(agent, other_agent):
    ticket = TicketFactory()
    claim_ticket(ticket.pk, agent)

    with pytest.raises(TicketAlreadyClaimedError):
        claim_ticket(ticket.pk, other_agent)

    ticket.refresh_from_db()
    assert ticket.assignee == agent


def test_us07_khong_nhan_duoc_ticket_da_dong(agent):
    ticket = TicketFactory(closed=True)

    with pytest.raises(TicketClosedError):
        claim_ticket(ticket.pk, agent)


def test_us07_khach_hang_khong_nhan_duoc_ticket(customer):
    with pytest.raises(InvalidAssigneeError):
        claim_ticket(TicketFactory().pk, customer)


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="SQLite không có SELECT ... FOR UPDATE nên không kiểm tra được tranh chấp",
)
def test_us07_hai_nhan_vien_cung_nhan_mot_luc():
    """Kịch bản 2: hai request đến cùng lúc, chỉ một người nhận được.

    Cần transaction=True vì mỗi luồng dùng một kết nối DB riêng và phải thấy
    dữ liệu đã commit; select_for_update buộc luồng sau chờ luồng trước commit.
    """
    ticket = TicketFactory()
    agents = [AgentFactory(), AgentFactory()]
    barrier = threading.Barrier(2)
    results = {}

    def claim(agent):
        try:
            barrier.wait()  # hai luồng xuất phát cùng lúc
            claim_ticket(ticket.pk, agent)
            results[agent.pk] = "ok"
        except TicketAlreadyClaimedError:
            results[agent.pk] = "da_co_nguoi_nhan"
        finally:
            close_old_connections()

    threads = [threading.Thread(target=claim, args=(a,)) for a in agents]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results.values()) == ["da_co_nguoi_nhan", "ok"]
    ticket.refresh_from_db()
    winner = next(pk for pk, r in results.items() if r == "ok")
    assert ticket.assignee_id == winner


# ---------------------------------------------------------------- US08: chuyển trạng thái
def test_us08_nhan_vien_bao_da_xu_ly_ghi_thoi_diem(agent):
    ticket = TicketFactory(in_progress=True, assignee=agent)

    result = transition_ticket(ticket.pk, agent, S.RESOLVED)

    assert result.status == S.RESOLVED
    assert result.resolved_at is not None


def test_us08_khach_xac_nhan_va_dong_ticket(customer):
    ticket = TicketFactory(resolved=True, created_by=customer)

    result = transition_ticket(ticket.pk, customer, S.CLOSED)

    assert result.status == S.CLOSED
    assert result.resolved_at is not None  # giữ lại thời điểm xử lý xong


def test_us08_quan_ly_dong_ticket(manager):
    ticket = TicketFactory(resolved=True)

    assert transition_ticket(ticket.pk, manager, S.CLOSED).status == S.CLOSED


def test_us08_khach_mo_lai_giu_nguoi_phu_trach_va_xoa_resolved_at(customer, agent):
    ticket = TicketFactory(resolved=True, created_by=customer, assignee=agent)

    result = transition_ticket(ticket.pk, customer, S.IN_PROGRESS)

    assert result.status == S.IN_PROGRESS
    assert result.assignee == agent
    # Bắt buộc xoá, nếu không sẽ vi phạm CheckConstraint ticket_resolved_at_only_when_done
    assert result.resolved_at is None


def test_us08_chuyen_khong_hop_le_bao_loi_va_ticket_khong_doi(manager):
    ticket = TicketFactory()

    with pytest.raises(
        InvalidTransitionError, match="Không thể chuyển từ Mới sang Đã đóng"
    ):
        transition_ticket(ticket.pk, manager, S.CLOSED)

    ticket.refresh_from_db()
    assert ticket.status == S.NEW


@pytest.mark.parametrize("new_status", [S.NEW, S.IN_PROGRESS, S.RESOLVED, S.CLOSED])
def test_us08_ticket_da_dong_khong_doi_duoc_trang_thai(manager, new_status):
    ticket = TicketFactory(closed=True)

    with pytest.raises(TicketClosedError):
        transition_ticket(ticket.pk, manager, new_status)


# Bước chuyển hợp lệ nhưng sai người làm → TransitionNotAllowedError (API trả 403)
@pytest.mark.parametrize(
    ("trait", "new_status", "actor"),
    [
        ("in_progress", S.RESOLVED, "other_agent"),  # nhân viên không phụ trách
        ("in_progress", S.RESOLVED, "manager"),
        ("in_progress", S.RESOLVED, "owner"),  # khách không tự báo đã xử lý
        ("resolved", S.CLOSED, "assignee"),  # nhân viên không tự đóng
        ("resolved", S.CLOSED, "other_customer"),
        ("resolved", S.IN_PROGRESS, "manager"),  # chỉ khách được mở lại
        ("resolved", S.IN_PROGRESS, "assignee"),
    ],
)
def test_us08_sai_nguoi_thuc_hien(request, customer, agent, trait, new_status, actor):
    ticket = TicketFactory(created_by=customer, assignee=agent, **{trait: True})
    user = {"owner": customer, "assignee": agent}.get(actor) or request.getfixturevalue(
        actor
    )

    with pytest.raises(TransitionNotAllowedError):
        transition_ticket(ticket.pk, user, new_status)


def test_bang_chuyen_trang_thai_khop_tai_lieu_yeu_cau():
    """Bảng 3.2 tài liệu yêu cầu: chỉ có đúng 3 bước chuyển thủ công."""
    assert set(ALLOWED_TRANSITIONS) == {
        (S.IN_PROGRESS, S.RESOLVED),
        (S.RESOLVED, S.CLOSED),
        (S.RESOLVED, S.IN_PROGRESS),
    }
