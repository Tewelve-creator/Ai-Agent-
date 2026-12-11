"""Apply only SMS settings received over the restricted CI SSH command."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

from dotenv import dotenv_values, set_key

MAX_BYTES = 16384
REQUIRED = {
    'ALIYUN_ACCESS_KEY_ID', 'ALIYUN_ACCESS_KEY_SECRET',
    'ALIYUN_SMS_SIGN_NAME', 'ALIYUN_SMS_TEMPLATE_CODE',
}
ALLOWED = REQUIRED | {
    'ALIYUN_SMS_TEMPLATE_PARAM', 'ALIYUN_SMS_SCHEME_NAME', 'ALIYUN_SMS_ENDPOINT',
}


class ConfigurationError(ValueError):
    pass


def validate_payload(raw: bytes) -> dict[str, str]:
    if len(raw) > MAX_BYTES:
        raise ConfigurationError('SMS configuration is too large')
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ConfigurationError('Expected a JSON object') from None
    if not isinstance(payload, dict) or set(payload) - ALLOWED or REQUIRED - set(payload):
        raise ConfigurationError('Only the documented SMS configuration keys are allowed')
    if any(not isinstance(value, str) or not value.strip() or len(value) > 2048
           or any(ord(char) < 32 for char in value) for value in payload.values()):
        raise ConfigurationError('SMS configuration contains an invalid value')
    if not re.fullmatch('[A-Za-z0-9]{16,128}', payload['ALIYUN_ACCESS_KEY_ID']):
        raise ConfigurationError('Invalid access key format')
    if len(payload['ALIYUN_ACCESS_KEY_SECRET']) < 16:
        raise ConfigurationError('Invalid access secret format')
    endpoint = payload.get('ALIYUN_SMS_ENDPOINT', 'dypnsapi.aliyuncs.com')
    if not re.fullmatch('dypnsapi([.-][a-z0-9-]+)*[.]aliyuncs[.]com', endpoint):
        raise ConfigurationError('Only Aliyun number authentication endpoints are allowed')
    if 'ALIYUN_SMS_TEMPLATE_PARAM' in payload:
        try:
            params = json.loads(payload['ALIYUN_SMS_TEMPLATE_PARAM'])
        except ValueError:
            raise ConfigurationError('Template parameters must be a JSON object') from None
        if not isinstance(params, dict):
            raise ConfigurationError('Template parameters must be a JSON object')
    return payload


def replace_private(source: Path, destination: Path, metadata: os.stat_result) -> None:
    os.chmod(source, stat.S_IMODE(metadata.st_mode))
    if hasattr(os, 'chown'):
        os.chown(source, metadata.st_uid, metadata.st_gid)
    os.replace(source, destination)


def update_environment(env_file: Path, backup_dir: Path, payload: dict[str, str]) -> Path:
    payload = validate_payload(json.dumps(payload).encode('utf-8'))
    if env_file.is_symlink() or not env_file.is_file():
        raise ConfigurationError('Expected the existing production environment file')
    before = env_file.read_bytes()
    metadata = env_file.stat()
    existing = dotenv_values(env_file, interpolate=False)
    if (existing.get('APP_ENV') or '').strip().lower() != 'production':
        raise ConfigurationError('This command only configures production')
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(backup_dir, 0o700)
    fd, name = tempfile.mkstemp(prefix='sms-env-', suffix='.bak', dir=backup_dir)
    backup = Path(name)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(before)
        stream.flush()
        os.fsync(stream.fileno())
    fd, name = tempfile.mkstemp(prefix='.env.sms-', dir=env_file.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(before)
        for key, value in {**payload, 'AUTH_DEMO_ECHO_CODE': 'false'}.items():
            set_key(str(temp), key, value, quote_mode='always')
        parsed = dotenv_values(temp, interpolate=False)
        if any(parsed.get(key) != value for key, value in payload.items()):
            raise ConfigurationError('SMS configuration verification failed')
        replace_private(temp, env_file, metadata)
    finally:
        temp.unlink(missing_ok=True)
    return backup


def restore_environment(env_file: Path, backup: Path) -> None:
    metadata = env_file.stat()
    fd, name = tempfile.mkstemp(prefix='.env.sms-rollback-', dir=env_file.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(backup.read_bytes())
        replace_private(temp, env_file, metadata)
    finally:
        temp.unlink(missing_ok=True)


def read_request() -> bytes:
    deadline = time.monotonic() + 30
    data = bytearray()
    while len(data) <= MAX_BYTES:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([sys.stdin], [], [], remaining)[0]:
            raise ConfigurationError('Configuration input timed out')
        chunk = os.read(sys.stdin.fileno(), min(4096, MAX_BYTES + 1 - len(data)))
        if not chunk:
            return bytes(data)
        data.extend(chunk)
    raise ConfigurationError('SMS configuration is too large')


def restart_backend() -> None:
    subprocess.run(['systemctl', 'restart', 'ai-agent-backend'], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)


def wait_ready() -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3) as response:
                if json.load(response).get('data', {}).get('ready') is True:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise ConfigurationError('Application health check failed')


def main() -> None:
    import fcntl

    if os.getuid() != 0:
        raise ConfigurationError('Run through the installed root CI receiver')
    payload = validate_payload(read_request())
    with open('/var/lock/ai-agent-ci.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        env_file = Path('/opt/ai-agent/.env')
        backup = update_environment(env_file, Path('/var/backups/ai-agent/sms-config'), payload)
        try:
            restart_backend()
            wait_ready()
        except Exception:
            restore_environment(env_file, backup)
            restart_backend()
            raise ConfigurationError('SMS configuration failed; previous environment restored') from None
        print(json.dumps({'sms_configured': True, 'ready': True,
                          'updated_keys': sorted(payload), 'backup': str(backup)}))


if __name__ == '__main__':
    try:
        main()
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print('SMS configuration failed: ' + type(error).__name__, file=sys.stderr)
        sys.exit(1)
