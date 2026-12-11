"""后端存活守护：定期检查 8000 端口，挂了自动重启 uvicorn。
配合 schtasks 每 5 分钟触发一次，或手动运行。"""
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", write_through=True)

HEALTH_URL = "http://localhost:8000/api/v1/health"
CHECK_INTERVAL = 60  # 秒
BACKEND_DIR = str(Path(__file__).resolve().parent)
PYTHON = sys.executable


def is_backend_up() -> bool:
    try:
        req = urllib.request.Request(HEALTH_URL, headers={"X-Owner-Id": "watchdog"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


def kill_port_8000() -> None:
    """杀掉占用 8000 端口的旧进程，防止半死进程占着端口导致重启失败。"""
    try:
        out = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True, timeout=10
        ).stdout
        for line in out.splitlines():
            if ":8000" in line and "LISTENING" in line:
                pid = line.split()[-1]
                if pid.isdigit() and pid != "0":
                    subprocess.run(
                        ["taskkill", "/F", "/PID", pid],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    print(f"[watchdog] killed old process {pid}")
    except Exception as exc:
        print(f"[watchdog] kill_port_8000 error: {exc}")


def restart_backend():
    print("[watchdog] restarting backend...")
    kill_port_8000()
    time.sleep(1)
    subprocess.Popen(
        [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=BACKEND_DIR,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=open(BACKEND_DIR + "/uvicorn.out.log", "a"),
        stderr=open(BACKEND_DIR + "/uvicorn.err.log", "a"),
    )
    time.sleep(8)
    if is_backend_up():
        print("[watchdog] backend restarted OK")
    else:
        print("[watchdog] restart failed!")


def main():
    print(f"[watchdog] monitoring http://localhost:8000 (check every {CHECK_INTERVAL}s)")
    while True:
        if not is_backend_up():
            restart_backend()
        else:
            sys.stdout.write(".")
            sys.stdout.flush()
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
