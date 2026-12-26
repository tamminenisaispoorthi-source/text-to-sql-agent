# 6. The database

The project comes with a demo **e-commerce** database: an online shop with customers, products,
orders, payments and support tickets. It is created by three scripts in [db/init/](../../db/init/),
which run in alphabetical order:

| Script | Does |
|---|---|
| [01_schema.sql](../../db/init/01_schema.sql) | Creates the 8 tables, their keys, constraints, **comments** and indexes |
| [02_seed.sql](../../db/init/02_seed.sql) | Fills them with deterministic fake data |
| [03_readonly_role.sql](../../db/init/03_readonly_role.sql) | Creates the `analyst_ro` user that can only read |

## The tables

```
regions 1───* customers 1───* orders 1───* order_items *───1 products *───1 categories
                  │               │
                  │               └──1 payments   (one payment per paid order)
                  │
                  └───* support_tickets
```

`1───*` means "one to many": one region has many customers; each customer belongs to one region.

| Table | Rows | Key columns | Meaning |
|---|---|---|---|
| `regions` | 5 | `region_id`, `name` | US sales regions (Northeast, Southeast, Midwest, Southwest, West) |
| `customers` | 500 | `customer_id`, `region_id`→regions, `segment`, `signup_date` | Buyers. `segment` is `consumer`, `smb` or `enterprise` |
| `categories` | 6 | `category_id`, `name` | Electronics, Home & Kitchen, Books, Sports & Outdoors, Beauty, Toys |
| `products` | 60 | `product_id`, `category_id`→categories, `unit_price`, `cost`, `is_active` | Catalog. Margin = `unit_price - cost` |
| `orders` | 4,000 | `order_id`, `customer_id`→customers, `order_date`, `status`, `channel` | `status`: completed, shipped, pending, cancelled, returned. `channel`: web, mobile, store |
| `order_items` | ~10,000 | `order_id`→orders, `product_id`→products, `quantity`, `unit_price`, `discount` | Lines of each order |
| `payments` | one per paid order | `order_id`→orders, `amount`, `method`, `paid_at` | `method`: card, paypal, gift_card |
| `support_tickets` | 800 | `customer_id`→customers, `category`, `priority`, `status`, `created_at`, `resolved_at` | Complaints/cases. `resolved_at` is NULL while open |

### The business rule you need to know

**Revenue** = `sum(quantity * unit_price * (1 - discount))` from `order_items`, counting only
orders whose `status` is `'completed'` or `'shipped'`.

This rule isn't written in Python anywhere. It lives in the **table comments**:

```sql
COMMENT ON TABLE orders IS 'Customer orders / purchases. Revenue questions usually count only completed and shipped orders.';
COMMENT ON TABLE order_items IS 'Line items of each order. Line revenue / sales = quantity * unit_price * (1 - discount).';
```

The agent reads these comments at startup and puts them in the prompt, and one of the few-shot
examples demonstrates the rule. Note that `order_items.unit_price` is the price **at the time of
purchase**, which can differ from the current `products.unit_price`.

## Why the comments matter so much

Look at how the comments are written in [01_schema.sql](../../db/init/01_schema.sql):

```sql
COMMENT ON TABLE customers IS 'Customers / buyers / clients who place orders.';
COMMENT ON TABLE support_tickets IS 'Customer support tickets / complaints / cases.';
COMMENT ON COLUMN customers.signup_date IS 'Date the customer created their account (joined / registered).';
```

The synonyms (`buyers / clients`, `complaints / cases`, `joined / registered`) are deliberate. The
BM25 retriever matches **words**, so a question about "complaints" finds `support_tickets` because
"complaints" is in its comment. Good comments are the cheapest way to make the agent smarter.

## The demo data is deterministic

[02_seed.sql](../../db/init/02_seed.sql) generates the data with Postgres's `random()`, but starts with
`SELECT setseed(0.42);`. A fixed seed makes `random()` produce the **same sequence every time**, so
every machine that builds the database gets identical data. All dates are fixed (2022–2025), never
relative to "today".

Why that matters: the benchmark compares the agent's results with the results of a gold query.
If the data changed between runs or machines, the expected answers would change too.

Other details in the seed script:
- Names and emails come from arithmetic on the row number, so they are fake but repeatable.
- Some values appear more often on purpose: 60% of orders are `completed`, `card` is the most
  common payment method. Realistic skew makes questions more interesting.
- `WITH x AS MATERIALIZED (...)`: forces Postgres to compute the random values once. Without it, the
  planner might re-evaluate `random()` and break determinism.
- `ANALYZE` at the end updates statistics so Postgres plans queries well.

## The read-only user

[03_readonly_role.sql](../../db/init/03_readonly_role.sql):

```sql
CREATE ROLE analyst_ro WITH LOGIN PASSWORD 'analyst_ro_pw';
GRANT CONNECT ON DATABASE analytics TO analyst_ro;           -- may connect
GRANT USAGE ON SCHEMA public TO analyst_ro;                  -- may see the tables
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst_ro;   -- may read them. Nothing else.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analyst_ro;  -- also future tables
ALTER ROLE analyst_ro SET default_transaction_read_only = on;  -- every transaction starts read-only
ALTER ROLE analyst_ro SET statement_timeout = '5s';            -- backup timeout
```

This is **the last line of defense**. Even if every check in the Python code had a bug, this user
has no permission to `INSERT`, `UPDATE`, `DELETE`, `DROP` or anything else. An integration test
proves it by connecting directly, turning read-only mode off, and showing that an `UPDATE` still
fails with "permission denied".

> The password `analyst_ro_pw` is for local development only. In production, use a strong
> password stored in a secret manager.

There are two Postgres users in play:

| User | Password | Used by | Can |
|---|---|---|---|
| `postgres` | `postgres` (Docker only) | the init scripts, you as admin | everything |
| `analyst_ro` | `analyst_ro_pw` | the API, the tests, the benchmark | `SELECT` only |

## Explore it yourself

With the database running (Docker or local), connect with `psql`:

```powershell
# Docker:
docker compose exec db psql -U analyst_ro -d analytics
# Local install:
psql "postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics"
```

Useful `psql` commands: `\dt` (list tables), `\d+ orders` (columns **and comments**), `\q` (quit).

Practice queries, from easy to harder:

```sql
-- How many orders in each status?
SELECT status, count(*) FROM orders GROUP BY status ORDER BY count(*) DESC;

-- Revenue by category (the business rule in action)
SELECT c.name AS category,
       round(sum(oi.quantity * oi.unit_price * (1 - oi.discount)), 2) AS revenue
FROM order_items oi
JOIN orders o     ON o.order_id = oi.order_id
JOIN products p   ON p.product_id = oi.product_id
JOIN categories c ON c.category_id = p.category_id
WHERE o.status IN ('completed', 'shipped')
GROUP BY c.name
ORDER BY revenue DESC;

-- Monthly order counts in 2025
SELECT date_trunc('month', order_date)::date AS month, count(*) AS orders
FROM orders
WHERE order_date >= DATE '2025-01-01' AND order_date < DATE '2026-01-01'
GROUP BY 1 ORDER BY 1;

-- Customers who have never ordered (an "anti-join")
SELECT c.customer_id, c.first_name, c.last_name
FROM customers c
WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id);

-- Try a write. It fails: the user is read-only.
UPDATE orders SET status = 'pending' WHERE order_id = 1;
```

The [benchmark questions](../../api/benchmark/questions.yaml) contain 58 more questions with correct
SQL. They're excellent SQL practice: read the question, write your own query, then compare.

## Using your own database

The agent isn't tied to this schema; it introspects whatever it connects to. To point it at
another Postgres database:

1. Create a read-only role like `analyst_ro` there.
2. Add `COMMENT ON TABLE/COLUMN` descriptions with business meanings and synonyms.
3. Set `DATABASE_URL` (and `DB_SCHEMA` if the tables aren't in `public`).
4. Rewrite [examples.yaml](../../api/app/data/examples.yaml) and
   [glossary.yaml](../../api/app/data/glossary.yaml) for the new domain.
5. Write new benchmark questions if you want to measure accuracy.

Next: [7. Tests and the benchmark](07-tests-and-benchmark.md)
