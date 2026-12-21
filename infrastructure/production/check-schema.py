"""Read-only startup gate. Never applies migrations."""
import asyncio
import os
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def main():
    expected = set(ScriptDirectory.from_config(Config("/app/alembic.ini")).get_heads())
    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            actual = set((await conn.execute(text("SELECT version_num FROM alembic_version"))).scalars())
        if len(expected) != 1 or actual != expected:
            raise SystemExit("Database migration head mismatch; run the approved migration command")
        print("Database migration head verified")
    finally:
        await engine.dispose()

asyncio.run(main())
