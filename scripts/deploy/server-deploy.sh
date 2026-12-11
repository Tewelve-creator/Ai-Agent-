#!/usr/bin/env bash
# Installed root-owned by bootstrap-ci.sh; stdin is a release archive.
set -Eeuo pipefail
umask 027
if [[ "${SSH_ORIGINAL_COMMAND:-}" == configure-sms ]]; then
    exec /opt/ai-agent/current/.venv/bin/python /usr/local/lib/ai-agent/ci-configure-sms.py
fi
[[ "${SSH_ORIGINAL_COMMAND:-}" =~ ^deploy[[:space:]]([a-f0-9]{40})$ ]] || { echo "Expected: deploy COMMIT_SHA" >&2; exit 64; }
sha="${BASH_REMATCH[1]}"
exec 9>/var/lock/ai-agent-ci.lock
flock -n 9 || { echo "Another deployment is running" >&2; exit 75; }
base=/opt/ai-agent
releases="$base/releases"
install -d -m 755 "$releases"
install -d -m 700 /opt/ai-agent-deploy/incoming
archive=$(mktemp /opt/ai-agent-deploy/incoming/release.XXXXXXXX.tar.gz)
trap 'rm -f -- "$archive"' EXIT
timeout 300 head -c 268435457 >"$archive"
[[ $(stat -c %s "$archive") -lt 268435456 ]] || { echo "Archive too large" >&2; exit 65; }
# A retry of the currently running commit is a health check, not another rollout.
current=$(readlink -f "$base/current" 2>/dev/null || true)
if [[ -f "$current/COMMIT_SHA" ]] && [[ "$(cat "$current/COMMIT_SHA")" == "$sha" ]]; then
    curl -fsS --max-time 10 http://127.0.0.1:8000/api/v1/health
    exit 0
fi
release=$(mktemp -d "$releases/$sha.XXXXXXXX")
chmod 755 "$release"
python3 - "$archive" "$release" <<'PY'
import sys,tarfile
from pathlib import Path,PurePosixPath
archive,target=sys.argv[1:]
with tarfile.open(archive) as tar:
    members=tar.getmembers()
    if sum(m.size for m in members)>600*1024*1024: raise SystemExit("Archive expands beyond allowed size")
    for m in members:
        p=PurePosixPath(m.name)
        if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
            raise SystemExit("Archive contains unsafe entry")
        if p.parts and p.parts[0] not in {"backend","frontend","COMMIT_SHA"}:
            raise SystemExit("Unexpected archive path")
    tar.extractall(target,members=members)
PY
[[ $(cat "$release/COMMIT_SHA") == "$sha" ]]
test -f "$release/backend/requirements.txt"
test -f "$release/frontend/dist/index.html"
test ! -e "$release/.env"
for name in storage generated; do
    test ! -e "$release/backend/$name"
    ln -s "$base/backend/$name" "$release/backend/$name"
done
ln -s "$base/.env" "$release/.env"
chmod -R a+rX "$release"
previous=$(readlink -f "$base/current")
test -d "$previous"
previous_frontend=$(readlink -f /var/www/ai-agent/current)
# Isolated environments keep dependency changes out of the previous release.
export UV_CACHE_DIR=/opt/ai-agent-deploy/uv-cache
export UV_PYTHON_INSTALL_DIR=/opt/ai-agent-tools/python
uv=/opt/ai-agent-tools/uv
if cmp -s "$release/backend/requirements.txt" "$previous/backend/requirements.txt"; then
    ln -s "$(readlink -f "$previous/.venv")" "$release/.venv"
else
    "$uv" venv --python 3.13 "$release/.venv"
    "$uv" pip install --python "$release/.venv/bin/python" torch --index-url https://download.pytorch.org/whl/cpu
    "$uv" pip install --python "$release/.venv/bin/python" -r "$release/backend/requirements.txt"
    chmod -R a+rX "$release/.venv"
fi
backup="/var/backups/ai-agent/ci-$(date +%Y%m%d-%H%M%S)-$sha"
mkdir -p "$backup"
chmod 700 "$backup"
switched=false
stopped=false
frontend_switched=false
rollback() {
    status=$?
    trap - ERR
    echo "Deployment failed: $status. Previous release: $previous" >&2
    if $frontend_switched; then
        ln -s "$previous_frontend" /var/www/ai-agent/current.rollback
        mv -Tf /var/www/ai-agent/current.rollback /var/www/ai-agent/current
    fi
    if $switched; then
        ln -s "$previous" "$base/current.rollback"
        mv -Tf "$base/current.rollback" "$base/current"
    fi
    if $stopped; then systemctl restart ai-agent-backend || true; fi
    echo "Database backup retained at $backup/database.dump; migrations are not automatically reversed." >&2
    exit "$status"
}
trap rollback ERR
systemctl stop ai-agent-backend
stopped=true
docker exec ai-agent-postgres pg_dump -U ai_agent -d ai_agent -Fc >"$backup/database.dump"
chmod 600 "$backup/database.dump"
tar --exclude=backend/storage/huggingface --exclude=backend/storage/playwright -czf "$backup/runtime.tar.gz" -C "$base" .env backend/storage backend/generated
printf '%s\n' "$previous" >"$backup/previous-release.txt"
export PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
(
    cd "$release/backend"
    "$release/.venv/bin/alembic" upgrade head
    "$release/.venv/bin/python" "$release/backend/scripts/check_schema.py"
)
ln -s "$release" "$base/current.next"
mv -Tf "$base/current.next" "$base/current"
switched=true
systemctl restart ai-agent-backend
healthy=false
for _ in $(seq 1 45); do
    if curl -fsS --max-time 3 http://127.0.0.1:8000/api/v1/health >"$backup/health.json" 2>/dev/null; then
        if python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["data"]["ready"] is True' "$backup/health.json"; then healthy=true; break; fi
    fi
    sleep 2
done
$healthy || { echo "Health check failed" >&2; false; }
ln -s "$release/frontend/dist" /var/www/ai-agent/current.next
mv -Tf /var/www/ai-agent/current.next /var/www/ai-agent/current
frontend_switched=true
curl -fsS --max-time 10 http://127.0.0.1:8000/api/v1/health >/dev/null
trap - ERR
printf '%s\n' "$sha" > /opt/ai-agent-deploy/deployed-commit
echo "DEPLOYED $sha"
cat "$backup/health.json"

