from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from app.api.v1.endpoints import auth
from app.services import account_service

@pytest.mark.asyncio
@pytest.mark.parametrize("name,argument", [
    ("register", auth.AccountCredentialRequest(username="probe", password="unused-value")),
    ("create_ticket", None),
    ("create_demo_session", auth.DemoSessionRequest(account_key="boss")),
])
async def test_production_disables_privileged_demo_access(monkeypatch, name, argument):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(app_env="production"))
    with pytest.raises(HTTPException) as error:
        call = getattr(auth, name)
        await call(argument) if argument is not None else await call()
    assert error.value.status_code == 403

def test_production_never_creates_fixed_password_accounts(monkeypatch):
    from app.core import config
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(app_env="production"))
    def unexpected(*args, **kwargs):
        raise AssertionError("production must not create or inspect demo accounts")
    monkeypatch.setattr(account_service, "phone_account_exists", unexpected)
    assert account_service.ensure_phone_seed_users() == 0
