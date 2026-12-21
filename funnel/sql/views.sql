-- Представления пересоздаются при каждом подключении: их текст живёт в коде,
-- а не в данных, поэтому изменение здесь сразу действует на старые базы.

DROP VIEW IF EXISTS booking_states;
DROP VIEW IF EXISTS payment_states;
DROP VIEW IF EXISTS lead_channels;

-- Канал заявки: кабинет ВК или utm_source визита для формы сайта.
-- Визит может прийти позже формы: до этого канал «(визит не получен)».
CREATE VIEW lead_channels AS
SELECT
    l.source,
    l.cabinet_id,
    l.lead_id,
    l.visit_id,
    l.created_at,
    CASE l.source
        WHEN 'vk' THEN 'vk:' || l.cabinet_id
        ELSE 'site:' || CASE
            WHEN l.visit_id IS NULL THEN '(без визита)'
            WHEN v.visit_id IS NULL THEN '(визит не получен)'
            ELSE COALESCE(v.utm_source, '(без utm)')
        END
    END AS channel
FROM leads AS l
LEFT JOIN visits AS v ON v.visit_id = l.visit_id;

-- Оплата и пометка «первая по брони». Первая: самая ранняя по paid_at,
-- а не первая пришедшая; при равном времени меньший payment_id.
CREATE VIEW payment_states AS
SELECT
    payment_id,
    booking_id,
    amount_kopecks,
    paid_at,
    ROW_NUMBER() OVER (
        PARTITION BY booking_id ORDER BY paid_at, payment_id
    ) = 1 AS is_first
FROM payments;

-- Бронь с каналом заявки, отменой и оплатами.
CREATE VIEW booking_states AS
SELECT
    b.booking_id,
    CASE
        WHEN b.lead_id IS NULL THEN '(бронь без заявки)'
        ELSE COALESCE(lc.channel, '(заявка не получена)')
    END AS channel,
    b.houses,
    b.check_in,
    b.check_out,
    b.house_nights,
    b.created_at,
    c.cancelled_at,
    p.first_paid_at,
    COALESCE(p.payments, 0) AS payments,
    COALESCE(p.paid_kopecks, 0) AS paid_kopecks
FROM bookings AS b
LEFT JOIN booking_cancellations AS c ON c.booking_id = b.booking_id
LEFT JOIN (
    SELECT booking_id,
           MAX(CASE WHEN is_first THEN paid_at END) AS first_paid_at,
           COUNT(*) AS payments,
           SUM(amount_kopecks) AS paid_kopecks
    FROM payment_states
    GROUP BY booking_id
) AS p ON p.booking_id = b.booking_id
LEFT JOIN lead_channels AS lc
    ON  lc.source = b.lead_source
    AND lc.cabinet_id = b.lead_cabinet_id
    AND lc.lead_id = b.lead_id;
