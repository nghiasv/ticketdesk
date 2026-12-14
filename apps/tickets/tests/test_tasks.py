"""Tác vụ nền tuần 8: email thông báo (US12), cập nhật quá hạn SLA (US14), cache thống kê.

Test chạy Celery ở chế độ eager (settings/test.py) nên task chạy ngay trong tiến trình.
Email được gửi qua transaction.on_commit, mà test chạy trong transaction không bao giờ
commit, nên phải bọc bằng django_capture_on_commit_callbacks(execute=True).
"""

from datetime import timedelta
from smtplib import SMTPException
from unittest import mock

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.tickets import services
from apps.tickets.models import Ticket
from apps.tickets.tasks import send_ticket_email, update_sla_breaches

from .factories import AgentFactory, CategoryFactory, TicketFactory, UserFactory

pytestmark = pytest.mark.django_db


def _age(ticket: Ticket, hours: float) -> Ticket:
    """Đẩy created_at về quá khứ (auto_now_add không cho gán khi tạo)."""
    Ticket.objects.filter(pk=ticket.pk).update(
        created_at=timezone.now() - timedelta(hours=hours)
    )
    ticket.refresh_from_db()
    return ticket


# ------------------------------------------------------------------ Email US12
class TestTicketEmails:
    def test_tao_ticket_gui_email_cho_khach(
        self, customer, api_as, django_capture_on_commit_callbacks
    ):
        category = CategoryFactory()
        with django_capture_on_commit_callbacks(execute=True):
            response = api_as(customer).post(
                "/api/tickets/",
                {
                    "title": "Máy in hỏng",
                    "description": "Không in được",
                    "category": category.pk,
                },
                format="json",
            )
        assert response.status_code == 201
        ticket = Ticket.objects.get()

        assert len(mail.outbox) == 1
        email = mail.outbox[0]
        assert email.to == [customer.email]
        assert ticket.code in email.subject
        assert f"/tickets/{ticket.pk}/" in email.body

    def test_khong_gui_email_khi_transaction_rollback(
        self, customer, django_capture_on_commit_callbacks
    ):
        # Callback on_commit chỉ chạy khi commit: rollback thì không có email
        with django_capture_on_commit_callbacks() as callbacks:
            TicketFactory(created_by=customer)
        assert len(callbacks) >= 1
        assert mail.outbox == []

    def test_quan_ly_gan_ticket_gui_email_cho_nhan_vien(
        self, agent, django_capture_on_commit_callbacks
    ):
        ticket = TicketFactory(priority=Ticket.Priority.HIGH)
        with django_capture_on_commit_callbacks(execute=True):
            services.assign_ticket(ticket.pk, agent)

        assert len(mail.outbox) == 1
        email = mail.outbox[0]
        assert email.to == [agent.email]
        assert ticket.code in email.subject
        assert ticket.title in email.body
        assert "Mức ưu tiên: Cao" in email.body

    def test_gan_lai_dung_nguoi_cu_khong_gui_lai(
        self, agent, django_capture_on_commit_callbacks
    ):
        ticket = TicketFactory(status=Ticket.Status.IN_PROGRESS, assignee=agent)
        with django_capture_on_commit_callbacks(execute=True):
            services.assign_ticket(ticket.pk, agent)
        assert mail.outbox == []

    def test_nhan_vien_tu_nhan_ticket_khong_gui_email(
        self, agent, django_capture_on_commit_callbacks
    ):
        ticket = TicketFactory()
        with django_capture_on_commit_callbacks(execute=True):
            services.claim_ticket(ticket.pk, agent)
        assert mail.outbox == []

    def test_xu_ly_xong_gui_email_cho_khach(
        self, customer, agent, django_capture_on_commit_callbacks
    ):
        ticket = TicketFactory(in_progress=True, created_by=customer, assignee=agent)
        with django_capture_on_commit_callbacks(execute=True):
            services.transition_ticket(ticket.pk, agent, Ticket.Status.RESOLVED)

        assert len(mail.outbox) == 1
        email = mail.outbox[0]
        assert email.to == [customer.email]
        assert ticket.code in email.subject
        assert "mở lại" in email.body

    def test_nguoi_nhan_khong_co_email_thi_bo_qua(self):
        ticket = TicketFactory(created_by=UserFactory(email=""))
        assert send_ticket_email.delay(ticket.pk, "created").get() is False
        assert mail.outbox == []

    def test_loai_email_khong_hop_le(self):
        ticket = TicketFactory()
        with pytest.raises(ValueError):
            send_ticket_email.delay(ticket.pk, "khong-co")

    def test_thu_lai_toi_da_3_lan_khi_loi_smtp(self, caplog):
        # api-spec mục 5: thử lại tối đa 3 lần, giãn cách tăng dần
        assert send_ticket_email.max_retries == 3
        assert send_ticket_email.retry_backoff is True

        ticket = TicketFactory()
        with (
            mock.patch(
                "apps.tickets.tasks.send_mail", side_effect=SMTPException("down")
            ) as send,
            # Tắt "lỗi là ném ngay" của settings test để Celery thử lại đủ lượt
            mock.patch.dict(
                send_ticket_email.app.conf, {"CELERY_TASK_EAGER_PROPAGATES": False}
            ),
            caplog.at_level("ERROR", logger="apps.tickets.tasks"),
        ):
            result = send_ticket_email.apply(args=[ticket.pk, "created"], throw=False)
        assert result.failed()
        assert send.call_count == 4  # 1 lần đầu + 3 lần thử lại
        # Hết lượt thử lại thì ghi log lỗi cho bộ phận IT (US12 kịch bản 4)
        assert "thất bại" in caplog.text
        assert send.call_count == 4  # 1 lần đầu + 3 lần thử lại


# ------------------------------------------------------------------ SLA US14
class TestSlaBreaches:
    def test_danh_dau_ticket_dang_mo_qua_han(self):
        high_late = _age(TicketFactory(priority=Ticket.Priority.HIGH), hours=5)
        high_ok = _age(TicketFactory(priority=Ticket.Priority.HIGH), hours=3)
        low_ok = _age(TicketFactory(priority=Ticket.Priority.LOW), hours=50)
        in_progress_late = _age(
            TicketFactory(in_progress=True, priority=Ticket.Priority.MEDIUM), hours=30
        )
        resolved_late = _age(
            TicketFactory(resolved=True, priority=Ticket.Priority.HIGH), hours=10
        )

        assert update_sla_breaches() == 2

        def breached(t):
            t.refresh_from_db()
            return t.is_sla_breached

        assert breached(high_late)
        assert breached(in_progress_late)
        assert not breached(high_ok)
        assert not breached(low_ok)
        assert not breached(resolved_late)  # đã xử lý: chốt lúc chuyển trạng thái

    def test_chay_lai_khong_dem_trung(self):
        _age(TicketFactory(priority=Ticket.Priority.HIGH), hours=5)
        assert update_sla_breaches() == 1
        assert update_sla_breaches() == 0

    def test_xu_ly_tre_thi_danh_dau_qua_han(self, agent):
        ticket = _age(
            TicketFactory(
                in_progress=True, assignee=agent, priority=Ticket.Priority.HIGH
            ),
            hours=6,
        )
        ticket = services.transition_ticket(ticket.pk, agent, Ticket.Status.RESOLVED)
        assert ticket.is_sla_breached is True

    def test_xu_ly_dung_han_khong_danh_dau(self, agent):
        ticket = TicketFactory(
            in_progress=True, assignee=agent, priority=Ticket.Priority.HIGH
        )
        ticket = services.transition_ticket(ticket.pk, agent, Ticket.Status.RESOLVED)
        assert ticket.is_sla_breached is False

    def test_lich_beat_15_phut(self, settings):
        job = settings.CELERY_BEAT_SCHEDULE["cap-nhat-qua-han-sla"]
        assert job["task"] == "apps.tickets.tasks.update_sla_breaches"
        assert job["schedule"].minute == {0, 15, 30, 45}


# ------------------------------------------------------------------ Cache thống kê
class TestStatsCache:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        services.invalidate_stats()
        yield
        services.invalidate_stats()

    def test_lan_hai_lay_tu_cache_khong_query(self, django_assert_num_queries):
        TicketFactory.create_batch(3)
        AgentFactory()
        first = services.dashboard_stats()
        with django_assert_num_queries(0):
            second = services.dashboard_stats()
        assert second == first
        assert first["total"] == 3

    def test_tao_ticket_thi_xoa_cache(self, django_capture_on_commit_callbacks):
        TicketFactory()
        assert services.dashboard_stats()["total"] == 1
        with django_capture_on_commit_callbacks(execute=True):
            TicketFactory()
        assert services.dashboard_stats()["total"] == 2

    def test_xoa_ticket_thi_xoa_cache(self, django_capture_on_commit_callbacks):
        ticket = TicketFactory()
        assert services.dashboard_stats()["total"] == 1
        with django_capture_on_commit_callbacks(execute=True):
            ticket.delete()
        assert services.dashboard_stats()["total"] == 0

    def test_job_sla_xoa_cache(self):
        _age(TicketFactory(priority=Ticket.Priority.HIGH), hours=5)
        assert services.dashboard_stats()["breached"] == 0
        update_sla_breaches()
        assert services.dashboard_stats()["breached"] == 1

    def test_so_lieu_nhan_vien(self, agent):
        TicketFactory.create_batch(2, in_progress=True, assignee=agent)
        TicketFactory(closed=True, assignee=agent)
        row = next(a for a in services.dashboard_stats()["agents"] if a["name"])
        assert row["total"] == 3
        assert row["open_count"] == 2
        assert len(row["recent_open"]) == 2


class TestStatsView:
    url = reverse("tickets:stats")

    def test_quan_ly_xem_duoc(self, client, manager):
        TicketFactory()
        client.force_login(manager)
        response = client.get(self.url)
        assert response.status_code == 200
        assert response.context["total"] == 1

    @pytest.mark.parametrize("who", ["customer", "agent"])
    def test_nguoi_khac_bi_chan(self, client, request, who):
        client.force_login(request.getfixturevalue(who))
        assert client.get(self.url).status_code == 403
