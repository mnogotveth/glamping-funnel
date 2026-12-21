"""Правила подсчёта на отдельных случаях."""

from datetime import date

from tests.helpers import DAY, by_channel, ev, load, numbers

LEAD_A = dict(type="lead", source="vk", cabinet_id="vk-1", lead_id="42",
              created_at="2026-07-11T10:00:00+03:00")
LEAD_A_REF = dict(source="vk", cabinet_id="vk-1", lead_id="42")


def booking(booking_id="B1", nights=2, houses=1, lead=None, **extra):
    check_out = date(2026, 7, 17 + nights).isoformat()
    return ev(type="booking", booking_id=booking_id, lead=lead or LEAD_A_REF,
              houses=houses, check_in="2026-07-17", check_out=check_out,
              created_at="2026-07-11T11:00:00+03:00", **extra)


def payment(payment_id, paid_at, booking_id="B1", amount="1000"):
    return ev(type="payment", payment_id=payment_id, booking_id=booking_id,
              amount=amount, paid_at=paid_at)


# --- заявки ---------------------------------------------------------------------

def test_same_lead_id_in_different_cabinets_are_different_leads(conn):
    load(conn, [ev(**LEAD_A), ev(**{**LEAD_A, "cabinet_id": "vk-2"})])
    assert numbers(conn) == (2, 0, 0)


def test_same_lead_id_from_vk_and_site_are_different_leads(conn):
    load(conn, [ev(**LEAD_A), ev(type="lead", source="site", lead_id="42",
                                created_at="2026-07-11T10:00:00+03:00")])
    assert numbers(conn) == (2, 0, 0)


def test_lead_duplicate_with_whitespace_and_int_id(conn):
    """ID числом и строкой с пробелами считаются одним и тем же."""
    result = load(conn, [ev(**LEAD_A), ev(**{**LEAD_A, "lead_id": 42}),
                         ev(**{**LEAD_A, "lead_id": " 42 "})])
    assert result.duplicates == 2
    assert numbers(conn) == (1, 0, 0)


def test_same_moment_in_other_timezone_is_duplicate(conn):
    result = load(conn, [ev(**LEAD_A), ev(**{**LEAD_A, "created_at": "2026-07-11T07:00:00Z"}),
                         ev(**{**LEAD_A, "created_at": "2026-07-11T10:00:00"})])
    assert result.duplicates == 2 and result.conflicts == 0


def test_conflicting_duplicate_keeps_first_and_is_logged(conn):
    changed = {**LEAD_A, "created_at": "2026-07-11T10:30:00+03:00"}
    load(conn, [ev(**LEAD_A)])
    for _ in range(2):  # повтор конфликта не плодит записей
        result = load(conn, [ev(**changed)])
        assert result.conflicts == 1
    assert conn.execute("SELECT COUNT(*) FROM import_conflicts").fetchone()[0] == 1
    stored = conn.execute("SELECT created_at FROM leads").fetchone()[0]
    assert stored == "2026-07-11T07:00:00.000000Z"


def test_unknown_fields_are_ignored(conn):
    """Лишние поля (например, время доставки вебхука) не мешают узнать повтор."""
    result = load(conn, [ev(**LEAD_A, delivered_at="1"), ev(**LEAD_A, delivered_at="2")])
    assert result.duplicates == 1 and result.conflicts == 0


# --- визиты -----------------------------------------------------------------------

def test_site_lead_channel_before_and_after_visit(conn):
    form = ev(type="lead", source="site", lead_id="F1", visit_id="V1",
              created_at="2026-07-11T10:10:00+03:00")
    visit = ev(type="visit", visit_id="V1", started_at="2026-07-11T10:02:00+03:00",
               utm_source="yandex")
    load(conn, [form])
    assert by_channel(conn) == {"site:(визит не получен)": (1, 0, 0)}
    load(conn, [visit])
    assert by_channel(conn) == {"site:yandex": (1, 0, 0)}


def test_site_lead_without_visit_and_visit_without_utm(conn):
    load(conn, [
        ev(type="lead", source="site", lead_id="F2", created_at="2026-07-11T12:00:00+03:00"),
        ev(type="lead", source="site", lead_id="F3", visit_id="V3",
           created_at="2026-07-11T12:00:00+03:00"),
        ev(type="visit", visit_id="V3", started_at="2026-07-11T11:59:00+03:00"),
    ])
    assert by_channel(conn) == {"site:(без визита)": (1, 0, 0), "site:(без utm)": (1, 0, 0)}


def test_visit_alone_is_not_a_lead(conn):
    load(conn, [ev(type="visit", visit_id="V9", started_at="2026-07-11T11:00:00+03:00")])
    assert numbers(conn) == (0, 0, 0)


# --- оплаты -------------------------------------------------------------------------

def test_first_prepayment_is_earliest_by_time_not_by_arrival(conn):
    load(conn, [ev(**LEAD_A), booking(),
                payment("P2", "2026-07-11T18:40:00+03:00"),
                payment("P1", "2026-07-11T11:20:00+03:00")])
    assert numbers(conn) == (1, 1, 2)
    first = [r["payment_id"] for r in conn.execute("SELECT * FROM payment_states WHERE is_first")]
    assert first == ["P1"]


def test_surcharge_on_next_day_is_not_a_first_prepayment(conn):
    load(conn, [ev(**LEAD_A), booking(),
                payment("P1", "2026-07-11T11:20:00+03:00"),
                payment("P2", "2026-07-12T09:00:00+03:00")])
    assert numbers(conn, DAY) == (1, 1, 2)
    assert numbers(conn, date(2026, 7, 12)) == (0, 0, 0)


def test_prepayment_belongs_to_payment_day_not_lead_day(conn):
    load(conn, [ev(**LEAD_A), booking(), payment("P1", "2026-07-12T09:00:00+03:00")])
    assert numbers(conn, DAY) == (1, 0, 0)
    assert numbers(conn, date(2026, 7, 12)) == (0, 1, 2)


def test_payment_before_booking_arrives(conn):
    load(conn, [ev(**LEAD_A), payment("P1", "2026-07-11T11:20:00+03:00")])
    assert by_channel(conn)["(бронь не получена)"] == (0, 1, 0)
    load(conn, [booking()])
    assert by_channel(conn) == {"vk:vk-1": (1, 1, 2)}


def test_booking_before_lead_arrives(conn):
    load(conn, [booking(), payment("P1", "2026-07-11T11:20:00+03:00")])
    assert by_channel(conn) == {"(заявка не получена)": (0, 1, 2)}
    load(conn, [ev(**LEAD_A)])
    assert by_channel(conn) == {"vk:vk-1": (1, 1, 2)}


def test_booking_without_lead(conn):
    load(conn, [ev(type="booking", booking_id="B7", houses=1, check_in="2026-07-17",
                   check_out="2026-07-18", created_at="2026-07-11T11:00:00+03:00"),
                payment("P7", "2026-07-11T11:20:00+03:00", booking_id="B7")])
    assert by_channel(conn) == {"(бронь без заявки)": (0, 1, 1)}


# --- брони и домо-ночи ---------------------------------------------------------------

def test_house_nights_is_houses_times_nights(conn):
    load(conn, [ev(**LEAD_A), booking(nights=3, houses=2),
                payment("P1", "2026-07-11T11:20:00+03:00")])
    assert numbers(conn) == (1, 1, 6)


def test_booking_without_payment_is_not_sold(conn):
    load(conn, [ev(**LEAD_A), booking()])
    assert numbers(conn) == (1, 0, 0)


def test_cancelled_before_payment(conn):
    load(conn, [ev(**LEAD_A), booking(),
                ev(type="booking_cancelled", booking_id="B1",
                   cancelled_at="2026-07-11T12:00:00+03:00")])
    assert numbers(conn) == (1, 0, 0)


def test_cancellation_arriving_before_booking(conn):
    load(conn, [ev(type="booking_cancelled", booking_id="B1",
                   cancelled_at="2026-07-11T12:00:00+03:00"), ev(**LEAD_A), booking()])
    assert numbers(conn) == (1, 0, 0)


def test_cancelled_after_prepayment(conn):
    """Предоплата была (деньги пришли), но домо-ночи отменённой брони не продажа."""
    load(conn, [ev(**LEAD_A), booking(), payment("P1", "2026-07-11T11:20:00+03:00"),
                ev(type="booking_cancelled", booking_id="B1",
                   cancelled_at="2026-07-11T15:00:00+03:00")])
    assert numbers(conn) == (1, 1, 0)


# --- границы московских суток ----------------------------------------------------------

def test_moscow_day_boundaries(conn):
    load(conn, [
        ev(**{**LEAD_A, "lead_id": "1", "created_at": "2026-07-10T23:59:59+03:00"}),
        ev(**{**LEAD_A, "lead_id": "2", "created_at": "2026-07-11T00:00:00+03:00"}),
        ev(**{**LEAD_A, "lead_id": "3", "created_at": "2026-07-11T20:59:59Z"}),   # 23:59:59 МСК
        ev(**{**LEAD_A, "lead_id": "4", "created_at": "2026-07-11T21:00:00Z"}),   # 00:00 МСК 12-го
        ev(**{**LEAD_A, "lead_id": "5", "created_at": "2026-07-11T23:30:00"}),    # без пояса = МСК
    ])
    assert numbers(conn, date(2026, 7, 10))[0] == 1
    assert numbers(conn, DAY)[0] == 3
    assert numbers(conn, date(2026, 7, 12))[0] == 1


def test_empty_day(conn):
    assert numbers(conn) == (0, 0, 0)
