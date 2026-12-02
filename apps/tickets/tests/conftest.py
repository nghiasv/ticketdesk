"""Fixture dùng chung cho test của app tickets (pytest tự nạp file này)."""

import pytest
from rest_framework.test import APIClient

from .factories import AgentFactory, ManagerFactory, UserFactory


@pytest.fixture
def customer():
    return UserFactory(username="an")


@pytest.fixture
def other_customer():
    return UserFactory(username="binh")


@pytest.fixture
def agent():
    return AgentFactory(username="nhanvien01")


@pytest.fixture
def other_agent():
    return AgentFactory(username="nhanvien02")


@pytest.fixture
def manager():
    return ManagerFactory(username="quanly")


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def api_as():
    """Trả về hàm tạo APIClient đã đăng nhập: api_as(customer).get(...)."""

    def _make(user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    return _make
