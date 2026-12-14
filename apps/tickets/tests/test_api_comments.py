"""Test API bình luận (US09) và danh mục."""

import pytest

from apps.tickets.models import Comment

from .factories import CategoryFactory, CommentFactory, TicketFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def ticket(customer, agent):
    return TicketFactory(in_progress=True, created_by=customer, assignee=agent)


def comments_url(ticket):
    return f"/api/tickets/{ticket.pk}/comments/"


# ---------------------------------------------------------------- US09: bình luận
@pytest.mark.parametrize("writer", ["customer", "agent"])
def test_us09_binh_luan_cong_khai_ca_hai_ben_deu_thay(
    request, api_as, ticket, customer, agent, writer
):
    author = request.getfixturevalue(writer)

    resp = api_as(author).post(
        comments_url(ticket), {"content": "Máy vẫn còn lỗi"}, format="json"
    )

    assert resp.status_code == 201
    for viewer in (customer, agent):
        results = api_as(viewer).get(comments_url(ticket)).data["results"]
        assert [c["content"] for c in results] == ["Máy vẫn còn lỗi"]
        # kèm tên người viết và thời gian
        assert results[0]["author"] == author.username
        assert results[0]["created_at"]


def test_us09_ghi_chu_noi_bo_khach_khong_thay(api_as, ticket, customer, agent, manager):
    CommentFactory(ticket=ticket, author=customer, content="Công khai")
    api_as(agent).post(
        comments_url(ticket),
        {"content": "Nội bộ: đã thay hộp mực", "is_internal": True},
        format="json",
    )

    assert api_as(agent).get(comments_url(ticket)).data["count"] == 2
    assert api_as(manager).get(comments_url(ticket)).data["count"] == 2
    seen = api_as(customer).get(comments_url(ticket)).data["results"]
    assert [c["content"] for c in seen] == ["Công khai"]


def test_us09_khach_khong_tao_duoc_ghi_chu_noi_bo(api_as, ticket, customer):
    resp = api_as(customer).post(
        comments_url(ticket), {"content": "x", "is_internal": True}, format="json"
    )

    assert resp.status_code == 403
    assert resp.data["code"] == "internal_comment_forbidden"
    assert not Comment.objects.exists()


@pytest.mark.parametrize("content", ["", "   "])
def test_us09_binh_luan_trong(api_as, ticket, customer, content):
    resp = api_as(customer).post(
        comments_url(ticket), {"content": content}, format="json"
    )

    assert resp.status_code == 400
    assert "content" in resp.data
    assert not Comment.objects.exists()


def test_us09_binh_luan_theo_thu_tu_thoi_gian(api_as, ticket, customer):
    for text in ("một", "hai", "ba"):
        CommentFactory(ticket=ticket, author=customer, content=text)

    results = api_as(customer).get(comments_url(ticket)).data["results"]

    assert [c["content"] for c in results] == ["một", "hai", "ba"]


def test_idor_khong_doc_khong_gui_binh_luan_ticket_nguoi_khac(
    api_as, ticket, other_customer
):
    client = api_as(other_customer)

    assert client.get(comments_url(ticket)).status_code == 404
    resp = client.post(comments_url(ticket), {"content": "chen vao"}, format="json")
    assert resp.status_code == 404
    assert not Comment.objects.exists()


def test_binh_luan_khong_bi_n_cong_1(
    api_as, ticket, agent, django_assert_max_num_queries
):
    CommentFactory.create_batch(15, ticket=ticket)

    # lấy ticket + đếm + lấy bình luận kèm tác giả, không tăng theo số bình luận
    with django_assert_max_num_queries(3):
        api_as(agent).get(comments_url(ticket))


def test_binh_luan_can_dang_nhap(api, ticket):
    assert api.get(comments_url(ticket)).status_code == 401


# ---------------------------------------------------------------- Danh mục
def test_danh_muc_chi_tra_danh_muc_dang_dung(api_as, customer):
    CategoryFactory(name="Mạng")
    CategoryFactory(name="Phần cứng")
    CategoryFactory(name="Máy fax", is_active=False)

    resp = api_as(customer).get("/api/categories/")

    assert resp.status_code == 200
    assert [c["name"] for c in resp.data] == ["Mạng", "Phần cứng"]


def test_danh_muc_can_dang_nhap(api):
    assert api.get("/api/categories/").status_code == 401
