"""组织部门变更审计（文件持久化，供安全追溯）。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

_STORAGE = Path(__file__).resolve().parents[2] / "storage"
_FILE = _STORAGE / "org_department_audit.json"
_LOCK = threading.Lock()
_MAX = 500


def append_org_audit(entry: dict[str, Any]) -> None:
    row = {
        **entry,
        "at": int(time.time()),
    }
    with _LOCK:
        data: list[dict[str, Any]] = []
        if _FILE.exists():
            try:
                raw = json.loads(_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    data = raw
            except Exception:  # noqa: BLE001
                data = []
        data.append(row)
        if len(data) > _MAX:
            data = data[-_MAX:]
        _STORAGE.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_FILE)
