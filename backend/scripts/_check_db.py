"""One-off DB connectivity check using app settings (no secrets on CLI)."""
import asyncio

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import refresh_engine_from_settings, get_session_factory


async def main() -> None:
    get_settings.cache_clear()
    await refresh_engine_from_settings()
    url = get_settings().database_url
    print("database_url host:", url.split("@")[-1] if "@" in url else url)
    async with get_session_factory()() as session:
        await session.execute(text("SELECT 1"))
    print("db_check: ok")


if __name__ == "__main__":
    asyncio.run(main())
