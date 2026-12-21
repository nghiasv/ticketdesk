from unittest import mock

import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_healthz_tra_ok_khi_database_va_cache_on_dinh(client):
    response = client.get(reverse("healthz"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "cache": "ok"}
    assert "no-cache" in response["Cache-Control"]


@pytest.mark.django_db
def test_healthz_khong_can_dang_nhap(client):
    response = client.get(reverse("healthz"))

    assert response.status_code == 200  # không bị chuyển hướng sang trang đăng nhập


@pytest.mark.django_db
def test_healthz_tra_503_khi_cache_loi(client):
    with mock.patch(
        "apps.core.views.cache.set", side_effect=ConnectionError("redis chết")
    ):
        response = client.get(reverse("healthz"))

    assert response.status_code == 503
    assert response.json()["cache"] == "error"
    assert response.json()["database"] == "ok"


@pytest.mark.django_db
def test_healthz_tra_503_khi_database_loi(client):
    with mock.patch(
        "apps.core.views.connection.cursor", side_effect=Exception("db chết")
    ):
        response = client.get(reverse("healthz"))

    assert response.status_code == 503
    assert response.json()["database"] == "error"


def test_healthz_chi_nhan_get(client):
    assert client.post(reverse("healthz")).status_code == 405
