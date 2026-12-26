-- Deterministic seed data. setseed() makes random() reproducible so the
-- benchmark's gold answers are stable across machines and rebuilds.
-- Dates are fixed (2022-2025), never relative to now().

SELECT setseed(0.42);

INSERT INTO regions (name) VALUES
    ('Northeast'), ('Southeast'), ('Midwest'), ('Southwest'), ('West');

INSERT INTO categories (name) VALUES
    ('Electronics'), ('Home & Kitchen'), ('Books'), ('Sports & Outdoors'), ('Beauty'), ('Toys');

-- 60 products, 10 per category.
INSERT INTO products (name, category_id, unit_price, cost, is_active)
SELECT name,
       category_id,
       price,
       round((price * (0.45 + random() * 0.30))::numeric, 2),
       random() > 0.1
FROM (
    SELECT c.name || ' Product ' || lpad(g::text, 2, '0') AS name,
           c.category_id,
           round((5 + random() * 295)::numeric, 2) AS price
    FROM categories c
    CROSS JOIN generate_series(1, 10) AS g
    ORDER BY c.category_id, g
) s;

-- 500 customers. Names come from modulo arithmetic so they are deterministic.
INSERT INTO customers (first_name, last_name, email, region_id, segment, signup_date)
SELECT fn,
       ln,
       lower(fn || '.' || ln || g || '@example.com'),
       1 + floor(random() * 5)::int,
       (ARRAY['consumer', 'consumer', 'consumer', 'smb', 'enterprise'])[1 + floor(random() * 5)::int],
       DATE '2022-01-01' + floor(random() * 730)::int
FROM (
    SELECT g,
           (ARRAY['Ava', 'Liam', 'Noah', 'Emma', 'Mia', 'Lucas', 'Zoe', 'Ethan', 'Priya', 'Arjun', 'Sofia', 'Omar'])[1 + g % 12] AS fn,
           (ARRAY['Smith', 'Patel', 'Garcia', 'Kim', 'Nguyen', 'Brown', 'Lopez', 'Reddy', 'Chen', 'Davis', 'Khan', 'Miller', 'Wilson'])[1 + (g * 7) % 13] AS ln
    FROM generate_series(1, 500) AS g
) n;

-- 4,000 orders across 2024-2025.
INSERT INTO orders (customer_id, order_date, status, channel)
SELECT 1 + floor(random() * 500)::int,
       DATE '2024-01-01' + floor(random() * 731)::int,
       (ARRAY['completed', 'completed', 'completed', 'completed', 'completed', 'completed',
              'shipped', 'pending', 'cancelled', 'returned'])[1 + floor(random() * 10)::int],
       (ARRAY['web', 'web', 'mobile', 'mobile', 'store'])[1 + floor(random() * 5)::int]
FROM generate_series(1, 4000);

-- 1-4 line items per order. MATERIALIZED stops the planner from re-evaluating random().
WITH x AS MATERIALIZED (
    SELECT o.order_id,
           1 + floor(random() * 60)::int AS product_id,
           1 + floor(random() * 4)::int AS quantity,
           (ARRAY[0, 0, 0, 0.05, 0.10, 0.15])[1 + floor(random() * 6)::int]::numeric(4, 2) AS discount
    FROM orders o
    CROSS JOIN LATERAL generate_series(1, 1 + (o.order_id % 4)) AS i
    ORDER BY o.order_id, i
)
INSERT INTO order_items (order_id, product_id, quantity, unit_price, discount)
SELECT x.order_id, x.product_id, x.quantity, p.unit_price, x.discount
FROM x
JOIN products p USING (product_id)
ORDER BY x.order_id;

-- One payment per paid order (completed, shipped or returned).
INSERT INTO payments (order_id, amount, method, paid_at)
SELECT o.order_id,
       round(sum(oi.quantity * oi.unit_price * (1 - oi.discount)), 2),
       (ARRAY['card', 'card', 'card', 'paypal', 'gift_card'])[1 + floor(random() * 5)::int],
       o.order_date + (o.order_id % 3)
FROM orders o
JOIN order_items oi USING (order_id)
WHERE o.status IN ('completed', 'shipped', 'returned')
GROUP BY o.order_id, o.order_date
ORDER BY o.order_id;

-- 800 support tickets.
WITH t AS MATERIALIZED (
    SELECT 1 + floor(random() * 500)::int AS customer_id,
           TIMESTAMP '2024-01-01' + floor(random() * 730 * 24)::int * INTERVAL '1 hour' AS created_at,
           (ARRAY['shipping', 'shipping', 'refund', 'product_defect', 'account', 'billing'])[1 + floor(random() * 6)::int] AS category,
           (ARRAY['low', 'medium', 'medium', 'high', 'urgent'])[1 + floor(random() * 5)::int] AS priority,
           (ARRAY['open', 'resolved', 'resolved', 'resolved', 'closed'])[1 + floor(random() * 5)::int] AS status,
           2 + floor(random() * 120)::int AS hours_to_resolve
    FROM generate_series(1, 800)
)
INSERT INTO support_tickets (customer_id, created_at, category, priority, status, resolved_at)
SELECT customer_id,
       created_at,
       category,
       priority,
       status,
       CASE WHEN status = 'open' THEN NULL ELSE created_at + hours_to_resolve * INTERVAL '1 hour' END
FROM t;

ANALYZE;
