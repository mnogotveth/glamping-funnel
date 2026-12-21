"""Сценарий из задания: итог, дубли, повторный импорт, любой порядок."""

import random
from itertools import permutations

import pytest

from funnel import db
from tests.helpers import by_channel, load, numbers, sample_lines, snapshot

EXPECTED = (3, 1, 2)  # заявки, первые предоплаты, домо-ночи


def test_sample_totals(conn):
    result = load(conn, sample_lines())
    assert not result.errors
    assert numbers(conn) == EXPECTED


def test_sample_by_channel(conn):
    load(conn, sample_lines())
    assert by_channel(conn) == {
        "vk:vk-1": (1, 1, 2),       # заявка А, бронь B1, предоплата P1
        "vk:vk-2": (1, 0, 0),       # заявка Б, бронь B2 отменена до оплаты
        "site:yandex": (1, 0, 0),   # форма В, utm из визита V1, пришедшего позже
    }


def test_duplicates_are_detected_not_stored(conn):
    result = load(conn, sample_lines())
    assert result.duplicates == 2           # повтор заявки А и повтор P1
    assert result.conflicts == 0
    assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 2


def test_reimport_gives_same_numbers_and_same_db(conn):
    load(conn, sample_lines())
    before = snapshot(conn)
    for _ in range(3):
        result = load(conn, sample_lines())
        assert result.inserted == 0
        assert result.duplicates == len(sample_lines())
        assert numbers(conn) == EXPECTED
    assert snapshot(conn) == before


def test_reversed_order(conn):
    load(conn, reversed(sample_lines()))
    assert numbers(conn) == EXPECTED
    assert by_channel(conn)["site:yandex"] == (1, 0, 0)


@pytest.mark.parametrize("seed", range(200))
def test_random_order_gives_same_db(seed):
    """Любая перестановка событий даёт ту же базу и те же цифры."""
    reference = db.connect(":memory:")
    load(reference, sample_lines())
    expected_db = snapshot(reference)

    lines = sample_lines()
    random.Random(seed).shuffle(lines)
    shuffled = db.connect(":memory:")
    load(shuffled, lines)
    assert snapshot(shuffled) == expected_db
    assert numbers(shuffled) == EXPECTED


def test_every_order_of_entities(conn):
    """Все 120 порядков пяти сущностей сценария (заявки, визит, брони, отмена, оплаты)."""
    lines = sample_lines()
    groups = {
        "leads": lines[0:4],
        "booking_b1": [lines[4]],
        "payments": [lines[5], lines[6], lines[10]],
        "booking_b2_and_cancel": [lines[7], lines[8]],
        "visit": [lines[9]],
    }
    for order in permutations(groups):
        c = db.connect(":memory:")
        load(c, [line for g in order for line in groups[g]])
        assert numbers(c) == EXPECTED, order
        c.close()


def test_events_split_across_runs_in_any_order(tmp_path):
    """Части сценария приходят разными запусками импорта, в обратном порядке."""
    lines = sample_lines()
    c = db.connect(tmp_path / "funnel.sqlite3")
    for i in reversed(range(0, len(lines), 3)):
        load(c, lines[i:i + 3])
    c.close()

    c = db.connect(tmp_path / "funnel.sqlite3")  # база переживает переоткрытие
    assert numbers(c) == EXPECTED
    load(c, lines)
    assert numbers(c) == EXPECTED
    c.close()
