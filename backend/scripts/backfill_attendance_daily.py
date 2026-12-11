"""Backfill attendance_daily from existing records via AttendanceCalculator."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# allow `python scripts/backfill_attendance_daily.py` from backend/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.attendance import AttendanceRecord
from app.services.attendance_calculator import AttendanceCalculator


async def main() -> None:
    async with SessionLocal() as db:
        result = await db.execute(
            select(AttendanceRecord.owner_id, AttendanceRecord.punch_day).distinct()
        )
        pairs = [(r[0], r[1]) for r in result.all() if r[0] and r[1]]
        calc = AttendanceCalculator(db)
        for owner_id, work_day in pairs:
            await calc.recalculate(owner_id, work_day)
        await db.commit()
        print(f"backfilled {len(pairs)} daily rows")


if __name__ == "__main__":
    asyncio.run(main())
