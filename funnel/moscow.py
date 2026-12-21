"""Московское время, формат хранения времени и границы суток в UTC."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Tuple

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    MOSCOW: tzinfo = ZoneInfo("Europe/Moscow")
except (ImportError, ZoneInfoNotFoundError):  # pragma: no cover - нет базы tzdata (Windows без пакета tzdata)
    # С 2014 года в Москве UTC+3 без перехода на летнее время.
    MOSCOW = timezone(timedelta(hours=3), "MSK")

# Время в базе: UTC фиксированной ширины, поэтому строки сравниваются как время.
STORAGE_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"

# Допустимые годы событий и отчёта. Защищает от опечаток и от переполнения
# при переводе поясов у краёв диапазона datetime.
MIN_YEAR, MAX_YEAR = 2000, 2100

# Строго ГГГГ-ММ-ДД: Python 3.11+ в date.fromisoformat принимает и 20260711, и 2026-W28-6.
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def to_storage(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(STORAGE_FMT)


def storage_to_moscow(value: str) -> datetime:
    return datetime.strptime(value, STORAGE_FMT).replace(tzinfo=timezone.utc).astimezone(MOSCOW)


def check_year(year: int) -> None:
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ValueError(f"год {year} вне диапазона {MIN_YEAR}..{MAX_YEAR}")


def parse_day(value: str) -> date:
    """«ГГГГ-ММ-ДД» в дату с проверкой диапазона лет."""
    try:
        if not isinstance(value, str) or not DATE_RE.match(value):
            raise ValueError
        day = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"ожидается дата ГГГГ-ММ-ДД, получено {value!r}") from None
    check_year(day.year)
    return day


def day_bounds_utc(day: date) -> Tuple[str, str]:
    """Полуинтервал [начало, конец) московских суток в формате хранения (UTC)."""
    check_year(day.year)
    start = datetime.combine(day, time.min, tzinfo=MOSCOW)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=MOSCOW)
    return to_storage(start), to_storage(end)
