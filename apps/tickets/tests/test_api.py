"""Test API ticket: xác thực, danh sách theo vai trò, tạo ticket (US04, US05)."""

import pytest
from rest_framework_simplejwt.tokens import RefreshToken

from apps.tickets.models import Ticket

from .factories import PASSWORD, CategoryFactory, TicketFactory, UserFactory

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------- Xác thực JWT
def test_create_ticket_requires_login(api):
    resp = api.post("/api/tickets/", {"title": "Máy in hỏng"})
    assert resp.status_code == 401


def test_dang_nhap_lay_token_roi_goi_api(api, customer):
    resp = api.post(
        "/api/auth/token/",
        {"username": customer.username, "password": PASSWORD},
        format="json",
    )
    assert resp.status_code == 200
    assert set(resp.data) == {"access", "refresh"}

    api.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    assert api.get("/api/tickets/").status_code == 200


def test_dang_nhap_sai_mat_khau(api, customer):
    resp = api.post(
        "/api/auth/token/",
        {"username": customer.username, "password": "sai"},
        format="json",
    )
    assert resp.status_code == 401


def test_refresh_token_cap_access_token_moi(api, customer):
    refresh = RefreshToken.for_user(customer)

    resp = api.post(
        "/api/auth/token/refresh/", {"refresh": str(refresh)}, format="json"
    )

    assert resp.status_code == 200
    assert "access" in resp.data


def test_token_gia_bi_tu_choi(api):
    api.credentials(HTTP_AUTHORIZATION="Bearer abc.def.ghi")
    assert api.get("/api/tickets/").status_code == 401


# ---------------------------------------------------------------- US05: danh sách
def test_customer_only_sees_own_tickets(api_as):
    me, other = UserFactory(), UserFactory()
    TicketFactory.create_batch(2, created_by=me)
    TicketFactory(created_by=other)

    resp = api_as(me).get("/api/tickets/")

    assert resp.status_code == 200
    assert resp.data["count"] == 2


def test_us05_nhan_vien_thay_ticket_cua_minh_va_ticket_chua_ai_nhan(
    api_as, agent, other_agent
):
    mine = TicketFactory(in_progress=True, assignee=agent)
    free = TicketFactory()
    TicketFactory(in_progress=True, assignee=other_agent)  # không được thấy

    resp = api_as(agent).get("/api/tickets/")

    assert {t["id"] for t in resp.data["results"]} == {mine.id, free.id}


def test_us05_quan_ly_thay_tat_ca(api_as, manager, agent):
    TicketFactory.create_batch(2)
    TicketFactory(in_progress=True, assignee=agent)

    assert api_as(manager).get("/api/tickets/").data["count"] == 3


def test_us05_loc_theo_trang_thai(api_as, manager):
    TicketFactory.create_batch(5)
    TicketFactory.create_batch(8, in_progress=True)

    resp = api_as(manager).get("/api/tickets/?status=new")

    assert resp.data["count"] == 5
    assert {t["status"] for t in resp.data["results"]} == {"new"}


def test_us05_phan_trang_20_ticket_moi_nhat_truoc(api_as, manager):
    TicketFactory.create_batch(45)

    resp = api_as(manager).get("/api/tickets/")

    assert resp.data["count"] == 45
    assert len(resp.data["results"]) == 20
    assert resp.data["next"] is not None
    created = [t["created_at"] for t in resp.data["results"]]
    assert created == sorted(created, reverse=True)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("priority=3", 1),
        ("sla_breached=true", 1),
        ("search=máy in", 1),
    ],
)
def test_us05_cac_bo_loc_khac(api_as, manager, query, expected):
    TicketFactory(priority=3, is_sla_breached=True, title="Máy in kẹt giấy")
    TicketFactory(priority=1, title="Quên mật khẩu email")

    assert api_as(manager).get(f"/api/tickets/?{query}").data["count"] == expected


def test_us05_loc_theo_nguoi_xu_ly(api_as, manager, agent):
    TicketFactory(in_progress=True, assignee=agent)
    TicketFactory(in_progress=True)

    assert api_as(manager).get(f"/api/tickets/?assignee={agent.id}").data["count"] == 1


def test_us05_sap_xep_theo_uu_tien(api_as, manager):
    for p in (1, 3, 2):
        TicketFactory(priority=p)

    resp = api_as(manager).get("/api/tickets/?ordering=-priority")

    assert [t["priority"] for t in resp.data["results"]] == [3, 2, 1]


def test_us05_khach_xem_chi_tiet_ticket_cua_minh(api_as, customer):
    ticket = TicketFactory(created_by=customer)

    resp = api_as(customer).get(f"/api/tickets/{ticket.pk}/")

    assert resp.status_code == 200
    assert resp.data["code"] == f"TD-{ticket.pk}"
    assert resp.data["status_display"] == "Mới"


@pytest.mark.parametrize("trait", [{}, {"in_progress": True}])
def test_us05_nhan_vien_xem_chi_tiet_ticket_duoc_phep(api_as, agent, trait):
    # ticket chưa ai nhận, hoặc ticket đang do chính nhân viên này phụ trách
    extra = {"assignee": agent} if trait else {}
    ticket = TicketFactory(**trait, **extra)

    assert api_as(agent).get(f"/api/tickets/{ticket.pk}/").status_code == 200


def test_customer_cannot_read_others_ticket(api_as):
    ticket = TicketFactory()
    assert api_as(UserFactory()).get(f"/api/tickets/{ticket.pk}/").status_code == 404


def test_us05_nhan_vien_khong_xem_duoc_ticket_da_gan_cho_nguoi_khac(
    api_as, agent, other_agent
):
    ticket = TicketFactory(in_progress=True, assignee=other_agent)

    assert api_as(agent).get(f"/api/tickets/{ticket.pk}/").status_code == 404


def test_danh_sach_khong_bi_n_cong_1(api_as, manager, django_assert_max_num_queries):
    TicketFactory.create_batch(20, in_progress=True)

    # đếm tổng + lấy trang có JOIN, không tăng theo số ticket
    with django_assert_max_num_queries(3):
        api_as(manager).get("/api/tickets/")


# ---------------------------------------------------------------- US04: tạo ticket
@pytest.fixture
def ticket_body():
    return {
        "title": "Máy in tầng 3 không in được",
        "description": "Bấm in thì báo kẹt giấy",
        "priority": 2,
        "category": CategoryFactory().id,
    }


def test_us04_tao_ticket_thanh_cong(api_as, customer, ticket_body):
    resp = api_as(customer).post("/api/tickets/", ticket_body)

    assert resp.status_code == 201
    assert resp.data["status"] == Ticket.Status.NEW
    assert resp.data["code"] == f"TD-{resp.data['id']}"
    assert resp.data["created_by"] == customer.username
    # And: khách thấy ticket ở đầu danh sách của mình
    first = api_as(customer).get("/api/tickets/").data["results"][0]
    assert first["id"] == resp.data["id"]


def test_us04_khong_tu_dat_duoc_truong_read_only(api_as, customer, agent, ticket_body):
    resp = api_as(customer).post(
        "/api/tickets/",
        {**ticket_body, "status": "closed", "assignee": agent.id},
        format="json",
    )

    assert resp.status_code == 201
    assert resp.data["status"] == "new"
    assert resp.data["assignee"] is None


@pytest.mark.parametrize("missing", ["title", "description", "category"])
def test_us04_thieu_thong_tin_bat_buoc(api_as, customer, ticket_body, missing):
    del ticket_body[missing]

    resp = api_as(customer).post("/api/tickets/", ticket_body)

    assert resp.status_code == 400
    assert missing in resp.data  # chỉ rõ ô còn thiếu
    assert not Ticket.objects.exists()


def test_us04_tieu_de_qua_ngan(api_as, customer, ticket_body):
    resp = api_as(customer).post("/api/tickets/", {**ticket_body, "title": "abc"})

    assert resp.status_code == 400
    assert "title" in resp.data


@pytest.mark.parametrize("role", ["agent", "manager"])
def test_us04_nhan_vien_va_quan_ly_khong_tao_ticket(api_as, ticket_body, role):
    resp = api_as(UserFactory(role=role)).post("/api/tickets/", ticket_body)

    assert resp.status_code == 403


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_khong_sua_xoa_ticket_qua_api(api_as, manager, method):
    ticket = TicketFactory()

    resp = getattr(api_as(manager), method)(f"/api/tickets/{ticket.pk}/", {})

    assert resp.status_code == 405
