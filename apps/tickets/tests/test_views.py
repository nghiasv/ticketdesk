"""Giao diện web (tuần 9): quyền giống API, thao tác qua services, HTMX trả partial."""

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from apps.tickets.forms import AssignForm
from apps.tickets.models import Comment, ExportJob, Ticket

from .factories import AgentFactory, CategoryFactory, CommentFactory, TicketFactory

pytestmark = pytest.mark.django_db

HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def login(client):
    def _login(user):
        client.force_login(user)
        return client

    return _login


def msgs(response) -> list[str]:
    return [str(m) for m in get_messages(response.wsgi_request)]


# ------------------------------------------------------------------ Danh sách + HTMX
class TestList:
    url = reverse("tickets:list")

    def test_chua_dang_nhap_ve_trang_login(self, client):
        response = client.get(self.url)
        assert response.status_code == 302
        assert reverse("login") in response.url

    def test_khach_chi_thay_ticket_cua_minh(self, login, customer, other_customer):
        mine = TicketFactory(created_by=customer)
        TicketFactory(created_by=other_customer)

        response = login(customer).get(self.url)

        assert list(response.context["ticket_list"]) == [mine]

    def test_nhan_vien_thay_ticket_cua_minh_va_chua_ai_nhan(
        self, login, agent, other_agent
    ):
        mine = TicketFactory(in_progress=True, assignee=agent)
        free = TicketFactory()
        TicketFactory(in_progress=True, assignee=other_agent)

        response = login(agent).get(self.url)

        assert set(response.context["ticket_list"]) == {mine, free}

    def test_tim_theo_tieu_de_va_ma(self, login, manager):
        printer = TicketFactory(title="Máy in tầng 3 hỏng")
        TicketFactory(title="Quên mật khẩu email")

        by_title = login(manager).get(self.url, {"q": "máy in"})
        by_code = login(manager).get(self.url, {"q": printer.code})

        assert list(by_title.context["ticket_list"]) == [printer]
        assert list(by_code.context["ticket_list"]) == [printer]

    def test_loc_theo_trang_thai_dung_lai_bo_loc_api(self, login, manager):
        TicketFactory()
        done = TicketFactory(resolved=True)

        response = login(manager).get(self.url, {"status": "resolved"})

        assert list(response.context["ticket_list"]) == [done]
        assert response.context["is_filtered"] is True

    def test_htmx_chi_tra_phan_ket_qua(self, login, manager):
        TicketFactory(title="Máy in tầng 3 hỏng")

        response = login(manager).get(self.url, {"q": "máy in"}, **HTMX)

        assert response.templates[0].name == ("tickets/partials/ticket_results.html")
        assert b"<html" not in response.content
        assert "HX-Request" in response["Vary"]

    def test_khong_htmx_tra_ca_trang(self, login, manager):
        response = login(manager).get(self.url)
        assert response.templates[0].name == "tickets/ticket_list.html"

    def test_bam_back_htmx_xin_ca_trang(self, login, manager):
        response = login(manager).get(
            self.url, HTTP_HX_REQUEST="true", HTTP_HX_HISTORY_RESTORE_REQUEST="true"
        )
        assert response.templates[0].name == "tickets/ticket_list.html"

    def test_phan_trang_giu_bo_loc(self, login, manager):
        TicketFactory.create_batch(21, priority=Ticket.Priority.HIGH)

        response = login(manager).get(self.url, {"priority": 3})

        assert b"priority=3&amp;page=2" in response.content

    def test_quan_ly_co_nut_xuat_excel_khach_khong_co(self, login, manager, customer):
        assert b"Xu\xe1\xba\xa5t Excel" in login(manager).get(self.url).content
        assert b"Xu\xe1\xba\xa5t Excel" not in login(customer).get(self.url).content


# ------------------------------------------------------------------ Chi tiết
class TestDetail:
    def url(self, ticket):
        return reverse("tickets:detail", args=[ticket.pk])

    def test_khach_khong_xem_duoc_ticket_nguoi_khac(self, login, customer):
        response = login(customer).get(self.url(TicketFactory()))
        assert response.status_code == 404

    def test_nhan_vien_thay_nut_nhan_ticket_chua_ai_nhan(self, login, agent):
        response = login(agent).get(self.url(TicketFactory()))

        assert response.context["can_claim"] is True
        assert response.context["transitions"] == []

    def test_nhan_vien_phu_trach_thay_nut_da_xu_ly(self, login, agent):
        ticket = TicketFactory(in_progress=True, assignee=agent)

        response = login(agent).get(self.url(ticket))

        assert response.context["transitions"] == [Ticket.Status.RESOLVED]
        assert "Đánh dấu đã xử lý".encode() in response.content

    def test_khach_thay_nut_dong_va_mo_lai_khi_da_xu_ly(self, login, customer):
        ticket = TicketFactory(resolved=True, created_by=customer)

        response = login(customer).get(self.url(ticket))

        assert set(response.context["transitions"]) == {
            Ticket.Status.CLOSED,
            Ticket.Status.IN_PROGRESS,
        }
        assert response.context["can_assign"] is False

    def test_quan_ly_thay_form_giao_viec(self, login, manager):
        response = login(manager).get(self.url(TicketFactory()))

        assert response.context["can_assign"] is True
        assert "assign_form" in response.context

    def test_ticket_da_dong_khong_con_thao_tac(self, login, manager):
        response = login(manager).get(self.url(TicketFactory(closed=True)))

        assert response.context["can_assign"] is False
        assert response.context["transitions"] == []

    def test_khach_khong_thay_ghi_chu_noi_bo(self, login, customer, agent):
        ticket = TicketFactory(created_by=customer)
        CommentFactory(ticket=ticket, author=agent, content="Công khai")
        CommentFactory(ticket=ticket, author=agent, content="Bí mật", is_internal=True)

        response = login(customer).get(self.url(ticket))

        assert "Công khai".encode() in response.content
        assert "Bí mật".encode() not in response.content


# ------------------------------------------------------------------ Thao tác nghiệp vụ
class TestActions:
    def test_quan_ly_giao_viec(self, login, manager, agent):
        ticket = TicketFactory()

        response = login(manager).post(
            reverse("tickets:assign", args=[ticket.pk]), {"assignee": agent.pk}
        )

        assert response.status_code == 302
        ticket.refresh_from_db()
        assert ticket.assignee == agent
        assert ticket.status == Ticket.Status.IN_PROGRESS

    def test_giao_viec_khong_chon_nhan_vien(self, login, manager):
        ticket = TicketFactory()

        response = login(manager).post(reverse("tickets:assign", args=[ticket.pk]), {})

        assert "Vui lòng chọn nhân viên hỗ trợ." in msgs(response)
        ticket.refresh_from_db()
        assert ticket.assignee is None

    @pytest.mark.parametrize("who", ["customer", "agent"])
    def test_chi_quan_ly_duoc_giao_viec(self, login, request, who, agent):
        ticket = TicketFactory()
        user = request.getfixturevalue(who)
        if who == "customer":
            ticket = TicketFactory(created_by=user)

        response = login(user).post(
            reverse("tickets:assign", args=[ticket.pk]), {"assignee": agent.pk}
        )

        assert response.status_code == 403

    def test_nhan_vien_nhan_ticket(self, login, agent):
        ticket = TicketFactory()

        login(agent).post(reverse("tickets:claim", args=[ticket.pk]))

        ticket.refresh_from_db()
        assert ticket.assignee == agent

    def test_nhan_ticket_da_co_nguoi_bao_loi(self, login, agent, other_agent):
        # Nhân viên A mở trang lúc ticket còn trống, B nhận trước, A bấm sau
        ticket = TicketFactory()
        Ticket.objects.filter(pk=ticket.pk).update(
            assignee=other_agent, status=Ticket.Status.IN_PROGRESS
        )

        response = login(agent).post(reverse("tickets:claim", args=[ticket.pk]))

        # Ticket của người khác không còn trong phạm vi nhìn thấy của A -> 404
        assert response.status_code == 404

    def test_nhan_vien_bao_da_xu_ly(self, login, agent):
        ticket = TicketFactory(in_progress=True, assignee=agent)

        response = login(agent).post(
            reverse("tickets:transition", args=[ticket.pk]), {"status": "resolved"}
        )

        ticket.refresh_from_db()
        assert ticket.status == Ticket.Status.RESOLVED
        assert ticket.resolved_at is not None
        assert response.url == reverse("tickets:detail", args=[ticket.pk])

    def test_chuyen_trang_thai_khong_duoc_phep_bao_loi(self, login, customer):
        ticket = TicketFactory(created_by=customer)

        response = login(customer).post(
            reverse("tickets:transition", args=[ticket.pk]), {"status": "closed"}
        )

        assert response.status_code == 302
        assert any("Không thể chuyển" in m for m in msgs(response))
        ticket.refresh_from_db()
        assert ticket.status == Ticket.Status.NEW

    def test_trang_thai_rac_bao_loi(self, login, manager):
        ticket = TicketFactory(resolved=True)

        response = login(manager).post(
            reverse("tickets:transition", args=[ticket.pk]), {"status": "xyz"}
        )

        assert "Trạng thái không hợp lệ." in msgs(response)

    def test_get_vao_url_thao_tac_bi_tu_choi(self, login, agent):
        ticket = TicketFactory()
        response = login(agent).get(reverse("tickets:claim", args=[ticket.pk]))
        assert response.status_code == 405


# ------------------------------------------------------------------ Bình luận
class TestComments:
    def url(self, ticket):
        return reverse("tickets:comment", args=[ticket.pk])

    def test_htmx_them_binh_luan_tra_lai_khung_binh_luan(self, login, customer):
        ticket = TicketFactory(created_by=customer)

        response = login(customer).post(
            self.url(ticket), {"content": "Vẫn chưa được ạ"}, **HTMX
        )

        assert response.status_code == 200
        assert response.templates[0].name == "tickets/partials/comments.html"
        assert "Vẫn chưa được ạ".encode() in response.content
        assert ticket.comments.get().author == customer

    def test_khong_co_js_thi_chuyen_ve_trang_chi_tiet(self, login, customer):
        ticket = TicketFactory(created_by=customer)

        response = login(customer).post(self.url(ticket), {"content": "Xin chào"})

        assert response.status_code == 302
        assert response.url.endswith("#comments")

    def test_binh_luan_rong_bao_loi(self, login, customer):
        ticket = TicketFactory(created_by=customer)

        response = login(customer).post(self.url(ticket), {"content": "   "}, **HTMX)

        assert "không được để trống".encode() in response.content
        assert not Comment.objects.exists()

    def test_khach_khong_tao_duoc_ghi_chu_noi_bo(self, login, customer):
        ticket = TicketFactory(created_by=customer)

        login(customer).post(
            self.url(ticket), {"content": "Thử", "is_internal": "on"}, **HTMX
        )

        assert ticket.comments.get().is_internal is False

    def test_nhan_vien_tao_ghi_chu_noi_bo(self, login, agent):
        ticket = TicketFactory(in_progress=True, assignee=agent)

        login(agent).post(
            self.url(ticket), {"content": "Đã báo IT", "is_internal": "on"}, **HTMX
        )

        assert ticket.comments.get().is_internal is True

    def test_khong_binh_luan_duoc_ticket_khong_xem_duoc(self, login, customer):
        response = login(customer).post(self.url(TicketFactory()), {"content": "Hi"})
        assert response.status_code == 404


# ------------------------------------------------------------------ Tạo / sửa / xoá
class TestCreateUpdateDelete:
    def test_khach_tao_ticket(self, login, customer):
        category = CategoryFactory()

        response = login(customer).post(
            reverse("tickets:create"),
            {
                "title": "Không vào được wifi",
                "description": "Từ sáng nay",
                "category": category.pk,
                "priority": 2,
            },
        )

        ticket = Ticket.objects.get()
        assert ticket.created_by == customer
        assert response.url == reverse("tickets:detail", args=[ticket.pk])

    def test_tieu_de_qua_ngan_giong_api(self, login, customer):
        response = login(customer).post(
            reverse("tickets:create"),
            {"title": "abc", "description": "x", "category": CategoryFactory().pk},
        )

        assert response.status_code == 200
        assert "Tiêu đề tối thiểu 5 kí tự" in response.context["form"].errors["title"]

    def test_danh_muc_da_an_khong_hien(self, login, customer):
        CategoryFactory(name="Đang dùng")
        CategoryFactory(name="Đã ẩn", is_active=False)

        response = login(customer).get(reverse("tickets:create"))

        names = [c.name for c in response.context["form"].fields["category"].queryset]
        assert names == ["Đang dùng"]

    @pytest.mark.parametrize("who", ["agent", "manager"])
    def test_chi_khach_hang_tao_ticket(self, login, request, who):
        response = login(request.getfixturevalue(who)).get(reverse("tickets:create"))
        assert response.status_code == 403

    def test_khach_sua_ticket_con_moi(self, login, customer):
        ticket = TicketFactory(created_by=customer)

        response = login(customer).get(reverse("tickets:update", args=[ticket.pk]))

        assert response.status_code == 200

    def test_khong_sua_duoc_khi_da_co_nguoi_xu_ly(self, login, customer):
        ticket = TicketFactory(in_progress=True, created_by=customer)

        response = login(customer).get(reverse("tickets:update", args=[ticket.pk]))

        assert response.status_code == 403

    def test_form_sua_khong_doi_duoc_trang_thai(self, login, customer, agent):
        ticket = TicketFactory(created_by=customer)

        login(customer).post(
            reverse("tickets:update", args=[ticket.pk]),
            {
                "title": "Tiêu đề mới đây",
                "description": "Mô tả",
                "category": ticket.category_id,
                "priority": 2,
                "status": "closed",
                "assignee": agent.pk,
            },
        )

        ticket.refresh_from_db()
        assert ticket.title == "Tiêu đề mới đây"
        assert ticket.status == Ticket.Status.NEW
        assert ticket.assignee is None

    def test_chi_quan_ly_xoa_duoc(self, login, customer, manager):
        ticket = TicketFactory(created_by=customer)
        url = reverse("tickets:delete", args=[ticket.pk])

        assert login(customer).post(url).status_code == 403
        assert login(manager).post(url).status_code == 302
        assert not Ticket.objects.filter(pk=ticket.pk).exists()


# ------------------------------------------------------------------ Xuất Excel từ web
class TestExportFromWeb:
    @pytest.fixture(autouse=True)
    def media_tmp(self, settings, tmp_path):
        settings.MEDIA_ROOT = tmp_path

    def test_bam_xuat_excel_hien_dang_tao(self, login, manager):
        response = login(manager).post(
            reverse("tickets:export"), {"status": "new"}, **HTMX
        )

        job = ExportJob.objects.get()
        assert job.filters == {"status": "new"}
        assert "Đang tạo báo cáo".encode() in response.content
        # Khối "đang tạo" tự hỏi lại trạng thái
        assert reverse("tickets:export-status", args=[job.pk]).encode() in (
            response.content
        )

    def test_xong_thi_co_nut_tai_ve(
        self, login, manager, django_capture_on_commit_callbacks
    ):
        TicketFactory()
        client = login(manager)
        with django_capture_on_commit_callbacks(execute=True):
            client.post(reverse("tickets:export"), {}, **HTMX)
        job = ExportJob.objects.get()

        response = client.get(reverse("tickets:export-status", args=[job.pk]), **HTMX)

        assert "Tải về".encode() in response.content
        assert reverse("export-download", args=[job.pk]).encode() in response.content

    def test_bo_loc_sai(self, login, manager):
        response = login(manager).post(reverse("tickets:export"), {"status": "abc"})

        assert "Bộ lọc không hợp lệ".encode() in response.content
        assert not ExportJob.objects.exists()

    def test_khong_xem_duoc_trang_thai_cua_nguoi_khac(self, login, manager):
        from .factories import ManagerFactory

        job = ExportJob.objects.create(created_by=ManagerFactory())

        response = login(manager).get(reverse("tickets:export-status", args=[job.pk]))

        assert response.status_code == 404

    def test_nhan_vien_khong_xuat_duoc(self, login, agent):
        assert login(agent).post(reverse("tickets:export")).status_code == 403


def test_o_giao_cho_hien_ho_ten_nhan_vien():
    co_ten = AgentFactory(first_name="Bình", last_name="Trần")
    chua_co_ten = AgentFactory(first_name="", last_name="")
    field = AssignForm().fields["assignee"]

    labels = {label for _, label in field.choices}

    assert co_ten.get_full_name() in labels
    assert chua_co_ten.username in labels  # chưa có họ tên thì hiện username
