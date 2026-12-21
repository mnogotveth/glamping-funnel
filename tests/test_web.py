"""Веб-страница: API на настоящем сервере на случайном свободном порту."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from funnel.web import make_server
from tests.helpers import SAMPLE


@pytest.fixture
def server(tmp_path):
    srv = make_server(str(tmp_path / "web.sqlite3"), port=0)
    thread = threading.Thread(target=lambda: srv.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def call(url, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def post(base, path, body):
    return call(base + path, body, {"Content-Type": "application/json", "Origin": base})


def test_page_is_served(server):
    with urllib.request.urlopen(server + "/", timeout=5) as resp:
        assert resp.status == 200
        assert "Воронка глэмпинга" in resp.read().decode()


def test_sample_twice_and_shuffled_gives_same_report(server):
    status, first = post(server, "/api/sample", {"shuffle": True})
    assert status == 200 and first["inserted"] == 9 and first["duplicates"] == 2
    status, second = post(server, "/api/sample", {})
    assert second["inserted"] == 0 and second["duplicates"] == 11

    status, report = call(server + "/api/report?date=2026-07-11")
    assert status == 200
    assert report["total"] == {"leads": 3, "first_prepayments": 1, "house_nights": 2}


def test_state_marks_first_payment_and_booking_status(server):
    post(server, "/api/sample", {})
    _, state = call(server + "/api/state")
    assert state["days"] == ["2026-07-11"]
    assert {p["payment_id"]: p["is_first"] for p in state["payments"]} == {"P1": True, "P2": False}
    assert {b["booking_id"]: b["status"] for b in state["bookings"]} == {
        "B1": "продана", "B2": "отменена"}
    assert state["leads"][0]["created_at"] == "2026-07-11 10:00:00"  # по Москве


def test_import_text_reports_bad_lines(server):
    text = SAMPLE.read_text(encoding="utf-8") + "{oops\n"
    status, result = post(server, "/api/import", {"text": text})
    assert status == 200
    assert result["inserted"] == 9 and result["errors_total"] == 1
    assert result["errors"][0]["line"] == 12


def test_reset(server):
    post(server, "/api/sample", {})
    assert post(server, "/api/reset", {})[0] == 200
    _, report = call(server + "/api/report?date=2026-07-11")
    assert report["total"] == {"leads": 0, "first_prepayments": 0, "house_nights": 0}


@pytest.mark.parametrize("headers, code", [
    ({"Content-Type": "application/json"}, 403),                                # нет Origin
    ({"Content-Type": "application/json", "Origin": "http://evil.example"}, 403),
    ({"Content-Type": "text/plain", "Origin": None}, 415),
])
def test_post_guards(server, headers, code):
    headers = {k: (server if v is None else v) for k, v in headers.items()}
    status, body = call(server + "/api/reset", {}, headers)
    assert status == code and "error" in body


def test_foreign_host_is_rejected(server):
    status, _ = call(server + "/api/state", headers={"Host": "evil.example"})
    assert status == 403


def test_bad_date(server):
    status, body = call(server + "/api/report?date=11.07.2026")
    assert status == 400 and "date" in body["error"]


def test_concurrent_requests(server):
    """Параллельные чтения и импорт не роняют сервер (схема не меняется под запросами)."""
    post(server, "/api/sample", {})
    errors = []

    def worker(i):
        try:
            if i % 5 == 0:
                status, _ = post(server, "/api/sample", {"shuffle": True})
            else:
                status, _ = call(server + ("/api/state" if i % 2 else "/api/report?date=2026-07-11"))
            if status != 200:
                errors.append(status)
        except Exception as exc:  # оборванное соединение и т.п.
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    _, report = call(server + "/api/report?date=2026-07-11")
    assert report["total"] == {"leads": 3, "first_prepayments": 1, "house_nights": 2}


def test_date_out_of_range_is_400(server):
    status, body = call(server + "/api/report?date=0001-01-01")
    assert status == 400 and "диапазона" in body["error"]


def test_import_keeps_line_numbers_with_unicode_separators(server):
    text = '{"type": "visit", "visit_id": "V1", "started_at": "2026-07-11T10:00:00", "utm_campaign": "a b"}\n{oops'
    _, result = post(server, "/api/import", {"text": text})
    assert result["inserted"] == 1
    assert [e["line"] for e in result["errors"]] == [2]
