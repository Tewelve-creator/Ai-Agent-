@echo off
title vite dev server (frontend)
wsl bash -lc "cd /home/mendelpeas/ai-work/ai-agent/frontend && node node_modules/vite/bin/vite.js --port 5173"
pause
