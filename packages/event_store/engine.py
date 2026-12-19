"""The one SQLite engine per process (shared with the memory engine; never create a second).

Every connection loads sqlite-vec and sets WAL, busy_timeout and foreign keys. Transactions are
issued by us (pysqlite's implicit transactions are off): `BEGIN` for reads, `BEGIN IMMEDIATE`
for writes opened through `write_transaction`, so concurrent writers from different processes
queue on `busy_timeout` instead of failing on a lock upgrade.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import sqlite_vec
from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from shared.settings import Settings

IMMEDIATE = "memoryleak_immediate"


def build_engine(path: Path | str) -> Engine:
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn: Any, _: Any) -> None:
        dbapi_conn.isolation_level = None  # we emit BEGIN ourselves (see module docstring)
        dbapi_conn.enable_load_extension(True)
        sqlite_vec.load(dbapi_conn)
        dbapi_conn.enable_load_extension(False)
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn: Connection) -> None:
        conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get(IMMEDIATE) else "BEGIN")

    return engine


def create_engine_for(settings: Settings) -> Engine:
    settings.ensure_home()
    return build_engine(settings.database_path)


@contextmanager
def write_transaction(engine: Engine) -> Iterator[Connection]:
    """A write transaction that takes the database write lock up front (`BEGIN IMMEDIATE`)."""
    with engine.connect() as conn:
        conn.execution_options(**{IMMEDIATE: True})
        with conn.begin():
            yield conn


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
