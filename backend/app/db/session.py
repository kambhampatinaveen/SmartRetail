from collections.abc import Generator
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.perf import attach_query_listeners

# Single shared engine with connection pooling tuned for remote Aiven PostgreSQL.
# pool_pre_ping keeps long-lived pooled connections healthy across idle drops.
# SQL echo is off by default (enable with SQL_ECHO=true when debugging queries).
_sql_echo = os.getenv("SQL_ECHO", "false").strip().lower() in ("1", "true", "yes")

engine = create_engine(
    settings.DATABASE_URL,
    echo=_sql_echo,
    pool_size=10,
    max_overflow=20,
    pool_timeout=30,
    pool_recycle=300,
    pool_pre_ping=True,
    future=True,
)
attach_query_listeners(engine)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
