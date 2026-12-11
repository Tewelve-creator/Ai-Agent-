import importlib.util
import json
from pathlib import Path

from dotenv import dotenv_values
import pytest

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/server-configure-sms.py'
spec = importlib.util.spec_from_file_location('sms_configuration_receiver', path)
receiver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receiver)


def payload():
    return {
        'ALIYUN_ACCESS_KEY_ID': 'LTAI' + 'A' * 20,
        'ALIYUN_ACCESS_KEY_SECRET': 'test-only-not-a-real-secret',
        'ALIYUN_SMS_SIGN_NAME': "测试签名'引号",
        'ALIYUN_SMS_TEMPLATE_CODE': '100001',
        'ALIYUN_SMS_TEMPLATE_PARAM': json.dumps({'code': '##code##', 'min': '5'}),
    }


def test_preserves_other_production_settings_and_supports_chinese(tmp_path):
    env = tmp_path / '.env'
    before = 'APP_ENV=production' + chr(10) + 'DATABASE_URL=preserve-existing-database' + chr(10)
    env.write_text(before, encoding='utf-8')
    backup = receiver.update_environment(env, tmp_path / 'backups', payload())
    assert backup.read_text() == before
    values = dotenv_values(env)
    assert values['DATABASE_URL'] == 'preserve-existing-database'
    assert values['APP_ENV'] == 'production'
    assert values['AUTH_DEMO_ECHO_CODE'] == 'false'
    assert values['ALIYUN_SMS_SIGN_NAME'] == payload()['ALIYUN_SMS_SIGN_NAME']
    assert all(values[key] == value for key, value in payload().items())
    receiver.restore_environment(env, backup)
    assert env.read_text() == before


@pytest.mark.parametrize('bad', [
    {'DATABASE_URL': 'replace'},
    {'APP_ENV': 'development'},
    {'ALIYUN_SMS_SIGN_NAME': 'unsafe' + chr(10) + 'APP_ENV=development'},
    {'ALIYUN_SMS_ENDPOINT': 'https://untrusted.example'},
    {'ALIYUN_ACCESS_KEY_SECRET': ''},
    {'ALIYUN_SMS_TEMPLATE_PARAM': '[]'},
])
def test_rejects_unsafe_changes_without_touching_environment(tmp_path, bad):
    env = tmp_path / '.env'
    before = b'APP_ENV=production' + bytes([10])
    env.write_bytes(before)
    with pytest.raises(receiver.ConfigurationError):
        receiver.update_environment(env, tmp_path / 'backups', {**payload(), **bad})
    assert env.read_bytes() == before


@pytest.mark.parametrize('raw', [b'[]', b'not-json', b'{}', b'x' * 16385])
def test_rejects_invalid_payload(raw):
    with pytest.raises(receiver.ConfigurationError):
        receiver.validate_payload(raw)


def test_rejects_nonproduction_environment(tmp_path):
    env = tmp_path / '.env'
    before = b'APP_ENV=development' + bytes([10])
    env.write_bytes(before)
    with pytest.raises(receiver.ConfigurationError):
        receiver.update_environment(env, tmp_path / 'backups', payload())
    assert env.read_bytes() == before
