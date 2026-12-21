from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Iterable, List

from funnel.db import DATA_TABLES
from funnel.importer import ImportResult, import_lines
from funnel.report import Row, daily_report, total

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "funnel" / "data" / "events.jsonl"
DAY = date(2026, 7, 11)


def sample_lines() -> List[str]:
    return [line for line in SAMPLE.read_text(encoding="utf-8").splitlines() if line.strip()]


def ev(**fields) -> str:
    return json.dumps(fields, ensure_ascii=False)




def load(conn, lines: Iterable[str], name: str = "test") -> ImportResult:
    result = ImportResult()
    import_lines(conn, list(lines), name, result)
    return result


def summary(conn, day: date = DAY) -> Row:
    return total(daily_report(conn, day))


def numbers(conn, day: date = DAY):
    t = summary(conn, day)
    return t.leads, t.first_prepayments, t.house_nights


def by_channel(conn, day: date = DAY):
    return {r.channel: (r.leads, r.first_prepayments, r.house_nights)
            for r in daily_report(conn, day) if not r.is_total}


def snapshot(conn):
    """Всё содержимое базы, для сравнения состояний."""
    return {t: sorted(tuple(r) for r in conn.execute(f"SELECT * FROM {t}")) for t in DATA_TABLES}
