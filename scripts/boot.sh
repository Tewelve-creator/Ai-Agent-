#!/bin/bash
# 等待 Docker 引擎就绪并拉起基础设施容器
for i in $(seq 1 60); do
  if docker info >/dev/null 2>&1; then break; fi
  sleep 2
done
echo "engine: $(docker info >/dev/null 2>&1 && echo READY || echo NOTREADY)"
for svc in postgres redis; do
  docker compose -f /home/mendelpeas/ai-work/ai-agent/docker-compose.yml up -d --no-deps "$svc" >/dev/null 2>&1 && echo "$svc: up" || echo "$svc: FAIL"
done
echo "--- containers ---"
docker ps --format "{{.Names}} {{.Status}}"
echo "--- be (api/v1/health/ready) ---"
curl -s http://localhost:8000/api/v1/health/ready | head -c 200 || echo "be down"
echo
echo "--- fe ---"
curl -s -o /dev/null -w "%{http_code}\n" -k https://localhost:5173/ 2>/dev/null || echo "fe down"