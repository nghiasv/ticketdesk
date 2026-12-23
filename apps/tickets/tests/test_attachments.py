"""Đính kèm tệp vào ticket (US11)."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.tickets.attachments import MAX_SIZE
from apps.tickets.models import Attachment, TicketEvent

from .factories import TicketFactory
from .test_views import msgs

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
PDF = b"%PDF-1.7\n" + b"x" * 100
EXE = b"MZ\x90\x00" + b"\x00" * 100


@pytest.fixture(autouse=True)
def media_tmp(settings, tmp_path):
    # Tệp tải lên ghi vào thư mục tạm, không làm bẩn thư mục media/ thật
    settings.MEDIA_ROOT = tmp_path


def upload(client, ticket, name, content, content_type="application/octet-stream"):
    return client.post(
        reverse("tickets:attachment-create", args=[ticket.pk]),
        {"file": SimpleUploadedFile(name, content, content_type=content_type)},
    )


# ---------------------------------------------------- Kịch bản 1: thành công
def test_us11_khach_dinh_kem_anh_hien_ten_va_dung_luong(client, customer):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)

    response = upload(client, ticket, "Man hinh.PNG", PNG)

    assert response.status_code == 302
    attachment = ticket.attachments.get()
    assert attachment.original_name == "Man hinh.PNG"
    assert attachment.size == len(PNG)
    assert attachment.content_type == "image/png"
    assert attachment.uploaded_by == customer
    # Tên lưu trên đĩa là ngẫu nhiên, không dùng tên khách đặt
    assert "Man hinh" not in attachment.file.name
    assert attachment.file.name.endswith(".png")

    page = client.get(reverse("tickets:detail", args=[ticket.pk]))
    html = page.content.decode()
    assert "Man hinh.PNG" in html
    assert "108\xa0byte" in html  # filesizeformat dùng khoảng trắng không ngắt


def test_us11_dinh_kem_ghi_lich_su(client, customer):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)

    upload(client, ticket, "loi.pdf", PDF)

    event = ticket.events.first()
    assert event.kind == TicketEvent.Kind.ATTACHMENT_ADDED
    assert event.actor == customer
    assert event.changes[0]["new"] == "loi.pdf"


def test_us11_tai_ve_dung_ten_goc(client, customer):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)
    upload(client, ticket, "bao-cao.pdf", PDF)
    attachment = ticket.attachments.get()

    response = client.get(
        reverse("tickets:attachment-download", args=[ticket.pk, attachment.pk])
    )

    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert 'attachment; filename="bao-cao.pdf"' in response["Content-Disposition"]
    assert b"".join(response.streaming_content) == PDF


# ------------------------------------------- Kịch bản 2: loại tệp không hỗ trợ
@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("setup.exe", EXE),
        ("setup.png", EXE),  # đổi đuôi nhưng nội dung vẫn là chương trình
        ("anh.jpg", PNG),  # đuôi không khớp nội dung
    ],
)
def test_us11_tu_choi_tep_khong_ho_tro(client, customer, name, content):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)

    response = upload(client, ticket, name, content)

    assert msgs(response) == ["Loại tệp không được hỗ trợ"]
    assert not Attachment.objects.exists()


# ------------------------------------------------------- Kịch bản 3: quá lớn
def test_us11_tu_choi_tep_qua_10mb(client, customer):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)

    response = upload(client, ticket, "lon.pdf", PDF + b"x" * MAX_SIZE)

    assert msgs(response) == ["Tệp vượt quá 10 MB"]
    assert not Attachment.objects.exists()


def test_us11_dung_10mb_van_nhan(client, customer):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)

    upload(client, ticket, "vua.pdf", PDF + b"x" * (MAX_SIZE - len(PDF)))

    assert ticket.attachments.get().size == MAX_SIZE


def test_us11_khong_dinh_kem_vao_ticket_da_dong(client, customer):
    ticket = TicketFactory(created_by=customer, closed=True)
    client.force_login(customer)

    response = upload(client, ticket, "anh.png", PNG)

    assert len(msgs(response)) == 1
    assert not Attachment.objects.exists()


# --------------------------------------- Kịch bản 4: chỉ người liên quan tải được
def test_us11_khach_khac_khong_tai_duoc(client, customer, other_customer, api_as):
    ticket = TicketFactory(created_by=customer)
    client.force_login(customer)
    upload(client, ticket, "rieng-tu.pdf", PDF)
    attachment = ticket.attachments.get()

    client.force_login(other_customer)
    web = client.get(
        reverse("tickets:attachment-download", args=[ticket.pk, attachment.pk])
    )
    api = api_as(other_customer).get(
        f"/api/tickets/{ticket.pk}/attachments/{attachment.pk}/download/"
    )
    upload_other = upload(client, ticket, "chen.pdf", PDF)

    assert web.status_code == 404
    assert api.status_code == 404
    assert upload_other.status_code == 404
    assert ticket.attachments.count() == 1


def test_us11_khong_tai_tep_qua_ticket_khac(client, customer):
    """Đổi số ticket trên URL thành ticket khác của chính mình cũng không lấy được."""
    ticket = TicketFactory(created_by=customer)
    other_ticket = TicketFactory(created_by=customer)
    client.force_login(customer)
    upload(client, ticket, "a.pdf", PDF)
    attachment = ticket.attachments.get()

    response = client.get(
        reverse("tickets:attachment-download", args=[other_ticket.pk, attachment.pk])
    )

    assert response.status_code == 404


# ---------------------------------------------------------------------- API
def test_us11_api_tai_len_va_liet_ke(api_as, customer):
    ticket = TicketFactory(created_by=customer)
    client = api_as(customer)
    url = f"/api/tickets/{ticket.pk}/attachments/"

    created = client.post(
        url,
        {"file": SimpleUploadedFile("anh.png", PNG, content_type="image/png")},
        format="multipart",
    )
    listed = client.get(url)

    assert created.status_code == 201
    assert created.data["original_name"] == "anh.png"
    assert created.data["size"] == len(PNG)
    assert listed.status_code == 200
    rows = listed.data  # danh sách tệp ngắn, không phân trang
    assert [r["original_name"] for r in rows] == ["anh.png"]

    download = client.get(rows[0]["download_url"])
    assert download.status_code == 200
    assert b"".join(download.streaming_content) == PNG


def test_us11_api_tu_choi_tep_khong_ho_tro(api_as, customer):
    ticket = TicketFactory(created_by=customer)

    response = api_as(customer).post(
        f"/api/tickets/{ticket.pk}/attachments/",
        {"file": SimpleUploadedFile("setup.exe", EXE)},
        format="multipart",
    )

    assert response.status_code == 400
    assert response.data["code"] == "unsupported_file_type"
    assert response.data["file"] == ["Loại tệp không được hỗ trợ"]


def test_us11_api_tep_qua_lon_tra_413(api_as, customer):
    ticket = TicketFactory(created_by=customer)

    response = api_as(customer).post(
        f"/api/tickets/{ticket.pk}/attachments/",
        {"file": SimpleUploadedFile("lon.pdf", PDF + b"x" * MAX_SIZE)},
        format="multipart",
    )

    assert response.status_code == 413
    assert response.data == {"file": ["Tệp vượt quá 10 MB"], "code": "file_too_large"}
    assert not Attachment.objects.exists()


def test_us11_api_ticket_da_dong_tra_409(api_as, customer):
    ticket = TicketFactory(created_by=customer, closed=True)

    response = api_as(customer).post(
        f"/api/tickets/{ticket.pk}/attachments/",
        {"file": SimpleUploadedFile("anh.png", PNG)},
        format="multipart",
    )

    assert response.status_code == 409
    assert response.data["code"] == "ticket_closed"
