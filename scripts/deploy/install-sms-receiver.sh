#!/usr/bin/env bash
# One-time root installation; subsequent SMS changes use the existing CI key.
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]] || { echo 'Run in the server root terminal'; exit 1; }
commit=${1:-}
[[ $commit =~ ^[a-f0-9]{40}$ ]] || { echo 'Pass the verified full commit SHA'; exit 1; }
test -f /opt/ai-agent/.env
test -x /opt/ai-agent/current/.venv/bin/python
install -d -m 700 /opt/ai-agent-deploy/cicd
temp=$(mktemp -d /opt/ai-agent-deploy/cicd/sms-setup.XXXXXXXX)
trap 'rm -rf -- "$temp"' EXIT
url="https://raw.githubusercontent.com/Tewelve-creator/Ai-Agent-/$commit/scripts/deploy"
for file in server-deploy.sh server-configure-sms.py; do
    curl --fail --silent --show-error --location --retry 3 --connect-timeout 15 "$url/$file" -o "$temp/$file"
done
bash -n "$temp/server-deploy.sh"
/opt/ai-agent/current/.venv/bin/python -m py_compile "$temp/server-configure-sms.py"
/opt/ai-agent/current/.venv/bin/python -c 'import dotenv'
backup="/opt/ai-agent-deploy/cicd/receiver-before-sms-$(date +%Y%m%d-%H%M%S)"
cp -p /usr/local/sbin/ai-agent-ci-deploy "$backup"
install -d -m 755 /usr/local/lib/ai-agent
install -m 700 "$temp/server-configure-sms.py" /usr/local/lib/ai-agent/ci-configure-sms.py
install -m 700 "$temp/server-deploy.sh" /usr/local/sbin/ai-agent-ci-deploy.next
mv -T /usr/local/sbin/ai-agent-ci-deploy.next /usr/local/sbin/ai-agent-ci-deploy
echo 'SMS configuration receiver installed. Existing CI key retained; application not restarted.'
