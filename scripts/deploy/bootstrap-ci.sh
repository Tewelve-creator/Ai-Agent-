#!/usr/bin/env bash
# One-time installation on the server; run with sudo/root from this repo.
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
test -n "${CI_SSH_PUBLIC_KEY:-}" || { echo "CI_SSH_PUBLIC_KEY is required"; exit 1; }
[[ "$CI_SSH_PUBLIC_KEY" =~ ^ssh-ed25519[[:space:]][A-Za-z0-9+/=]+([[:space:]].*)?$ ]] || exit 1
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
base=/opt/ai-agent
test -f "$base/.env"
test -x /opt/ai-agent-tools/uv
test -d "$base/backend/storage"
test -x "$base/.venv/bin/python"
install -d -m 700 /opt/ai-agent-deploy/cicd /root/.ssh
install -d -m 755 /usr/local/lib/ai-agent
install -m 700 "$source_dir/server-configure-sms.py" /usr/local/lib/ai-agent/ci-configure-sms.py
install -m 700 "$source_dir/server-deploy.sh" /usr/local/sbin/ai-agent-ci-deploy
install -d -m 755 "$base/releases"
if [[ ! -L "$base/current" ]]; then
    # Keep the currently running production tree as the first rollback target.
    initial="$base/releases/bootstrap-$(date +%Y%m%d-%H%M%S)"
    install -d -m 755 "$initial"
    for name in app alembic scripts templates models; do
        test ! -d "$base/backend/$name" || { mkdir -p "$initial/backend"; cp -a "$base/backend/$name" "$initial/backend/"; }
    done
    cp "$base/backend/requirements.txt" "$base/backend/alembic.ini" "$initial/backend/"
    mkdir -p "$initial/frontend"
    cp -a "$(readlink -f /var/www/ai-agent/current)" "$initial/frontend/dist"
    ln -s "$base/backend/storage" "$initial/backend/storage"
    ln -s "$base/backend/generated" "$initial/backend/generated"
    ln -s "$base/.venv" "$initial/.venv"
    ln -s "$base/.env" "$initial/.env"
    chmod -R a+rX "$initial"
    ln -s "$initial" "$base/current"
fi
install -d -m 755 /etc/systemd/system/ai-agent-backend.service.d
cat >/etc/systemd/system/ai-agent-backend.service.d/releases.conf <<'UNIT'
[Service]
WorkingDirectory=/opt/ai-agent/current/backend
ExecStart=
ExecStart=/opt/ai-agent/current/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1
UNIT
touch /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
key_blob=$(awk '{print $2}' <<<"$CI_SSH_PUBLIC_KEY")
if ! grep -Fq "$key_blob" /root/.ssh/authorized_keys; then
    printf 'restrict,command="/usr/local/sbin/ai-agent-ci-deploy" %s\n' "$CI_SSH_PUBLIC_KEY" >>/root/.ssh/authorized_keys
fi
systemctl daemon-reload
echo "CI deploy receiver installed. Existing application was not restarted."

