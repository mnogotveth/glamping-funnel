"""Идемпотентный импорт событий.

Каждое событие пишется в свою таблицу по естественному ключу
(`INSERT ... ON CONFLICT DO NOTHING`). Поэтому:

* повтор события (тот же ключ, то же содержимое) ничего не меняет;
* повторный запуск импорта на тех же файлах даёт ту же базу;
* порядок событий не важен: таблицы не ссылаются друг на друга,
  связи (бронь и заявка, оплата и бронь, форма и визит) строит сводка.

Если ключ уже есть, а содержимое другое, сохранённая версия остаётся,
а расхождение пишется в `import_conflicts`.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterable, List, Optional, Tuple, Union

from .db import DATA_TABLES
from .events import EventError, Record, parse_line

INSERTED, DUPLICATE, CONFLICT = "inserted", "duplicate", "conflict"


@dataclass
class LineError:
    file: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.message}"


@dataclass
class ImportResult:
    counts: Counter = field(default_factory=Counter)   # (table, outcome) -> количество
    errors: List[LineError] = field(default_factory=list)

    @property
    def inserted(self) -> int:
        return sum(n for (_, outcome), n in self.counts.items() if outcome == INSERTED)

    @property
    def duplicates(self) -> int:
        return sum(n for (_, outcome), n in self.counts.items() if outcome == DUPLICATE)

    @property
    def conflicts(self) -> int:
        return sum(n for (_, outcome), n in self.counts.items() if outcome == CONFLICT)


def store(conn: sqlite3.Connection, record: Record) -> str:
    """Пишет запись и возвращает INSERTED, DUPLICATE или CONFLICT."""
    columns = list(record.values)
    key_cols = ", ".join(record.key)
    cur = conn.execute(
        f"INSERT INTO {record.table} ({', '.join(columns)}) "
        f"VALUES ({', '.join('?' for _ in columns)}) "
        f"ON CONFLICT ({key_cols}) DO NOTHING",
        [record.values[c] for c in columns],
    )
    if cur.rowcount == 1:
        return INSERTED

    where = " AND ".join(f"{k} = ?" for k in record.key)
    row = conn.execute(
        f"SELECT {', '.join(columns)} FROM {record.table} WHERE {where}",
        record.key_values,
    ).fetchone()
    stored = {c: row[c] for c in columns}
    if stored == record.values:
        return DUPLICATE

    conn.execute(
        "INSERT INTO import_conflicts (entity, entity_key, stored, incoming) "
        "VALUES (?, ?, ?, ?) ON CONFLICT (entity, entity_key, incoming) DO NOTHING",
        (
            record.table,
            json.dumps(record.key_values, ensure_ascii=False),
            json.dumps(stored, ensure_ascii=False, sort_keys=True),
            json.dumps(record.values, ensure_ascii=False, sort_keys=True),
        ),
    )
    return CONFLICT


def import_lines(conn: sqlite3.Connection, lines: Iterable[Union[str, bytes]], name: str,
                 result: ImportResult) -> None:
    """Импорт одного источника в одной транзакции.

    Строки с ошибками пропускаются и попадают в `result.errors`, остальные
    записываются. После исправления файл можно просто загрузить ещё раз.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        for number, line in enumerate(lines, start=1):
            try:
                if isinstance(line, bytes):
                    line = decode_line(line)
                record = parse_line(line)
            except EventError as exc:
                result.errors.append(LineError(name, number, str(exc)))
                continue
            if record is None:
                continue
            try:
                outcome = store(conn, record)
            except (sqlite3.IntegrityError, OverflowError) as exc:  # ограничения схемы
                result.errors.append(LineError(name, number, f"отклонено базой: {exc}"))
                continue
            result.counts[(record.table, outcome)] += 1
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def decode_line(raw: bytes) -> str:
    """Байтовая строка в текст UTF-8. Битая кодировка портит только свою строку."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise EventError("строка не в кодировке UTF-8") from None


def import_files(conn: sqlite3.Connection, paths: Iterable[Union[str, Path]],
                 stdin: Optional[BinaryIO] = None) -> ImportResult:
    result = ImportResult()
    for path in paths:
        if str(path) == "-":
            stream = stdin if stdin is not None else sys.stdin.buffer
            import_lines(conn, stream, "<stdin>", result)
            continue
        with open(path, "rb") as fh:
            import_lines(conn, fh, str(path), result)
    return result


def table_counts(conn: sqlite3.Connection) -> List[Tuple[str, int]]:
    return [(t, conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in DATA_TABLES]
