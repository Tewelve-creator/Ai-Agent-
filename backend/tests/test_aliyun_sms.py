import io
import json
from urllib.error import HTTPError

from app.services import aliyun_sms


def test_build_template_param_replaces_placeholders(monkeypatch) -> None:
    monkeypatch.setattr(
        aliyun_sms,
        "get_settings",
        lambda: type(
            "S",
            (),
            {"aliyun_sms_template_param": '{"code":"##code##","min":"##min##"}'},
        )(),
    )
    raw = aliyun_sms.build_template_param(code="654321", valid_seconds=300)
    assert json.loads(raw) == {"code": "654321", "min": "5"}


def test_send_via_https_rpc_ok(monkeypatch) -> None:
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: True)
    monkeypatch.setattr(aliyun_sms, "sms_sdk_available", lambda: False)
    monkeypatch.setattr(
        aliyun_sms,
        "get_settings",
        lambda: type(
            "S",
            (),
            {
                "aliyun_access_key_id": "ak",
                "aliyun_access_key_secret": "sk",
                "aliyun_sms_sign_name": "测试签名",
                "aliyun_sms_template_code": "100001",
                "aliyun_sms_template_param": '{"code":"##code##","min":"5"}',
                "aliyun_sms_scheme_name": "默认方案",
                "aliyun_sms_endpoint": "dypnsapi.aliyuncs.com",
            },
        )(),
    )

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {"Code": "OK", "Message": "OK", "Success": True, "Model": {"BizId": "1"}}
            ).encode()

    monkeypatch.setattr(aliyun_sms.urllib.request, "urlopen", lambda *a, **k: FakeResp())
    aliyun_sms.send_sms_verify_code(phone="13900001111", code="123456")


def test_send_via_https_rpc_frequency(monkeypatch) -> None:
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: True)
    monkeypatch.setattr(aliyun_sms, "sms_sdk_available", lambda: False)
    monkeypatch.setattr(
        aliyun_sms,
        "get_settings",
        lambda: type(
            "S",
            (),
            {
                "aliyun_access_key_id": "ak",
                "aliyun_access_key_secret": "sk",
                "aliyun_sms_sign_name": "测试签名",
                "aliyun_sms_template_code": "100001",
                "aliyun_sms_template_param": '{"code":"##code##","min":"5"}',
                "aliyun_sms_scheme_name": "默认方案",
                "aliyun_sms_endpoint": "dypnsapi.aliyuncs.com",
            },
        )(),
    )

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(
                {"Code": "biz.FREQUENCY", "Message": "check frequency failed", "Success": False}
            ).encode()

    monkeypatch.setattr(aliyun_sms.urllib.request, "urlopen", lambda *a, **k: FakeResp())
    try:
        aliyun_sms.send_sms_verify_code(phone="13900001111", code="123456")
        assert False, "expected AliyunSmsError"
    except aliyun_sms.AliyunSmsError as exc:
        assert "频繁" in str(exc)


def test_send_http_error_body(monkeypatch) -> None:
    monkeypatch.setattr(aliyun_sms, "aliyun_sms_configured", lambda: True)
    monkeypatch.setattr(aliyun_sms, "sms_sdk_available", lambda: False)
    monkeypatch.setattr(
        aliyun_sms,
        "get_settings",
        lambda: type(
            "S",
            (),
            {
                "aliyun_access_key_id": "ak",
                "aliyun_access_key_secret": "sk",
                "aliyun_sms_sign_name": "测试签名",
                "aliyun_sms_template_code": "100001",
                "aliyun_sms_template_param": '{"code":"##code##","min":"5"}',
                "aliyun_sms_scheme_name": "默认方案",
                "aliyun_sms_endpoint": "dypnsapi.aliyuncs.com",
            },
        )(),
    )

    def boom(*_a, **_k):
        raise HTTPError(
            "https://dypnsapi.aliyuncs.com/",
            400,
            "Bad Request",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(
                json.dumps({"Code": "InvalidAccessKeyId.NotFound", "Message": "指定的AccessKeyId不存在"}).encode()
            ),
        )

    monkeypatch.setattr(aliyun_sms.urllib.request, "urlopen", boom)
    try:
        aliyun_sms.send_sms_verify_code(phone="13900001111", code="123456")
        assert False, "expected AliyunSmsError"
    except aliyun_sms.AliyunSmsError as exc:
        assert "AccessKey" in str(exc) or "不存在" in str(exc)
