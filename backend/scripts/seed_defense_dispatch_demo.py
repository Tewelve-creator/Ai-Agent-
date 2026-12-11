"""灌入答辩演示交办 + 客户邮件。

用法（后端可未启动，直连数据库）：
  cd backend
  $env:DATABASE_URL = "sqlite+aiosqlite:///./email_dev.db"
  python scripts/seed_defense_dispatch_demo.py

指定双方 owner（小程序「我的」里可见短 id，完整 id 在本地缓存）：
  python scripts/seed_defense_dispatch_demo.py --boss <owner> --staff <owner>
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.session import SessionLocal
from app.services.defense_demo_service import seed_defense_demo


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--boss", default="defense-boss-wang", help="上级 owner_id")
    parser.add_argument("--staff", default="defense-staff-li", help="下属 owner_id")
    parser.add_argument("--boss-label", default="王主管")
    parser.add_argument("--staff-label", default="小李专员")
    args = parser.parse_args()

    async with SessionLocal() as db:
        data = await seed_defense_demo(
            db,
            boss_owner_id=args.boss,
            staff_owner_id=args.staff,
            boss_label=args.boss_label,
            staff_label=args.staff_label,
            replace=True,
        )
    print("cleared:", data.get("cleared"))
    print("dispatches:")
    for row in data.get("dispatches") or []:
        print(f"  [{row['status']}] {row['title']}")
    print("emails:", data.get("email_ids"))
    for tip in data.get("tips") or []:
        print("-", tip)
    print(
        "\n注意：脚本默认 owner 与小程序随机票据不一致。"
        "答辩请优先用小程序「我的 → 灌入答辩模拟数据」或 PC「灌入答辩数据」。"
    )


if __name__ == "__main__":
    asyncio.run(main())
