from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.base import Base


def _resolve_database_url() -> str:
    """`.env` 里 DATABASE_URL 为空时回退本地 sqlite，避免 import 阶段直接崩溃。"""
    url = (settings.database_url or "").strip()
    return url or "sqlite+aiosqlite:///./email_dev.db"


engine: AsyncEngine = create_async_engine(_resolve_database_url(), pool_pre_ping=True)
SessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return SessionLocal


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with get_session_factory()() as session:
        yield session


async def init_db() -> None:
    """创建表结构；注册助手 + 邮件/日程/OA 模型，并做增量列补丁。"""
    import app.models  # noqa: F401

    url = _resolve_database_url()
    is_postgres = "postgresql" in url

    # 生产环境的结构只允许由 Alembic 管理，避免多实例启动时执行 DDL。
    if settings.app_env == "production":
        return

    async with engine.begin() as conn:
        # 先让 SQLAlchemy 按依赖顺序创建完整模型；旧实现提前创建带
        # conversations 外键的任务表，会让全新 PostgreSQL 初始化失败。
        await conn.run_sync(Base.metadata.create_all)
        await _ensure_business_owner_columns(conn)
        # RAG 增量列（rating/feedback/content_hash/version 等）SQLite / Postgres 都要跑
        await _ensure_rag_owner_columns(conn)
        if not is_postgres:
            # SQLite：补齐 email / workflow / owner 相关列
            await _ensure_email_source_column(conn)
            await _ensure_email_mailbox_column(conn)
            await _ensure_workflow_run_columns(conn)
            await _ensure_agent_runs_table(conn)
            return

        # Phase1 incremental column for existing DBs (PostgreSQL)
        await conn.execute(
            text(
                "ALTER TABLE conversations "
                "ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE uploaded_files "
                "ADD COLUMN IF NOT EXISTS summary TEXT NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE conversations "
                "ADD COLUMN IF NOT EXISTS owner_id VARCHAR(36) NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE uploaded_files "
                "ADD COLUMN IF NOT EXISTS owner_id VARCHAR(36) NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE uploaded_files "
                "ADD COLUMN IF NOT EXISTS content_hash VARCHAR(64) NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS generated_artifacts ("
                "filename VARCHAR(256) PRIMARY KEY, "
                "owner_id VARCHAR(36) NOT NULL DEFAULT '', "
                "created_at TIMESTAMPTZ DEFAULT NOW()"
                ")"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_generated_artifacts_owner_id "
                "ON generated_artifacts (owner_id)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE messages "
                "ADD COLUMN IF NOT EXISTS artifacts TEXT NOT NULL DEFAULT ''"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE messages "
                "ADD COLUMN IF NOT EXISTS stopped BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        await _ensure_rag_owner_columns(conn)
        await _ensure_calendar_columns(conn)
        await _ensure_email_source_column(conn)
        await _ensure_email_mailbox_column(conn)
        await _ensure_workflow_run_columns(conn)


async def _ensure_assistant_tasks_table(conn) -> None:
    """旧库 tasks 曾为统一任务表（TaskRecord）；助手模块需独立会话任务表。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect, text as sql_text

        inspector = inspect(sync_conn)
        if not inspector.has_table("tasks"):
            sync_conn.execute(
                sql_text(
                    "CREATE TABLE tasks ("
                    "id VARCHAR(36) PRIMARY KEY, "
                    "conversation_id VARCHAR(36) NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, "
                    "owner_id VARCHAR(36) NOT NULL DEFAULT '', "
                    "text VARCHAR(255) NOT NULL, "
                    "team VARCHAR(64) NOT NULL DEFAULT '待分配', "
                    "owner VARCHAR(64) NOT NULL DEFAULT '待分配', "
                    "due VARCHAR(64) NOT NULL DEFAULT '待定', "
                    "done BOOLEAN NOT NULL DEFAULT FALSE, "
                    "created_at TIMESTAMPTZ DEFAULT NOW()"
                    ")"
                )
            )
            sync_conn.execute(
                sql_text(
                    "CREATE INDEX IF NOT EXISTS ix_tasks_conversation_id "
                    "ON tasks (conversation_id)"
                )
            )
            sync_conn.execute(
                sql_text("CREATE INDEX IF NOT EXISTS ix_tasks_owner_id ON tasks (owner_id)")
            )
            return

        cols = {c["name"] for c in inspector.get_columns("tasks")}
        if "conversation_id" in cols:
            return

        # 旧 schema（agent/module/status）→ task_records，再建助手 tasks
        if "agent" in cols:
            if inspector.has_table("task_records"):
                sync_conn.execute(sql_text("DROP TABLE tasks"))
            else:
                sync_conn.execute(sql_text("ALTER TABLE tasks RENAME TO task_records"))

        sync_conn.execute(
            sql_text(
                "CREATE TABLE IF NOT EXISTS tasks ("
                "id VARCHAR(36) PRIMARY KEY, "
                "conversation_id VARCHAR(36) NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, "
                "owner_id VARCHAR(36) NOT NULL DEFAULT '', "
                "text VARCHAR(255) NOT NULL, "
                "team VARCHAR(64) NOT NULL DEFAULT '待分配', "
                "owner VARCHAR(64) NOT NULL DEFAULT '待分配', "
                "due VARCHAR(64) NOT NULL DEFAULT '待定', "
                "done BOOLEAN NOT NULL DEFAULT FALSE, "
                "created_at TIMESTAMPTZ DEFAULT NOW()"
                ")"
            )
        )
        sync_conn.execute(
            sql_text(
                "CREATE INDEX IF NOT EXISTS ix_tasks_conversation_id "
                "ON tasks (conversation_id)"
            )
        )
        sync_conn.execute(
            sql_text("CREATE INDEX IF NOT EXISTS ix_tasks_owner_id ON tasks (owner_id)")
        )

    await conn.run_sync(_sync)


async def _ensure_rag_owner_columns(conn) -> None:
    """RAG / Browser 模块增量列（兼容 SQLite：无 IF NOT EXISTS 的 ADD COLUMN）。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect, text as sql_text

        inspector = inspect(sync_conn)
        dialect = sync_conn.dialect.name

        def _add_col(table: str, col: str, ddl: str) -> None:
            if not inspector.has_table(table):
                return
            cols = {c["name"] for c in inspector.get_columns(table)}
            if col in cols:
                return
            sync_conn.execute(sql_text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))

        def _add_index(name: str, table: str, column: str) -> None:
            if not inspector.has_table(table):
                return
            sync_conn.execute(
                sql_text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({column})")
            )

        _add_col("knowledge_bases", "owner_id", "owner_id VARCHAR(36) NOT NULL DEFAULT ''")
        _add_index("ix_knowledge_bases_owner_id", "knowledge_bases", "owner_id")

        _add_col("documents", "owner_id", "owner_id VARCHAR(36) NOT NULL DEFAULT ''")
        _add_index("ix_documents_owner_id", "documents", "owner_id")
        _add_col("documents", "content_hash", "content_hash VARCHAR(64) NOT NULL DEFAULT ''")
        _add_col("documents", "version", "version INTEGER NOT NULL DEFAULT 1")
        _add_index("ix_documents_content_hash", "documents", "content_hash")

        _add_col("rag_query_logs", "owner_id", "owner_id VARCHAR(36) NOT NULL DEFAULT ''")
        _add_index("ix_rag_query_logs_owner_id", "rag_query_logs", "owner_id")
        _add_col("rag_query_logs", "rating", "rating INTEGER NOT NULL DEFAULT 0")
        _add_col("rag_query_logs", "feedback", "feedback TEXT NOT NULL DEFAULT ''")

        _add_col("browser_runs", "owner_id", "owner_id VARCHAR(36) NOT NULL DEFAULT ''")
        _add_index("ix_browser_runs_owner_id", "browser_runs", "owner_id")

        # pgvector HNSW 仅 Postgres；SQLite 跳过
        if dialect == "postgresql" and inspector.has_table("chunks"):
            sync_conn.execute(
                sql_text(
                    "CREATE INDEX IF NOT EXISTS ix_chunks_embedding_hnsw "
                    "ON chunks USING hnsw (embedding vector_cosine_ops)"
                )
            )

    await conn.run_sync(_sync)


async def _ensure_calendar_columns(conn) -> None:
    """兼容早期日程表结构，补齐当前 CalendarEvent 模型字段。"""

    for statement in (
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS event_type VARCHAR(64) NOT NULL DEFAULT 'my'",
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS color VARCHAR(32) NOT NULL DEFAULT '#246BFE'",
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS participants VARCHAR(500) NOT NULL DEFAULT ''",
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS send_invite BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS related_email_id INTEGER",
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS related_oa_id INTEGER",
        "ALTER TABLE calendar_events ADD COLUMN IF NOT EXISTS account_email VARCHAR(255) NOT NULL DEFAULT ''",
    ):
        await conn.execute(text(statement))


async def _ensure_business_owner_columns(conn) -> None:
    """仅用于开发环境兼容旧库；生产结构必须通过 Alembic 迁移。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect, text as sql_text

        inspector = inspect(sync_conn)
        for table in (
            "emails",
            "calendar_events",
            "oa_flows",
            "workflows",
            "knowledge_bases",
            "documents",
            "rag_query_logs",
            "browser_runs",
            "task_records",
        ):
            if not inspector.has_table(table):
                continue
            columns = {column["name"] for column in inspector.get_columns(table)}
            if "owner_id" not in columns:
                sync_conn.execute(
                    sql_text(
                        f"ALTER TABLE {table} ADD COLUMN "
                        "owner_id VARCHAR(36) NOT NULL DEFAULT ''"
                    )
                )
            sync_conn.execute(
                sql_text(
                    f"CREATE INDEX IF NOT EXISTS ix_{table}_owner_id "
                    f"ON {table} (owner_id)"
                )
            )

    await conn.run_sync(_sync)


async def _ensure_workflow_run_columns(conn) -> None:
    """已有库补齐 workflow_runs 增量列。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect, text as sql_text

        inspector = inspect(sync_conn)
        if not inspector.has_table("workflow_runs"):
            return
        cols = {c["name"] for c in inspector.get_columns("workflow_runs")}
        dialect = sync_conn.dialect.name
        json_cols = {"nodes", "edges", "result_snapshot"}
        for col in (
            "owner_id",
            "name",
            "nodes",
            "edges",
            "paused_node_id",
            "review_decision",
            "result_snapshot",
        ):
            if col in cols:
                continue
            if dialect == "postgresql":
                if col in json_cols:
                    default = "'[]'::jsonb" if col != "result_snapshot" else "'{}'::jsonb"
                    sync_conn.execute(
                        sql_text(
                            f"ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS {col} JSONB DEFAULT {default}"
                        )
                    )
                elif col == "owner_id":
                    sync_conn.execute(
                        sql_text(
                            "ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS owner_id VARCHAR(64) DEFAULT ''"
                        )
                    )
                elif col == "name":
                    sync_conn.execute(
                        sql_text(
                            "ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS name VARCHAR(200) DEFAULT ''"
                        )
                    )
                elif col == "paused_node_id":
                    sync_conn.execute(
                        sql_text(
                            "ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS paused_node_id VARCHAR(64)"
                        )
                    )
                elif col == "review_decision":
                    sync_conn.execute(
                        sql_text(
                            "ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS review_decision VARCHAR(32)"
                        )
                    )
            else:
                if col in json_cols:
                    default = "'[]'" if col != "result_snapshot" else "'{}'"
                    sync_conn.execute(
                        sql_text(f"ALTER TABLE workflow_runs ADD COLUMN {col} TEXT DEFAULT {default} NOT NULL")
                    )
                elif col == "owner_id":
                    sync_conn.execute(
                        sql_text("ALTER TABLE workflow_runs ADD COLUMN owner_id VARCHAR(64) DEFAULT '' NOT NULL")
                    )
                elif col == "name":
                    sync_conn.execute(
                        sql_text("ALTER TABLE workflow_runs ADD COLUMN name VARCHAR(200) DEFAULT '' NOT NULL")
                    )
                elif col == "paused_node_id":
                    sync_conn.execute(
                        sql_text("ALTER TABLE workflow_runs ADD COLUMN paused_node_id VARCHAR(64)")
                    )
                elif col == "review_decision":
                    sync_conn.execute(
                        sql_text("ALTER TABLE workflow_runs ADD COLUMN review_decision VARCHAR(32)")
                    )

    await conn.run_sync(_sync)


async def _ensure_agent_runs_table(conn) -> None:
    """确保 agent_runs 表存在（旧 SQLite 库可能未创建）。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect

        inspector = inspect(sync_conn)
        if inspector.has_table("agent_runs"):
            return
        # create_all 已执行；若仍缺失则按模型补建
        from app.db.base import Base
        from app.models.workflow import AgentRun  # noqa: F401

        AgentRun.__table__.create(sync_conn, checkfirst=True)

    await conn.run_sync(_sync)


async def _ensure_email_source_column(conn) -> None:
    """已有库不会自动加列，演示/真实模式依赖 emails.source。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect, text as sql_text

        inspector = inspect(sync_conn)
        if not inspector.has_table("emails"):
            return
        cols = {c["name"] for c in inspector.get_columns("emails")}
        if "source" in cols:
            return
        dialect = sync_conn.dialect.name
        if dialect == "postgresql":
            sync_conn.execute(
                sql_text("ALTER TABLE emails ADD COLUMN source VARCHAR(32) NOT NULL DEFAULT 'demo'")
            )
        else:
            sync_conn.execute(
                sql_text("ALTER TABLE emails ADD COLUMN source VARCHAR(32) DEFAULT 'demo' NOT NULL")
            )

    await conn.run_sync(_sync)


async def _ensure_email_mailbox_column(conn) -> None:
    """按登录邮箱隔离收件箱。"""

    def _sync(sync_conn) -> None:
        from sqlalchemy import inspect, text as sql_text

        inspector = inspect(sync_conn)
        if not inspector.has_table("emails"):
            return
        cols = {c["name"] for c in inspector.get_columns("emails")}
        if "mailbox" in cols:
            return
        dialect = sync_conn.dialect.name
        if dialect == "postgresql":
            sync_conn.execute(
                sql_text("ALTER TABLE emails ADD COLUMN mailbox VARCHAR(255) NOT NULL DEFAULT ''")
            )
        else:
            sync_conn.execute(
                sql_text("ALTER TABLE emails ADD COLUMN mailbox VARCHAR(255) DEFAULT '' NOT NULL")
            )

    await conn.run_sync(_sync)
