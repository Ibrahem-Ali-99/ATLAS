"""Persistent failed-login counters shared by API processes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.identity.models import LoginRateLimit


def clear_login_attempts(db: Session | None = None) -> None:
    """Clear counters for disposable test data; production calls use no clear path."""

    if db is not None:
        db.execute(delete(LoginRateLimit))
        db.commit()


def login_is_limited(db: Session, client_key: str, email: str) -> bool:
    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.login_window_seconds)
    keys = (f"client:{client_key}", f"email:{email}")
    counters = {
        row.bucket_key: row.failure_count
        for row in db.scalars(select(LoginRateLimit).where(LoginRateLimit.bucket_key.in_(keys)))
        if row.window_started_at >= cutoff
    }
    return (
        counters.get(keys[0], 0) >= settings.login_client_limit
        or counters.get(keys[1], 0) >= settings.login_email_limit
    )


def note_login_failure(db: Session, client_key: str, email: str) -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=settings.login_window_seconds)
    for key in (f"client:{client_key}", f"email:{email}"):
        statement = insert(LoginRateLimit).values(
            bucket_key=key,
            failure_count=1,
            window_started_at=now,
            updated_at=now,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[LoginRateLimit.bucket_key],
            set_={
                "failure_count": case(
                    (LoginRateLimit.window_started_at < cutoff, 1),
                    else_=LoginRateLimit.failure_count + 1,
                ),
                "window_started_at": case(
                    (LoginRateLimit.window_started_at < cutoff, now),
                    else_=LoginRateLimit.window_started_at,
                ),
                "updated_at": now,
            },
        )
        db.execute(statement)
    db.commit()


def note_login_success(db: Session, email: str) -> None:
    db.execute(delete(LoginRateLimit).where(LoginRateLimit.bucket_key == f"email:{email}"))
    db.commit()


def flow_is_limited(db: Session, flow: str, client_key: str, identity: str) -> bool:
    """Check a persistent per-flow client and identity budget."""

    settings = get_settings()
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.login_window_seconds)
    keys = (f"{flow}:client:{client_key}", f"{flow}:identity:{identity}")
    counters = {
        row.bucket_key: row.failure_count
        for row in db.scalars(select(LoginRateLimit).where(LoginRateLimit.bucket_key.in_(keys)))
        if row.window_started_at >= cutoff
    }
    return (
        counters.get(keys[0], 0) >= settings.login_client_limit
        or counters.get(keys[1], 0) >= settings.login_email_limit
    )


def note_flow_attempt(db: Session, flow: str, client_key: str, identity: str) -> None:
    """Atomically record a sensitive-flow attempt in the shared database."""

    settings = get_settings()
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=settings.login_window_seconds)
    for key in (f"{flow}:client:{client_key}", f"{flow}:identity:{identity}"):
        statement = insert(LoginRateLimit).values(
            bucket_key=key,
            failure_count=1,
            window_started_at=now,
            updated_at=now,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[LoginRateLimit.bucket_key],
            set_={
                "failure_count": case(
                    (LoginRateLimit.window_started_at < cutoff, 1),
                    else_=LoginRateLimit.failure_count + 1,
                ),
                "window_started_at": case(
                    (LoginRateLimit.window_started_at < cutoff, now),
                    else_=LoginRateLimit.window_started_at,
                ),
                "updated_at": now,
            },
        )
        db.execute(statement)
    db.commit()
