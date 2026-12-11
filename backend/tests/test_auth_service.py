import pytest

from app.services import auth_service, aliyun_sms


@pytest.mark.anyio
async def test_aliyun_success_does_not_echo_code(monkeypatch) -> None:
    auth_service._CODES.clear()
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: True)

    def fake_send(**_kwargs) -> None:
        return None

    monkeypatch.setattr(aliyun_sms, "send_sms_verify_code", fake_send)

    data = await auth_service.send_login_code("13900001111")

    assert data.delivered is True
    assert data.demo_code is None
    assert "查收短信" in data.tip
    # 验证码只存在服务端，可用任意一次发送的码登录需从存储取
    entry = auth_service._CODES.get("13900001111")
    assert entry is not None
    login = auth_service.verify_login_code("13900001111", entry.code)
    assert login.phone == "13900001111"
    assert login.ticket


@pytest.mark.anyio
async def test_aliyun_failure_raises_without_echo(monkeypatch) -> None:
    auth_service._CODES.clear()
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: True)

    def failing_send(**_kwargs) -> None:
        raise aliyun_sms.AliyunSmsError("短信通道异常")

    monkeypatch.setattr(aliyun_sms, "send_sms_verify_code", failing_send)

    with pytest.raises(ValueError, match="短信通道异常"):
        await auth_service.send_login_code("13900002222")
    assert "13900002222" not in auth_service._CODES


@pytest.mark.anyio
async def test_missing_aliyun_echo_when_demo_enabled(monkeypatch) -> None:
    auth_service._CODES.clear()
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: False)
    monkeypatch.setattr(aliyun_sms, "missing_aliyun_sms_settings", lambda: ["ALIYUN_ACCESS_KEY_ID"])
    monkeypatch.setattr(auth_service, "_should_echo_code", lambda: True)

    data = await auth_service.send_login_code("13900003333")

    assert data.delivered is False
    assert data.demo_code is not None
    assert "开发演示模式" in data.tip


@pytest.mark.anyio
async def test_missing_aliyun_fails_when_demo_disabled(monkeypatch) -> None:
    auth_service._CODES.clear()
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: False)
    monkeypatch.setattr(aliyun_sms, "missing_aliyun_sms_settings", lambda: ["ALIYUN_SMS_SIGN_NAME"])
    monkeypatch.setattr(auth_service, "_should_echo_code", lambda: False)

    with pytest.raises(ValueError, match="短信服务未配置"):
        await auth_service.send_login_code("13900004444")
