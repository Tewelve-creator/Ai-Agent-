"""数据库初始化脚本：创建扩展 + 全部业务表。

用法（在 backend 目录）：
  python -m scripts.init_db
"""
import asyncio

from sqlalchemy import text

from app.db.base import Base
from app.db.session import engine
import app.models  # noqa: F401


async def main() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
        result = await conn.execute(
            text(
                """
                SELECT tablename FROM pg_tables
                WHERE schemaname = 'public'
                ORDER BY tablename
                """
            )
        )
        tables = [row[0] for row in result.fetchall()]
    print(f"OK: created/verified {len(tables)} tables")
    for name in tables:
        print(f"  - {name}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
