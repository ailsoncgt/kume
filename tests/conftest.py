import shutil
from pathlib import Path

import pytest
from django.conf import settings
from django.core.cache import cache

from tests.helpers import client_for, create_user


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _db_access(db):
    """Every test runs against the real test database (inside a transaction)."""
    yield


@pytest.fixture
def api():
    from rest_framework.test import APIClient

    return APIClient()


@pytest.fixture
def make_user():
    return create_user


@pytest.fixture
def user(make_user):
    return make_user()


@pytest.fixture
def auth_client(user):
    return client_for(user)


@pytest.fixture
def staff_user(make_user):
    return create_user(name="Staff", is_staff=True)


@pytest.fixture
def staff_client(staff_user):
    return client_for(staff_user)


@pytest.fixture
def client_factory():
    return client_for


@pytest.fixture(scope="session", autouse=True)
def _media_root():
    root = Path(settings.MEDIA_ROOT)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    yield
    shutil.rmtree(root, ignore_errors=True)
