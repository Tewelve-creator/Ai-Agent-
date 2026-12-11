#!/usr/bin/env bash
# AI Agent 一键启动脚本（由 AI-Agent-Start.bat 经 WSL 调用）
set +e
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_LOG=/tmp/ai-agent-backend.log
FRONTEND_LOG=/tmp/ai-agent-frontend.log

echo "============================================"
echo "  AI Agent 智能自动化办公系统 - 一键启动"
echo "============================================"
echo

# ---------- [1/5] Docker ----------
# 本机用 Docker Desktop 的 WSL2 集成，docker 命令走其注入的 socket，
# 不支持在 WSL 里自己 dockerd。所以这里只负责轮询等待 Docker 就绪。
echo "[1/5] 等待 Docker Desktop 就绪（最多 60 秒）..."
docker_ready=0
for i in $(seq 1 12); do
  if docker info >/dev/null 2>&1; then
    docker_ready=1
    break
  fi
  echo "     等待 Docker 就绪 ($i/12) ..."
  sleep 5
done
if [ "$docker_ready" != "1" ]; then
  echo "[!] Docker 未就绪。请手动打开 Docker Desktop，就绪后重跑本脚本。"
  exit 1
fi
echo "Docker OK"
echo

# ---------- [2/5] 数据库与基础设施容器 ----------
echo "[2/5] 启动数据库与基础设施容器 ..."
cd "$ROOT" || exit 1
NEED_COMPOSE=0
for c in ai-agent-postgres ai-agent-redis ai-agent-minio; do
  if docker ps -a --format '{{.Names}}' | grep -qx "$c"; then
    if docker start "$c" >/dev/null 2>&1; then
      echo "$c => 已启动"
    else
      echo "$c => 启动失败"
    fi
  else
    echo "$c => 不存在，由 compose 创建"
    NEED_COMPOSE=1
  fi
done
if [ "$NEED_COMPOSE" = "1" ]; then
  docker compose up -d postgres redis minio
fi
echo

# ---------- [3/5] 后端 API ----------
echo "[3/5] 启动后端 API (127.0.0.1:8000) ..."
cd "$ROOT/backend" || exit 1
if ss -ltn | grep -q ':8000'; then
  echo "后端已在运行，跳过"
else
  setsid bash -c ".venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 > $BACKEND_LOG 2>&1" </dev/null >/dev/null 2>&1 &
  sleep 6
  if ss -ltn | grep -q ':8000'; then
    echo "后端启动成功"
  else
    echo "后端启动失败，查看 $BACKEND_LOG"
  fi
fi
echo

# ---------- [4/5] 前端 ----------
echo "[4/5] 启动前端 (https://127.0.0.1:5173) ..."
cd "$ROOT/frontend" || exit 1
if ss -ltn | grep -q ':5173'; then
  echo "前端已在运行，跳过"
else
  setsid bash -c "node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 > $FRONTEND_LOG 2>&1" </dev/null >/dev/null 2>&1 &
  sleep 8
  if ss -ltn | grep -q ':5173'; then
    echo "前端启动成功"
  else
    echo "前端启动失败，查看 $FRONTEND_LOG"
  fi
fi
echo

# ---------- [5/5] 最终状态 ----------
echo "[5/5] 最终状态 ..."
echo "--- 数据库容器 ---"
docker ps --filter 'name=ai-agent-' --format '{{.Names}}: {{.Status}}'
echo "--- 后端 ---"
curl -s --max-time 5 http://127.0.0.1:8000/api/v1/health | head -c 150; echo
echo "--- 前端 ---"
curl -sk --max-time 5 https://127.0.0.1:5173/ -o /dev/null -w 'HTTP %{http_code}'
echo
echo "============================================"
echo "  启动完成！浏览器打开: https://localhost:5173"
echo "============================================"