"""Командная строка: `python -m funnel import ...` и `python -m funnel report ...`."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import date
from typing import List, Optional

from . import db
from .importer import import_files, table_counts
from .moscow import parse_day
from .report import FORMATS, daily_report

DEFAULT_DB = "funnel.sqlite3"
MAX_ERRORS_SHOWN = 20

EXIT_OK, EXIT_BAD_LINES, EXIT_USAGE = 0, 1, 2


def _day(value: str) -> date:
    try:
        return parse_day(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="funnel",
        description="Импорт событий заявок, броней и оплат и дневная сводка.",
    )
    parser.add_argument("--db", default=DEFAULT_DB,
                        help=f"файл SQLite (по умолчанию {DEFAULT_DB})")
    sub = parser.add_subparsers(dest="command", required=True)

    p_import = sub.add_parser("import", help="загрузить события из файлов JSON Lines")
    p_import.add_argument("files", nargs="+", help="файлы .jsonl, '-' для stdin")

    p_report = sub.add_parser("report", help="дневная сводка")
    p_report.add_argument("--date", required=True, type=_day, help="день по Москве, ГГГГ-ММ-ДД")
    p_report.add_argument("--format", choices=sorted(FORMATS), default="table")

    p_serve = sub.add_parser("serve", help="веб-страница сводки на 127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000,
                         help="порт (по умолчанию 8000; занят: следующий свободный)")
    p_serve.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    p_serve.add_argument("--verbose", action="store_true", help="писать запросы в консоль")
    return parser


def _cmd_import(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    try:
        result = import_files(conn, args.files)
        counts = table_counts(conn)
    finally:
        conn.close()

    print(f"Новых записей: {result.inserted}, повторов: {result.duplicates}, "
          f"расхождений: {result.conflicts}, ошибок: {len(result.errors)}")
    print("В базе: " + ", ".join(f"{t} {n}" for t, n in counts))
    if result.conflicts:
        print("Есть события с известным ключом и другим содержимым, "
              "сохранена первая версия, см. таблицу import_conflicts.", file=sys.stderr)
    for err in result.errors[:MAX_ERRORS_SHOWN]:
        print(f"ошибка: {err}", file=sys.stderr)
    if len(result.errors) > MAX_ERRORS_SHOWN:
        print(f"... и ещё {len(result.errors) - MAX_ERRORS_SHOWN}", file=sys.stderr)
    return EXIT_BAD_LINES if result.errors else EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    try:
        rows = daily_report(conn, args.date)
    finally:
        conn.close()
    print(FORMATS[args.format](rows, args.date))
    return EXIT_OK


def _cmd_serve(args: argparse.Namespace) -> int:
    from .web import make_server

    server = make_server(args.db, port=args.port, verbose=args.verbose)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Страница: {url} (база {args.db}). Остановить: Ctrl+C", flush=True)
    if not args.no_browser:
        import webbrowser

        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


COMMANDS = {"import": _cmd_import, "report": _cmd_report, "serve": _cmd_serve}


def _utf8_output() -> None:
    """Вывод в UTF-8 и при перенаправлении в файл или трубу (на Windows там cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if encoding != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except (OSError, sqlite3.Error) as exc:
        print(f"ошибка: {exc}", file=sys.stderr)
        return EXIT_USAGE
