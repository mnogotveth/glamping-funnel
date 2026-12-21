"""Файлы из examples/ дают то, что про них написано в README."""

from datetime import date

from funnel import db
from funnel.importer import import_files
from tests.helpers import ROOT, SAMPLE, by_channel, numbers, snapshot

EXAMPLES = ROOT / "examples"


def test_out_of_order_gives_same_db_as_sample(conn):
    reference = db.connect(":memory:")
    import_files(reference, [SAMPLE])

    result = import_files(conn, [EXAMPLES / "out-of-order.jsonl"])
    assert not result.errors
    assert numbers(conn) == (3, 1, 2)
    assert snapshot(conn) == snapshot(reference)


def test_with_errors_loads_good_lines_and_reports_bad(conn):
    result = import_files(conn, [EXAMPLES / "with-errors.jsonl"])
    assert result.inserted == 2
    assert [e.line for e in result.errors] == [2, 3, 4, 5, 7]
    assert numbers(conn) == (2, 0, 0)


def test_next_day(conn):
    import_files(conn, [SAMPLE, EXAMPLES / "next-day.jsonl"])
    assert numbers(conn, date(2026, 7, 11)) == (3, 1, 2)     # 11-е не изменилось
    assert numbers(conn, date(2026, 7, 12)) == (2, 1, 4)     # P3: 2 домика x 2 ночи, P4 доплата
    assert numbers(conn, date(2026, 7, 13)) == (1, 0, 0)     # 21:10 UTC это 00:10 МСК 13-го
    assert by_channel(conn, date(2026, 7, 12))["vk:vk-1"] == (1, 1, 4)


def test_conflict_is_logged_and_numbers_stay(conn):
    import_files(conn, [SAMPLE])
    result = import_files(conn, [EXAMPLES / "conflict.jsonl"])
    assert result.conflicts == 1 and result.inserted == 0
    assert numbers(conn) == (3, 1, 2)
    amount = conn.execute("SELECT amount_kopecks FROM payments WHERE payment_id = 'P1'").fetchone()[0]
    assert amount == 700000  # сохранённая версия не перезаписана
