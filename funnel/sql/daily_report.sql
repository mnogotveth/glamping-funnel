-- Дневная сводка по московским суткам.
-- Параметры :day_start, :day_end: полуинтервал [начало, конец) суток в UTC,
-- в формате хранения (ISO 8601 с микросекундами и Z), см. funnel/moscow.py.
--
--   leads              уникальные заявки, созданные в эти сутки;
--   first_prepayments  брони, чья первая (самая ранняя по paid_at) оплата
--                      пришлась на эти сутки; доплаты не считаются;
--   house_nights       домо-ночи (домики x ночи) этих броней, если бронь
--                      не отменена. Продажа относится к дню первой оплаты.
--
-- Разрез по каналу заявки (представления в views.sql). Оплата, чья бронь
-- ещё не пришла, считается предоплатой с каналом «(бронь не получена)».

WITH
facts AS (
    SELECT channel, 1 AS leads, 0 AS first_prepayments, 0 AS house_nights
    FROM lead_channels
    WHERE created_at >= :day_start AND created_at < :day_end

    UNION ALL

    SELECT
        COALESCE(b.channel, '(бронь не получена)'),
        0,
        1,
        CASE WHEN b.booking_id IS NOT NULL AND b.cancelled_at IS NULL
             THEN b.house_nights ELSE 0 END
    FROM payment_states AS fp
    LEFT JOIN booking_states AS b ON b.booking_id = fp.booking_id
    WHERE fp.is_first
      AND fp.paid_at >= :day_start AND fp.paid_at < :day_end
)
SELECT channel, is_total, leads, first_prepayments, house_nights
FROM (
    SELECT channel, 0 AS is_total,
           SUM(leads) AS leads,
           SUM(first_prepayments) AS first_prepayments,
           SUM(house_nights) AS house_nights
    FROM facts
    GROUP BY channel

    UNION ALL

    SELECT 'ИТОГО', 1,
           COALESCE(SUM(leads), 0),
           COALESCE(SUM(first_prepayments), 0),
           COALESCE(SUM(house_nights), 0)
    FROM facts
) AS report
ORDER BY is_total, channel;
