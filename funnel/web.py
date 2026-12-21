"""Веб-страница сводки: `python -m funnel serve`.

Только стандартная библиотека. Сервер слушает 127.0.0.1, схему создаёт
один раз при старте, каждый запрос открывает своё подключение к SQLite.
API отвечает только на Host 127.0.0.1 и localhost, POST принимает только
JSON со своей страницы (проверка Origin и Content-Type), тело до 1 МБ.
"""

from __future__ import annotations

import json
import random
import traceback
import sqlite3
from contextlib import closing
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import db
from .importer import ImportResult, import_lines, table_counts
from .moscow import parse_day, storage_to_moscow
from .report import COLUMNS, daily_report, total

STATIC_DIR = Path(__file__).with_name("static")
SAMPLE_FILE = Path(__file__).with_name("data") / "events.jsonl"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
MAX_BODY = 1024 * 1024
LOCAL_HOSTS = ("127.0.0.1", "localhost")


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


# --- данные для страницы ----------------------------------------------------------

def msk(value: Optional[str]) -> Optional[str]:
    """Время UTC из базы в виде «ГГГГ-ММ-ДД ЧЧ:ММ:СС» по Москве."""
    if not value:
        return value
    return storage_to_moscow(value).strftime("%Y-%m-%d %H:%M:%S")


def known_days(conn: sqlite3.Connection) -> List[str]:
    """Московские даты, в которые были заявки или оплаты, по убыванию."""
    stamps = [r[0] for r in conn.execute(
        "SELECT created_at FROM leads UNION SELECT paid_at FROM payments")]
    return sorted({msk(s)[:10] for s in stamps}, reverse=True)


def report_payload(conn: sqlite3.Connection, day: date) -> Dict[str, Any]:
    rows = daily_report(conn, day)
    t = total(rows)
    return {
        "date": day.isoformat(),
        "total": {c: getattr(t, c) for c in COLUMNS[1:]},
        "rows": [{c: getattr(r, c) for c in COLUMNS} for r in rows if not r.is_total],
    }


def state_payload(conn: sqlite3.Connection) -> Dict[str, Any]:
    def rows(sql: str, times: Tuple[str, ...] = ()) -> List[Dict[str, Any]]:
        out = []
        for r in conn.execute(sql):
            item = dict(r)
            for col in times:
                item[col] = msk(item[col])
            out.append(item)
        return out

    payments = rows(
        """
        SELECT payment_id, booking_id, amount_kopecks, paid_at, is_first
        FROM payment_states
        ORDER BY paid_at, payment_id
        """,
        ("paid_at",),
    )
    for p in payments:
        p["is_first"] = bool(p["is_first"])

    bookings = rows("SELECT * FROM booking_states ORDER BY created_at, booking_id",
                    ("created_at", "cancelled_at", "first_paid_at"))
    for b in bookings:
        if b["cancelled_at"]:
            b["status"] = "отменена"
        elif b["first_paid_at"]:
            b["status"] = "продана"
        else:
            b["status"] = "ждёт оплату"

    return {
        "counts": dict(table_counts(conn)),
        "leads": rows("SELECT source, cabinet_id, lead_id, visit_id, created_at, channel "
                      "FROM lead_channels ORDER BY created_at, source, cabinet_id, lead_id",
                      ("created_at",)),
        "visits": rows("SELECT * FROM visits ORDER BY started_at, visit_id", ("started_at",)),
        "bookings": bookings,
        "payments": payments,
        "conflicts": rows("SELECT entity, entity_key, stored, incoming "
                          "FROM import_conflicts ORDER BY id"),
    }


def import_payload(result: ImportResult) -> Dict[str, Any]:
    return {
        "inserted": result.inserted,
        "duplicates": result.duplicates,
        "conflicts": result.conflicts,
        "errors": [{"line": e.line, "message": e.message} for e in result.errors[:50]],
        "errors_total": len(result.errors),
    }


def run_import(conn: sqlite3.Connection, lines: List[str], name: str) -> Dict[str, Any]:
    result = ImportResult()
    import_lines(conn, lines, name, result)
    return import_payload(result)


def reset(conn: sqlite3.Connection) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        for t in db.DATA_TABLES:
            conn.execute(f"DELETE FROM {t}")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


# --- HTTP ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "funnel"

    def log_message(self, fmt: str, *args: Any) -> None:  # тише стандартного
        if self.server.verbose:  # type: ignore[attr-defined]
            super().log_message(fmt, *args)

    # ответы
    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self'; script-src 'self'; "
                         "frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: HTTPStatus, message: str) -> None:
        self._json({"error": message}, status)

    def _conn(self) -> "closing[sqlite3.Connection]":
        # Схему создал сервер при старте: здесь только подключение.
        return closing(db.connect(self.server.db_path, init=False))  # type: ignore[attr-defined]

    def _handle(self, route) -> None:
        """Ответ на ошибку любого вида, а не оборванное соединение."""
        try:
            route()
        except ApiError as exc:
            self._error(exc.status, str(exc))
        except Exception:
            self.log_error("ошибка при обработке %s %s", self.command, self.path)
            traceback.print_exc()
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "внутренняя ошибка сервера, подробности в консоли")

    # GET
    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path in STATIC_FILES:
            name, ctype = STATIC_FILES[url.path]
            self._send(HTTPStatus.OK, (STATIC_DIR / name).read_bytes(), ctype)
            return
        self._handle(lambda: self._get_api(url.path, parse_qs(url.query)))

    do_HEAD = do_GET

    def _get_api(self, path: str, query: Dict[str, List[str]]) -> None:
        self._check_host()
        if path == "/api/report":
            try:
                day = parse_day(query.get("date", [""])[0])
            except ValueError as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"date: {exc}") from None
            with self._conn() as conn:
                self._json(report_payload(conn, day))
        elif path == "/api/state":
            with self._conn() as conn:
                self._json({**state_payload(conn), "days": known_days(conn)})
        else:
            raise ApiError(HTTPStatus.NOT_FOUND, "нет такой страницы")

    # POST
    def do_POST(self) -> None:
        self._handle(self._post_api)

    def _post_api(self) -> None:
        body = self._read_json()
        path = urlsplit(self.path).path
        if path == "/api/import":
            text = body.get("text")
            if not isinstance(text, str):
                raise ApiError(HTTPStatus.BAD_REQUEST, "text: ожидается строка JSON Lines")
            # Делим только по переводу строки, как при чтении файла
            # (str.splitlines режет ещё и по U+2028 и другим символам).
            with self._conn() as conn:
                self._json(run_import(conn, text.split("\n"), "загрузка"))
        elif path == "/api/sample":
            lines = SAMPLE_FILE.read_text(encoding="utf-8").split("\n")
            shuffled = bool(body.get("shuffle"))
            if shuffled:
                random.shuffle(lines)
            with self._conn() as conn:
                self._json({**run_import(conn, lines, SAMPLE_FILE.name), "shuffled": shuffled})
        elif path == "/api/reset":
            with self._conn() as conn:
                reset(conn)
            self._json({"ok": True})
        else:
            raise ApiError(HTTPStatus.NOT_FOUND, "нет такого метода")

    def _check_host(self) -> str:
        """Защита от DNS rebinding: API отвечает только на свои имена."""
        host = self.headers.get("Host", "")
        try:
            hostname = urlsplit("//" + host).hostname
        except ValueError:
            hostname = None
        if hostname not in LOCAL_HOSTS:
            raise ApiError(HTTPStatus.FORBIDDEN, "неизвестный Host")
        return host

    def _read_json(self) -> Dict[str, Any]:
        host = self._check_host()
        origin = self.headers.get("Origin")
        if origin is None or urlsplit(origin).netloc != host:
            raise ApiError(HTTPStatus.FORBIDDEN, "запрос не со своей страницы")
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "ожидается application/json")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ApiError(HTTPStatus.LENGTH_REQUIRED, "нет Content-Length") from None
        if length < 0 or length > MAX_BODY:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "тело больше 1 МБ")
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, RecursionError):  # битый UTF-8 или JSON, слишком глубокая вложенность
            raise ApiError(HTTPStatus.BAD_REQUEST, "некорректный JSON") from None
        if not isinstance(data, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "ожидается JSON-объект")
        return data



class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Очередь входящих соединений. По умолчанию 5: при всплеске запросов
    # Linux сбрасывает лишние соединения (Connection reset by peer).
    request_queue_size = 128

    def __init__(self, address: Tuple[str, int], db_path: str, verbose: bool = False):
        super().__init__(address, Handler)
        self.db_path = db_path
        db.connect(db_path).close()  # схема и представления: один раз до первого запроса
        self.verbose = verbose


def make_server(db_path: str, host: str = "127.0.0.1", port: int = 8000,
                verbose: bool = False) -> Server:
    """Порт занят: берёт следующий (до 20 попыток). port=0: любой свободный."""
    last_error: Optional[OSError] = None
    for candidate in ([0] if port == 0 else range(port, port + 20)):
        try:
            return Server((host, candidate), db_path, verbose)
        except OSError as exc:
            last_error = exc
    raise last_error  # type: ignore[misc]
