"""Дневная сводка: запускает sql/daily_report.sql и форматирует результат."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date
from typing import List

from .db import read_sql
from .moscow import day_bounds_utc

COLUMNS = ("channel", "leads", "first_prepayments", "house_nights")
HEADERS = ("Канал", "Заявки", "Первые предоплаты", "Домо-ночи")


@dataclass(frozen=True)
class Row:
    channel: str
    is_total: bool
    leads: int
    first_prepayments: int
    house_nights: int


def daily_report(conn: sqlite3.Connection, day: date) -> List[Row]:
    start, end = day_bounds_utc(day)
    cur = conn.execute(read_sql("daily_report.sql"), {"day_start": start, "day_end": end})
    return [
        Row(r["channel"], bool(r["is_total"]), int(r["leads"]),
            int(r["first_prepayments"]), int(r["house_nights"]))
        for r in cur
    ]


def total(rows: List[Row]) -> Row:
    return next(r for r in rows if r.is_total)


def format_table(rows: List[Row], day: date) -> str:
    cells = [HEADERS] + [tuple(str(getattr(r, c)) for c in COLUMNS) for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(HEADERS))]

    def line(row) -> str:
        first = row[0].ljust(widths[0])
        rest = (v.rjust(w) for v, w in zip(row[1:], widths[1:]))
        return "  ".join([first, *rest])

    sep = "  ".join("-" * w for w in widths)
    out = [f"Сводка за {day.isoformat()} (МСК)", line(cells[0]), sep]
    for row, r in zip(cells[1:], rows):
        if r.is_total:
            out.append(sep)
        out.append(line(row))
    return "\n".join(out)


def format_json(rows: List[Row], day: date) -> str:
    data = {
        "date": day.isoformat(),
        "timezone": "Europe/Moscow",
        "total": {c: getattr(total(rows), c) for c in COLUMNS[1:]},
        "by_channel": [
            {c: v for c, v in asdict(r).items() if c != "is_total"}
            for r in rows if not r.is_total
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def format_csv(rows: List[Row], day: date) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(("date",) + COLUMNS)
    for r in rows:
        writer.writerow((day.isoformat(),) + tuple(getattr(r, c) for c in COLUMNS))
    return buf.getvalue().rstrip("\n")


FORMATS = {"table": format_table, "json": format_json, "csv": format_csv}
