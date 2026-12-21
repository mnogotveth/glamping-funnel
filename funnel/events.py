"""Разбор и проверка входных событий.

Каждое событие превращается в запись (`Record`) для одной таблицы:
имя таблицы, ключевые колонки и значения. Остальные модули о формате
входа ничего не знают.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from .moscow import MOSCOW, check_year, parse_day, to_storage

ID_RE = re.compile(r"^[A-Za-z0-9_.:\-]{1,64}$")
LEAD_SOURCES = ("vk", "site")
TIMESTAMP_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})"
    r"(?::(\d{2})(?:[.,](\d{1,6}))?)?"
    r"(Z|z|[+-]\d{2}:\d{2})?$"
)

# Границы правдоподобных значений: дальше скорее ошибка в данных,
# и такие числа не должны переполнять INTEGER в SQLite.
MAX_HOUSES = 1000
MAX_NIGHTS = 366
MAX_AMOUNT_RUB = Decimal(10) ** 9


class EventError(ValueError):
    """Событие не прошло проверку. Текст ошибки показывается пользователю."""


@dataclass(frozen=True)
class Record:
    table: str
    key: Tuple[str, ...]          # имена ключевых колонок
    values: Dict[str, Any]        # все колонки, включая ключевые

    @property
    def key_values(self) -> Tuple[Any, ...]:
        return tuple(self.values[k] for k in self.key)


# --- примитивы ---------------------------------------------------------------

def _require(event: Mapping[str, Any], field: str) -> Any:
    if field not in event or event[field] is None:
        raise EventError(f"нет поля {field!r}")
    return event[field]


def _id(event: Mapping[str, Any], field: str, *, required: bool = True) -> Optional[str]:
    if not required and event.get(field) in (None, ""):
        return None
    value = _require(event, field)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise EventError(f"{field}: ожидается строка или число, получено {type(value).__name__}")
    value = str(value).strip()
    if not ID_RE.match(value):
        raise EventError(f"{field}: недопустимый идентификатор {value!r}")
    return value


def _text(event: Mapping[str, Any], field: str) -> Optional[str]:
    value = event.get(field)
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise EventError(f"{field}: ожидается строка")
    value = value.strip()
    if len(value) > 255:
        raise EventError(f"{field}: длиннее 255 символов")
    return value or None


def parse_timestamp(value: Any, field: str = "время") -> str:
    """ISO 8601 в UTC-строку формата хранения.

    Формат разбирается своим регулярным выражением, а не `fromisoformat`:
    так Python 3.9 и 3.11+ принимают одно и то же. Время без часового пояса
    считается московским, так сказано в задании.
    """
    if not isinstance(value, str):
        raise EventError(f"{field}: ожидается строка ISO 8601")
    m = TIMESTAMP_RE.match(value.strip())
    if not m:
        raise EventError(f"{field}: не разобрать время {value!r}, ожидается ГГГГ-ММ-ДДTЧЧ:ММ[:СС[.доли]][±ЧЧ:ММ|Z]")
    year, month, day, hour, minute = (int(m.group(i)) for i in range(1, 6))
    second = int(m.group(6) or 0)
    micro = int((m.group(7) or "0").ljust(6, "0"))
    tz = m.group(8)
    try:
        if tz is None:
            tzinfo = MOSCOW
        elif tz.upper() == "Z":
            tzinfo = timezone.utc
        else:
            sign = -1 if tz[0] == "-" else 1
            tzinfo = timezone(sign * timedelta(hours=int(tz[1:3]), minutes=int(tz[4:6])))
        check_year(year)
        dt = datetime(year, month, day, hour, minute, second, micro, tzinfo=tzinfo)
    except ValueError as exc:
        raise EventError(f"{field}: {exc}") from None
    return to_storage(dt)


def _timestamp(event: Mapping[str, Any], field: str) -> str:
    return parse_timestamp(_require(event, field), field)


def _date(event: Mapping[str, Any], field: str) -> date:
    value = _require(event, field)
    if not isinstance(value, str):
        raise EventError(f"{field}: ожидается дата ГГГГ-ММ-ДД")
    try:
        return parse_day(value.strip())
    except ValueError as exc:
        raise EventError(f"{field}: {exc}") from None


def _positive_int(event: Mapping[str, Any], field: str, maximum: int,
                  default: Optional[int] = None) -> int:
    value = event.get(field, default)
    if value is None:
        raise EventError(f"нет поля {field!r}")
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= maximum:
        raise EventError(f"{field}: ожидается целое число от 1 до {maximum}")
    return value


def _kopecks(event: Mapping[str, Any], field: str) -> int:
    value = _require(event, field)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise EventError(f"{field}: ожидается сумма")
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise EventError(f"{field}: не разобрать сумму {value!r}") from None
    if not amount.is_finite() or amount <= 0:
        raise EventError(f"{field}: сумма должна быть больше нуля")
    if amount >= MAX_AMOUNT_RUB:
        raise EventError(f"{field}: сумма не меньше {MAX_AMOUNT_RUB} руб., похоже на ошибку")
    kopecks = amount * 100
    if kopecks != kopecks.to_integral_value():
        raise EventError(f"{field}: больше двух знаков после запятой")
    return int(kopecks)


def _lead_key(data: Mapping[str, Any], where: str = "") -> Tuple[str, str, str]:
    source = _require(data, "source")
    if source not in LEAD_SOURCES:
        raise EventError(f"{where}source: ожидается одно из {', '.join(LEAD_SOURCES)}")
    if source == "vk":
        cabinet = _id(data, "cabinet_id")
    else:
        if data.get("cabinet_id") not in (None, ""):
            raise EventError(f"{where}cabinet_id: бывает только у заявок из ВК")
        cabinet = ""
    return source, cabinet, _id(data, "lead_id")


# --- типы событий --------------------------------------------------------------

def _lead(event: Mapping[str, Any]) -> Record:
    source, cabinet, lead_id = _lead_key(event)
    visit_id = _id(event, "visit_id", required=False)
    if visit_id and source != "site":
        raise EventError("visit_id: бывает только у заявок с сайта")
    return Record("leads", ("source", "cabinet_id", "lead_id"), {
        "source": source,
        "cabinet_id": cabinet,
        "lead_id": lead_id,
        "visit_id": visit_id,
        "created_at": _timestamp(event, "created_at"),
    })


def _visit(event: Mapping[str, Any]) -> Record:
    return Record("visits", ("visit_id",), {
        "visit_id": _id(event, "visit_id"),
        "started_at": _timestamp(event, "started_at"),
        "utm_source": _text(event, "utm_source"),
        "utm_medium": _text(event, "utm_medium"),
        "utm_campaign": _text(event, "utm_campaign"),
    })


def _booking(event: Mapping[str, Any]) -> Record:
    lead = event.get("lead")
    if lead is None:
        lead_source = lead_cabinet = lead_id = None
    elif isinstance(lead, Mapping):
        lead_source, lead_cabinet, lead_id = _lead_key(lead, "lead.")
    else:
        raise EventError("lead: ожидается объект {source, cabinet_id, lead_id}")
    check_in, check_out = _date(event, "check_in"), _date(event, "check_out")
    nights = (check_out - check_in).days
    if nights <= 0:
        raise EventError("check_out должен быть позже check_in")
    if nights > MAX_NIGHTS:
        raise EventError(f"бронь длиннее {MAX_NIGHTS} ночей")
    houses = _positive_int(event, "houses", MAX_HOUSES, default=1)
    return Record("bookings", ("booking_id",), {
        "booking_id": _id(event, "booking_id"),
        "lead_source": lead_source,
        "lead_cabinet_id": lead_cabinet,
        "lead_id": lead_id,
        "houses": houses,
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
        "house_nights": houses * nights,
        "created_at": _timestamp(event, "created_at"),
    })


def _cancellation(event: Mapping[str, Any]) -> Record:
    return Record("booking_cancellations", ("booking_id",), {
        "booking_id": _id(event, "booking_id"),
        "cancelled_at": _timestamp(event, "cancelled_at"),
    })


def _payment(event: Mapping[str, Any]) -> Record:
    return Record("payments", ("payment_id",), {
        "payment_id": _id(event, "payment_id"),
        "booking_id": _id(event, "booking_id"),
        "amount_kopecks": _kopecks(event, "amount"),
        "paid_at": _timestamp(event, "paid_at"),
    })


PARSERS: Dict[str, Callable[[Mapping[str, Any]], Record]] = {
    "lead": _lead,
    "visit": _visit,
    "booking": _booking,
    "booking_cancelled": _cancellation,
    "payment": _payment,
}


def parse_event(event: Any) -> Record:
    if not isinstance(event, Mapping):
        raise EventError("событие должно быть JSON-объектом")
    kind = event.get("type")
    parser = PARSERS.get(kind) if isinstance(kind, str) else None
    if parser is None:
        raise EventError(f"неизвестный type {kind!r}, ожидается одно из: {', '.join(PARSERS)}")
    return parser(event)


def parse_line(line: str) -> Optional[Record]:
    """Строка JSON Lines в запись. Пустые строки и BOM в начале файла пропускаются."""
    stripped = line.strip().lstrip("\ufeff")
    if not stripped:
        return None
    try:
        event = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise EventError(f"некорректный JSON: {exc.msg}") from None
    except (ValueError, RecursionError):  # слишком длинное число, слишком глубокая вложенность
        raise EventError("некорректный JSON: слишком большое число или вложенность") from None
    return parse_event(event)
