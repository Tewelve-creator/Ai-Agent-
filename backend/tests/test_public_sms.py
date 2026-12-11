from types import SimpleNamespace

from fastapi import HTTPException
import pytest
from starlette.requests import Request

from app.api.v1.endpoints import auth
from app.services import auth_service


def test_production_never_echoes_codes_even_with_runtime_override(monkeypatch):
    monkeypatch.setattr(auth_service, 'get_settings', lambda: SimpleNamespace(app_env='production', auth_demo_echo_code=True))
    monkeypatch.setattr(auth_service, 'get_effective_feature', lambda *args: True)
    assert auth_service._should_echo_code() is False


@pytest.mark.asyncio
async def test_missing_production_configuration_has_no_development_instructions(monkeypatch):
    from app.core import config
    monkeypatch.setattr(auth_service, 'get_settings', lambda: SimpleNamespace(app_env='production', auth_demo_echo_code=True))
    monkeypatch.setattr(config, 'reload_settings', lambda: None)
    monkeypatch.setattr(auth_service, '_load_code', lambda phone: None)
    monkeypatch.setattr(auth_service.aliyun_sms, 'aliyun_sms_configured', lambda: False)
    monkeypatch.setattr(auth_service.aliyun_sms, 'missing_aliyun_sms_settings', lambda: ['ALIYUN_ACCESS_KEY_SECRET'])
    with pytest.raises(ValueError) as error:
        await auth_service.send_login_code('13800000001')
    assert str(error.value) == '短信服务暂未就绪，请稍后重试或联系管理员'


@pytest.mark.asyncio
async def test_real_sms_never_echoes_code_and_code_is_single_use(monkeypatch):
    monkeypatch.setattr(auth_service, 'get_settings', lambda: SimpleNamespace(app_env='production', auth_demo_echo_code=False))
    monkeypatch.setattr(auth_service, '_redis_client', lambda: None)
    monkeypatch.setattr(auth_service, '_CODES', {})
    monkeypatch.setattr(auth_service.aliyun_sms, 'aliyun_sms_configured', lambda: True)
    sent = []
    monkeypatch.setattr(auth_service.aliyun_sms, 'send_sms_verify_code', lambda **kwargs: sent.append(kwargs))
    result = await auth_service.send_login_code('13800000001')
    assert result.delivered is True
    assert result.demo_code is None
    assert len(sent) == 1
    with pytest.raises(ValueError, match='频繁'):
        await auth_service.send_login_code('13800000001')
    assert auth_service.consume_login_code('13800000001', sent[0]['code']) == '13800000001'
    with pytest.raises(ValueError):
        auth_service.consume_login_code('13800000001', sent[0]['code'])


@pytest.mark.asyncio
async def test_public_endpoint_limits_ip_phone_and_global_usage(monkeypatch):
    calls = []
    monkeypatch.setattr(auth, 'check_rate_limit', lambda key, route: calls.append((key, route)))
    async def send(phone):
        return auth.SendCodeData(phone=phone, expire_seconds=300, cooldown_seconds=60, delivered=True)
    monkeypatch.setattr(auth, 'send_login_code', send)
    request = Request({'type': 'http', 'client': ('198.51.100.10', 40000), 'headers': []})
    await auth.send_code(auth.SendCodeRequest(phone='13800000001'), request)
    assert calls == [('198.51.100.10', 'auth:send-code:ip'),
                     ('13800000001', 'auth:send-code:phone'), ('all', 'auth:send-code:global')]


@pytest.mark.asyncio
async def test_rate_limit_blocks_before_sending_sms(monkeypatch):
    def limited(*args):
        raise HTTPException(status_code=429, detail='请求过于频繁')
    monkeypatch.setattr(auth, 'check_rate_limit', limited)
    async def unexpected(*args):
        raise AssertionError('Rate-limited requests must not send SMS')
    monkeypatch.setattr(auth, 'send_login_code', unexpected)
    request = Request({'type': 'http', 'client': ('198.51.100.10', 40000), 'headers': []})
    with pytest.raises(HTTPException) as error:
        await auth.send_code(auth.SendCodeRequest(phone='13800000001'), request)
    assert error.value.status_code == 429
