-- Нормализованные факты. Ключи естественные (из систем-источников), поэтому
-- повтор события ничего не добавляет. Внешних ключей нет намеренно: события
-- приходят в любом порядке (оплата раньше брони, визит позже формы), связи
-- собираются в момент построения сводки.

CREATE TABLE IF NOT EXISTS leads (
    source      TEXT NOT NULL CHECK (source IN ('vk', 'site')),
    cabinet_id  TEXT NOT NULL DEFAULT '',   -- кабинет ВК; у заявок с сайта пусто
    lead_id     TEXT NOT NULL,              -- ID в системе-источнике
    visit_id    TEXT,                       -- визит сайта, если есть
    created_at  TEXT NOT NULL,              -- UTC, ISO 8601 с микросекундами
    PRIMARY KEY (source, cabinet_id, lead_id)
);
CREATE INDEX IF NOT EXISTS leads_created_at ON leads (created_at);
CREATE INDEX IF NOT EXISTS leads_visit_id ON leads (visit_id);

CREATE TABLE IF NOT EXISTS visits (
    visit_id      TEXT PRIMARY KEY,
    started_at    TEXT NOT NULL,
    utm_source    TEXT,
    utm_medium    TEXT,
    utm_campaign  TEXT
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id       TEXT PRIMARY KEY,
    lead_source      TEXT,
    lead_cabinet_id  TEXT,
    lead_id          TEXT,
    houses           INTEGER NOT NULL CHECK (houses > 0),
    check_in         TEXT NOT NULL,
    check_out        TEXT NOT NULL,
    house_nights     INTEGER NOT NULL CHECK (house_nights > 0),
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bookings_lead
    ON bookings (lead_source, lead_cabinet_id, lead_id);

CREATE TABLE IF NOT EXISTS booking_cancellations (
    booking_id    TEXT PRIMARY KEY,
    cancelled_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id      TEXT PRIMARY KEY,
    booking_id      TEXT NOT NULL,
    amount_kopecks  INTEGER NOT NULL CHECK (amount_kopecks > 0),
    paid_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS payments_booking ON payments (booking_id, paid_at, payment_id);

-- Событие с уже известным ключом, но другим содержимым. Сохранённая версия
-- не меняется, расхождение записывается сюда для ручного разбора.
CREATE TABLE IF NOT EXISTS import_conflicts (
    id          INTEGER PRIMARY KEY,
    entity      TEXT NOT NULL,
    entity_key  TEXT NOT NULL,
    stored      TEXT NOT NULL,
    incoming    TEXT NOT NULL,
    UNIQUE (entity, entity_key, incoming)
);
