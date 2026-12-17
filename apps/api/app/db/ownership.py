"""Which process is working on a record, held as a PostgreSQL advisory lock.

The server drops the lock when the owner's connection ends, so a crashed worker's records
become recoverable while a slow but living one keeps them. A hung process keeps its lock
until it is stopped, and a transaction-pooling proxy would break this.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import get_settings

# Separate from the request pool: a lock connection is held for a whole operation.
_engine = create_engine(
    get_settings().database_url,
    isolation_level="AUTOCOMMIT",
    pool_size=2,
    max_overflow=18,
    pool_pre_ping=True,
)
_KEY = "hashtextextended(:key, 0)"


@contextmanager
def owned(kind: str, record_id: object) -> Iterator[bool]:
    """Yield True while this process owns the record, False if another one does."""

    params = {"key": f"{kind}:{record_id}"}
    with _engine.connect() as connection:
        acquired = bool(connection.scalar(text(f"SELECT pg_try_advisory_lock({_KEY})"), params))
        try:
            yield acquired
        finally:
            if acquired:
                try:
                    connection.execute(text(f"SELECT pg_advisory_unlock({_KEY})"), params)
                except Exception:
                    connection.invalidate()  # closing the connection releases the lock
                    raise


def claim_abandoned(db: Session, kind: str, record_id: object) -> bool:
    """Lock a record nobody owns until this transaction ends.

    Re-read the record afterwards: its owner may have finished just before releasing it.
    """

    query = text(f"SELECT pg_try_advisory_xact_lock({_KEY})")
    return bool(db.scalar(query, {"key": f"{kind}:{record_id}"}))
