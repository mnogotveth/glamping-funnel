"""Подключение к SQLite и создание схемы."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Union

SQL_DIR = Path(__file__).with_name("sql")
DATA_TABLES = ("leads", "visits", "bookings", "booking_cancellations", "payments",
               "import_conflicts")


def read_sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def connect(path: Union[str, Path] = ":memory:", *, init: bool = True) -> sqlite3.Connection:
    """Открывает базу. С `init=True` создаёт таблицы и пересоздаёт представления.

    Транзакции управляются явно (`isolation_level=None` + BEGIN/COMMIT),
    чтобы импорт файла был атомарным и не зависел от неявной логики модуля sqlite3.
    Веб-сервер создаёт схему один раз при старте, а на запросы открывает
    подключения с `init=False`, чтобы не менять схему под параллельными чтениями.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    if init:
        conn.executescript(
            "BEGIN IMMEDIATE;\n" + read_sql("schema.sql") + read_sql("views.sql") + "\nCOMMIT;"
        )
    return conn
