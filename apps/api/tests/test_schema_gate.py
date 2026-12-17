"""Starting ATLAS must never migrate a database that already holds data unless asked to."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, text

from alembic import command
from app.scripts import schema
from tests.bootstrap import API_ROOT, ensure_database, postgres_url

NAME = "atlas_rehearsal_gate"
URL = postgres_url(NAME)


@pytest.fixture(autouse=True)
def empty_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    ensure_database(NAME)
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", URL)
    monkeypatch.delenv("ATLAS_AUTO_MIGRATE", raising=False)
    engine = create_engine(URL)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    yield


def _upgrade(revision: str) -> None:
    command.upgrade(Config(str(API_ROOT / "alembic.ini")), revision)


def _revision() -> str | None:
    return schema.inspect_database(URL).current


def test_an_empty_database_is_initialised(capsys: pytest.CaptureFixture[str]) -> None:
    assert schema.main(["ensure"]) == schema.INITIALISED
    assert _revision() == schema.head_revision()
    assert f"{NAME}" in capsys.readouterr().out


def test_an_older_database_is_left_alone(capsys: pytest.CaptureFixture[str]) -> None:
    _upgrade("20261206_0067")

    assert schema.main(["ensure"]) == schema.BEHIND
    assert _revision() == "20261206_0067"
    output = capsys.readouterr().out
    assert "20261206_0067" in output and "--migrate" in output


@pytest.mark.parametrize("how", ["flag", "environment"])
def test_an_older_database_is_migrated_only_on_request(
    how: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _upgrade("20261206_0067")
    if how == "environment":
        monkeypatch.setenv("ATLAS_AUTO_MIGRATE", "true")

    assert schema.main(["ensure", "--migrate"] if how == "flag" else ["ensure"]) == schema.OK
    assert _revision() == schema.head_revision()


def test_status_never_changes_anything() -> None:
    assert schema.main(["status"]) == schema.BEHIND
    assert _revision() is None


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE stranger (id int)",
        "CREATE TABLE alembic_version (version_num varchar(32)); "
        "INSERT INTO alembic_version VALUES ('29990101_9999')",
    ],
)
def test_an_unrecognised_database_is_refused_even_with_migrate(statement: str) -> None:
    engine = create_engine(URL)
    with engine.begin() as connection:
        connection.execute(text(statement))
    engine.dispose()

    assert schema.main(["ensure", "--migrate"]) == schema.UNKNOWN


def test_the_password_is_never_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(
        "ALEMBIC_DATABASE_URL", "postgresql+psycopg://someone:not-a-real-secret@127.0.0.1:1/x"
    )

    assert schema.main(["status"]) == schema.UNREACHABLE
    captured = capsys.readouterr()
    assert "not-a-real-secret" not in captured.out + captured.err
    assert "127.0.0.1:1/x" in captured.out
