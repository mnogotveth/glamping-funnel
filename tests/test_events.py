"""Проверка входных событий и обработка плохих строк."""

import pytest

from funnel.events import EventError, parse_event, parse_line, parse_timestamp
from tests.helpers import ev, load, numbers

GOOD_LEAD = dict(type="lead", source="vk", cabinet_id="vk-1", lead_id="42",
                 created_at="2026-07-11T10:00:00+03:00")


@pytest.mark.parametrize("value, expected", [
    ("2026-07-11T10:00:00+03:00", "2026-07-11T07:00:00.000000Z"),
    ("2026-07-11T07:00:00Z", "2026-07-11T07:00:00.000000Z"),
    ("2026-07-11T10:00:00", "2026-07-11T07:00:00.000000Z"),
    ("2026-07-11 10:00:00.5+03:00", "2026-07-11T07:00:00.500000Z"),
])
def test_timestamps_normalized_to_utc(value, expected):
    assert parse_timestamp(value) == expected


@pytest.mark.parametrize("event, message", [
    ({**GOOD_LEAD, "type": "order"}, "неизвестный type"),
    ({k: v for k, v in GOOD_LEAD.items() if k != "lead_id"}, "lead_id"),
    ({**GOOD_LEAD, "source": "telegram"}, "source"),
    ({k: v for k, v in GOOD_LEAD.items() if k != "cabinet_id"}, "cabinet_id"),
    ({**GOOD_LEAD, "visit_id": "V1"}, "visit_id"),
    ({**GOOD_LEAD, "lead_id": "4 2"}, "lead_id"),
    ({**GOOD_LEAD, "lead_id": True}, "lead_id"),
    ({**GOOD_LEAD, "created_at": "вчера"}, "created_at"),
    ({"type": "lead", "source": "site", "cabinet_id": "x", "lead_id": "F1",
      "created_at": "2026-07-11T10:00:00"}, "cabinet_id"),
    ({"type": "booking", "booking_id": "B1", "houses": 1, "check_in": "2026-07-17",
      "check_out": "2026-07-17", "created_at": "2026-07-11T10:00:00"}, "check_out"),
    ({"type": "booking", "booking_id": "B1", "houses": 0, "check_in": "2026-07-17",
      "check_out": "2026-07-18", "created_at": "2026-07-11T10:00:00"}, "houses"),
    ({"type": "booking", "booking_id": "B1", "lead": "42", "check_in": "2026-07-17",
      "check_out": "2026-07-18", "created_at": "2026-07-11T10:00:00"}, "lead"),
    ({"type": "payment", "payment_id": "P1", "booking_id": "B1", "amount": "-5",
      "paid_at": "2026-07-11T10:00:00"}, "amount"),
    ({"type": "payment", "payment_id": "P1", "booking_id": "B1", "amount": "1.005",
      "paid_at": "2026-07-11T10:00:00"}, "amount"),
    ({"type": "payment", "payment_id": "P1", "booking_id": "B1", "amount": "NaN",
      "paid_at": "2026-07-11T10:00:00"}, "amount"),
    ([1, 2], "JSON-объектом"),
])
def test_invalid_events(event, message):
    with pytest.raises(EventError, match=message):
        parse_event(event)


def test_booking_defaults_to_one_house():
    record = parse_event({"type": "booking", "booking_id": "B1", "check_in": "2026-07-17",
                          "check_out": "2026-07-19", "created_at": "2026-07-11T10:00:00"})
    assert record.values["houses"] == 1 and record.values["house_nights"] == 2


def test_amount_to_kopecks():
    record = parse_event({"type": "payment", "payment_id": "P1", "booking_id": "B1",
                          "amount": 7000.5, "paid_at": "2026-07-11T10:00:00"})
    assert record.values["amount_kopecks"] == 700050


def test_blank_lines_skipped():
    assert parse_line("   \n") is None


def test_bad_lines_are_reported_and_good_ones_imported(conn):
    result = load(conn, [
        ev(**GOOD_LEAD),
        "{not json",
        "",
        ev(**{**GOOD_LEAD, "lead_id": "43", "created_at": None}),
        ev(**{**GOOD_LEAD, "lead_id": "44"}),
    ], name="events.jsonl")
    assert [(e.line, e.file) for e in result.errors] == [(2, "events.jsonl"), (4, "events.jsonl")]
    assert "некорректный JSON" in result.errors[0].message
    assert numbers(conn) == (2, 0, 0)


# --- края и мусор: ошибка в одной строке, а не падение всего импорта -------------

BOOKING = {"type": "booking", "booking_id": "B1", "check_in": "2026-07-17",
           "check_out": "2026-07-19", "created_at": "2026-07-11T10:00:00"}
PAYMENT = {"type": "payment", "payment_id": "P1", "booking_id": "B1", "amount": "100",
           "paid_at": "2026-07-11T10:00:00"}


@pytest.mark.parametrize("event, message", [
    ({**BOOKING, "houses": 10 ** 19}, "houses"),
    ({**BOOKING, "houses": 1001}, "houses"),
    ({**BOOKING, "check_out": "2027-08-01"}, "ночей"),
    ({**BOOKING, "check_in": "2026-W28-6"}, "check_in"),
    ({**BOOKING, "check_in": "20260717"}, "check_in"),
    ({**PAYMENT, "amount": "1e30"}, "amount"),
    ({**PAYMENT, "amount": "1e999999999"}, "amount"),
    ({**PAYMENT, "amount": "Infinity"}, "amount"),
    ({**PAYMENT, "amount": "1,5"}, "amount"),
    ({**PAYMENT, "paid_at": "0001-01-01T00:00:00+03:00"}, "paid_at"),
    ({**PAYMENT, "paid_at": "9999-12-31T23:59:59-05:00"}, "paid_at"),
    ({**PAYMENT, "paid_at": "2026-07-11T10:00:00+25:00"}, "paid_at"),
    ({**PAYMENT, "paid_at": "2026-07-11T10:00:00.1234567"}, "paid_at"),
    ({**PAYMENT, "paid_at": "20260711T100000"}, "paid_at"),
    ({**PAYMENT, "paid_at": "2026-02-30T10:00:00"}, "paid_at"),
])
def test_out_of_range_values_are_line_errors(event, message):
    with pytest.raises(EventError, match=message):
        parse_event(event)


@pytest.mark.parametrize("value, expected", [
    ("2026-07-11T10:00", "2026-07-11T07:00:00.000000Z"),
    ("2026-07-11T10:00:00.1", "2026-07-11T07:00:00.100000Z"),
    ("2026-07-11T10:00:00,25+03:00", "2026-07-11T07:00:00.250000Z"),
    ("2026-07-11T02:00:00-05:00", "2026-07-11T07:00:00.000000Z"),
])
def test_more_timestamp_forms(value, expected):
    assert parse_timestamp(value) == expected


@pytest.mark.parametrize("line", [
    "[" * 100000 + "]" * 100000,                    # слишком глубокая вложенность
    '{"type": "lead", "lead_id": ' + "9" * 5000 + "}",  # в 3.11+ json не читает такое число
])
def test_pathological_json_is_line_error(line):
    with pytest.raises(EventError):
        parse_line(line)


def test_bad_line_does_not_roll_back_the_file(conn):
    result = load(conn, [
        ev(**GOOD_LEAD),
        ev(type="payment", payment_id="P1", booking_id="B1", amount="1e30",
           paid_at="2026-07-11T10:00:00"),
        ev(**{**GOOD_LEAD, "lead_id": "43"}),
    ])
    assert [e.line for e in result.errors] == [2]
    assert numbers(conn) == (2, 0, 0)


def test_file_with_bom_crlf_and_broken_encoding(conn, tmp_path):
    from funnel.importer import import_files

    path = tmp_path / "events.jsonl"
    good = ev(**GOOD_LEAD).encode()
    other = ev(**{**GOOD_LEAD, "lead_id": "43"}).encode()
    path.write_bytes(b"\xef\xbb\xbf" + good + b"\r\n" + "Заявка".encode("cp1251") + b"\r\n" + other + b"\r\n")
    result = import_files(conn, [path])
    assert [(e.line, e.message) for e in result.errors] == [(2, "строка не в кодировке UTF-8")]
    assert numbers(conn) == (2, 0, 0)
