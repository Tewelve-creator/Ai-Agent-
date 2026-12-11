"""Check production schema after migration; never edits the database."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import inspect
from app.db.session import engine
from app.db.base import Base
import app.models

async def main():
    async with engine.connect() as connection:
        def check(conn):
            inspector=inspect(conn)
            missing=[]
            for table in Base.metadata.sorted_tables:
                if not inspector.has_table(table.name):
                    missing.append(table.name);continue
                columns={column["name"] for column in inspector.get_columns(table.name)}
                missing.extend(table.name+"."+column.name for column in table.columns if column.name not in columns)
            return missing
        missing=await connection.run_sync(check)
    await engine.dispose()
    if missing:
        raise SystemExit("Schema is missing: "+", ".join(missing))
    print("Schema matches application models.")
if __name__ == "__main__":
    asyncio.run(main())
