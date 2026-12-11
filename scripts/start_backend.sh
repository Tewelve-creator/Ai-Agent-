#!/bin/bash
pkill -f "uvicorn app.main" 2>/dev/null
sleep 3
cd /home/mendelpeas/ai-work/ai-agent/backend
setsid nohup .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 > /tmp/ai-agent-backend.log 2>&1 < /dev/null &
disown || true
echo "started, waiting..."
for i in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/api/v1/health 2>/dev/null)
  if [ "$code" = "200" ]; then echo "UP ($code)"; break; fi
  sleep 1
done
echo "final_code=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/api/v1/health 2>/dev/null)"
echo "procs=$(ps aux | grep 'uvicorn app.main' | grep -v grep | wc -l)"