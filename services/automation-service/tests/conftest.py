import pytest

from automation_service.config import settings


@pytest.fixture(autouse=True)
def no_other_services(monkeypatch):
    """Announcing a change would otherwise wait for services that are not running during tests."""
    monkeypatch.setattr(settings, "GATEWAY_URL", None)
    monkeypatch.setattr(settings, "ROUTER_SERVICE_URL", None)
