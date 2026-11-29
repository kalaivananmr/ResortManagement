from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)


@event.listens_for(engine, "connect")
def _set_search_path(dbapi_conn, _record):  # noqa: ANN001
    with dbapi_conn.cursor() as cur:
        cur.execute("SET search_path TO resort_app, public")
        cur.execute("SET TIME ZONE 'UTC'")
        # Fail fast instead of hanging: a lock wait or an abandoned transaction becomes an error.
        cur.execute("SET lock_timeout = '30s'")
        cur.execute("SET idle_in_transaction_session_timeout = '5min'")
    dbapi_conn.commit()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
