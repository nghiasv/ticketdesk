"""Xuất báo cáo Excel chạy nền (US15, api-spec mục 3.4)."""

from datetime import timedelta
from io import BytesIO
from unittest import mock

import pytest
from django.utils import timezone
from openpyxl import load_workbook

from apps.tickets.models import ExportJob, Ticket
from apps.tickets.tasks import delete_expired_exports, export_tickets

from .factories import ManagerFactory, TicketFactory

pytestmark = pytest.mark.django_db

URL = "/api/reports/exports/"


@pytest.fixture(autouse=True)
def media_tmp(settings, tmp_path):
    # Tệp Excel ghi vào thư mục tạm, không làm bẩn thư mục media/ thật
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def export(api_as, manager, django_capture_on_commit_callbacks):
    """Gọi POST xuất Excel và chạy luôn task (như worker chạy sau commit)."""

    def _export(body=None):
        with django_capture_on_commit_callbacks(execute=True):
            response = api_as(manager).post(URL, body or {}, format="json")
        return response

    return _export


def read_rows(job: ExportJob) -> list[tuple]:
    with job.file.open("rb") as f:
        sheet = load_workbook(BytesIO(f.read())).active
    assert sheet is not None
    return list(sheet.iter_rows(values_only=True))


def _make_old(job: ExportJob, hours: float = 25) -> ExportJob:
    ExportJob.objects.filter(pk=job.pk).update(
        created_at=timezone.now() - timedelta(hours=hours)
    )
    job.refresh_from_db()
    return job


# ------------------------------------------------------------------ Kịch bản 1: yêu cầu xuất
class TestCreateExport:
    def test_tra_202_ngay_va_tao_tep_sau(self, api_as, manager):
        TicketFactory.create_batch(3)

        response = api_as(manager).post(URL, {}, format="json")

        # Chưa commit nên task chưa chạy: người dùng không phải chờ
        assert response.status_code == 202
        assert response.data["status"] == "pending"
        assert response.data["download_url"] is None
        job = ExportJob.objects.get(pk=response.data["id"])
        assert job.created_by == manager

    def test_worker_tao_tep_excel(self, export):
        ticket = TicketFactory(title="Máy in hỏng")

        response = export()

        job = ExportJob.objects.get(pk=response.data["id"])
        assert job.status == ExportJob.Status.SUCCESS
        assert job.row_count == 1
        header, row = read_rows(job)
        assert header[:3] == ("Mã", "Tiêu đề", "Trạng thái")
        assert row[0] == ticket.code
        assert row[1] == "Máy in hỏng"
        assert row[2] == "Mới"

    def test_chi_xuat_ticket_dung_bo_loc(self, export, agent):
        wanted = TicketFactory(in_progress=True, assignee=agent)
        TicketFactory(in_progress=True)  # nhân viên khác
        TicketFactory()  # trạng thái khác

        response = export({"status": "in_progress", "assignee": agent.pk})

        job = ExportJob.objects.get(pk=response.data["id"])
        assert job.filters == {"status": "in_progress", "assignee": str(agent.pk)}
        assert [row[0] for row in read_rows(job)[1:]] == [wanted.code]

    def test_loc_theo_khoang_ngay_tao(self, export):
        today = TicketFactory()
        old = TicketFactory()
        Ticket.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=10)
        )

        start = (timezone.localdate() - timedelta(days=1)).isoformat()
        response = export({"start_date": start})

        job = ExportJob.objects.get(pk=response.data["id"])
        assert [row[0] for row in read_rows(job)[1:]] == [today.code]

    @pytest.mark.parametrize(
        "body",
        [
            {"status": "khong-co"},
            {"start_date": "31/12/2026"},
            {"start_date": "2026-12-10", "end_date": "2026-12-01"},
        ],
        ids=["sai-trang-thai", "sai-dinh-dang-ngay", "ngay-nguoc"],
    )
    def test_bo_loc_sai_tra_400(self, api_as, manager, body):
        response = api_as(manager).post(URL, body, format="json")

        assert response.status_code == 400
        assert not ExportJob.objects.exists()

    @pytest.mark.parametrize("who", ["customer", "agent"])
    def test_chi_quan_ly_duoc_xuat(self, api_as, request, who):
        response = api_as(request.getfixturevalue(who)).post(URL, {}, format="json")

        assert response.status_code == 403


# ------------------------------------------------------------------ Kịch bản 2: tải báo cáo
class TestDownload:
    def test_xem_trang_thai_co_link_tai(self, export, api_as, manager):
        TicketFactory()
        job_id = export().data["id"]

        response = api_as(manager).get(f"{URL}{job_id}/")

        assert response.status_code == 200
        assert response.data["status"] == "success"
        assert response.data["download_url"].endswith(f"{URL}{job_id}/download/")

    def test_tai_tep_excel(self, export, api_as, manager):
        TicketFactory()
        job_id = export().data["id"]

        response = api_as(manager).get(f"{URL}{job_id}/download/")

        assert response.status_code == 200
        assert response["Content-Type"].startswith(
            "application/vnd.openxmlformats-officedocument.spreadsheetml"
        )
        assert "attachment" in response["Content-Disposition"]
        assert b"".join(response.streaming_content)[:2] == b"PK"  # xlsx là tệp zip

    def test_chua_xong_thi_chua_tai_duoc(self, api_as, manager):
        job_id = api_as(manager).post(URL, {}, format="json").data["id"]

        response = api_as(manager).get(f"{URL}{job_id}/download/")

        assert response.status_code == 409
        assert response.data["code"] == "export_not_ready"

    def test_khong_xem_duoc_bao_cao_cua_quan_ly_khac(self, export, api_as):
        job_id = export().data["id"]
        other = ManagerFactory()

        assert api_as(other).get(f"{URL}{job_id}/").status_code == 404
        assert api_as(other).get(f"{URL}{job_id}/download/").status_code == 404


# ------------------------------------------------------------------ Kịch bản 3: hết hạn
class TestExpiry:
    def test_qua_24_gio_bao_het_han(self, export, api_as, manager):
        job = _make_old(ExportJob.objects.get(pk=export().data["id"]))

        detail = api_as(manager).get(f"{URL}{job.pk}/")
        download = api_as(manager).get(f"{URL}{job.pk}/download/")

        assert detail.data["is_expired"] is True
        assert detail.data["download_url"] is None
        assert download.status_code == 410
        assert download.data["code"] == "export_expired"

    def test_job_xoa_tep_het_han_giu_ban_ghi(self, export):
        old = _make_old(ExportJob.objects.get(pk=export().data["id"]))
        fresh = ExportJob.objects.get(pk=export().data["id"])
        old_path = old.file.path

        assert delete_expired_exports() == 1

        old.refresh_from_db()
        fresh.refresh_from_db()
        assert not old.file
        assert ExportJob.objects.filter(pk=old.pk).exists()  # để còn báo "hết hạn"
        assert not (old.file.storage.exists(old_path))
        assert fresh.file

    def test_lich_beat_xoa_moi_gio(self, settings):
        job = settings.CELERY_BEAT_SCHEDULE["xoa-bao-cao-het-han"]
        assert job["task"] == "apps.tickets.tasks.delete_expired_exports"


# ------------------------------------------------------------------ Task
class TestExportTask:
    def test_chay_lai_khong_tao_tep_moi(self, export):
        job = ExportJob.objects.get(pk=export().data["id"])
        first_file = job.file.name

        assert export_tickets(str(job.pk)) == "success"

        job.refresh_from_db()
        assert job.file.name == first_file

    def test_loi_thi_danh_dau_that_bai(self, manager):
        job = ExportJob.objects.create(created_by=manager)

        with mock.patch(
            "apps.tickets.tasks.build_ticket_workbook", side_effect=RuntimeError("hỏng")
        ):
            assert export_tickets(str(job.pk)) == "failure"

        job.refresh_from_db()
        assert job.status == ExportJob.Status.FAILURE
        assert "hỏng" in job.error
        assert job.finished_at is not None

    def test_gio_trong_excel_la_gio_viet_nam(self, export):
        ticket = TicketFactory()

        job = ExportJob.objects.get(pk=export().data["id"])

        created = read_rows(job)[1][7]
        expected = timezone.localtime(ticket.created_at).replace(tzinfo=None)
        assert abs(created - expected) < timedelta(seconds=1)
