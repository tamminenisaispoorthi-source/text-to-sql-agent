# 6. The database

**In this chapter:** [set it up](#set-up-the-database) · [the tables](#the-tables) ·
[every column](#every-column) · [one order, followed through the tables](#follow-one-order) ·
[the read-only user](#the-read-only-user) · [practice queries](#explore-it-yourself) ·
[make changes](#change-the-database) · [use your own data](#using-your-own-database)

The project comes with a demo **e-commerce** database: an online shop with customers, products,
orders, payments and support tickets. It is created by three scripts in [db/init/](../../db/init/),
which run in alphabetical order:

| Script | Does |
|---|---|
| [01_schema.sql](../../db/init/01_schema.sql) | Creates the 8 tables, their keys, constraints, **comments** and indexes |
| [02_seed.sql](../../db/init/02_seed.sql) | Fills them with fake data that is identical on every machine |
| [03_readonly_role.sql](../../db/init/03_readonly_role.sql) | Creates the `analyst_ro` user that can only read |

## Set up the database

**With Docker (recommended).** From the project folder:

```powershell
docker compose up -d db
```

The first start runs the three scripts for you. Nothing else is needed.

**Without Docker.** Install PostgreSQL 16, then follow
[chapter 3, step B2](03-setup-and-run.md#b2-create-and-fill-the-database), which runs the same scripts.

**Check that it worked:**

```powershell
docker compose exec db psql -U analyst_ro -d analytics -c "SELECT count(*) FROM orders"
```

You should see `4000`. (Without Docker:
`psql "postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics" -c "SELECT count(*) FROM orders"`.)

**How does the app find the database?** Through one setting, `DATABASE_URL`:

```
postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics
             └─ user ─┘ └─ password ─┘└─ host ─┘└port┘└database┘
```

Inside Docker the host is `db` rather than `localhost`, and `docker-compose.yml` sets that for you.

**Start again from scratch.** This **deletes the database** and rebuilds it with the demo data:

```powershell
docker compose down -v
docker compose up -d db
```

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
| `order_items` | 10,000 | `order_id`→orders, `product_id`→products, `quantity`, `unit_price`, `discount` | Lines of each order |
| `payments` | about 3,200 | `order_id`→orders, `amount`, `method`, `paid_at` | One per completed, shipped or returned order. `method`: card, paypal, gift_card |
| `support_tickets` | 800 | `customer_id`→customers, `category`, `priority`, `status`, `created_at`, `resolved_at` | Complaints/cases. `resolved_at` is NULL while open |

### Every column

**PK** = primary key, the row's unique ID. **→** = foreign key, a link to another table. Every column
must have a value except `support_tickets.resolved_at`.

| Table | Column | Type | What it holds |
|---|---|---|---|
| `regions` | `region_id` | number, PK | |
| | `name` | text, unique | Northeast, Southeast, Midwest, Southwest or West |
| `customers` | `customer_id` | number, PK | |
| | `first_name`, `last_name` | text | Fake names. Never sampled into prompts |
| | `email` | text, unique | Fake address. Never sampled into prompts |
| | `region_id` | number → `regions` | Where the customer is |
| | `segment` | text | `consumer`, `smb` (small business) or `enterprise` |
| | `signup_date` | date | When they created their account |
| `categories` | `category_id` | number, PK | |
| | `name` | text, unique | Such as Electronics or Books |
| `products` | `product_id` | number, PK | |
| | `name` | text | Such as `Books Product 06` |
| | `category_id` | number → `categories` | |
| | `unit_price` | money | **Today's** list price |
| | `cost` | money | What the shop pays. Margin = `unit_price - cost` |
| | `is_active` | true/false | False if discontinued |
| `orders` | `order_id` | number, PK | |
| | `customer_id` | number → `customers` | Who ordered |
| | `order_date` | date | From 2024-01-01 to 2025-12-31 |
| | `status` | text | `completed`, `shipped`, `pending`, `cancelled` or `returned` |
| | `channel` | text | `web`, `mobile` or `store` |
| `order_items` | `order_item_id` | number, PK | |
| | `order_id` | number → `orders` | The order this line belongs to |
| | `product_id` | number → `products` | What was bought |
| | `quantity` | number | Must be more than 0 |
| | `unit_price` | money | The price **when it was bought** |
| | `discount` | fraction | `0.10` means 10% off |
| `payments` | `payment_id` | number, PK | |
| | `order_id` | number → `orders` | The order that was paid |
| | `amount` | money | The order total after discounts |
| | `method` | text | `card`, `paypal` or `gift_card` |
| | `paid_at` | date | |
| `support_tickets` | `ticket_id` | number, PK | |
| | `customer_id` | number → `customers` | Who complained |
| | `created_at` | date and time | |
| | `category` | text | `shipping`, `refund`, `product_defect`, `account` or `billing` |
| | `priority` | text | `low`, `medium`, `high` or `urgent` |
| | `status` | text | `open`, `resolved` or `closed` |
| | `resolved_at` | date and time, or empty | Empty (`NULL`) while the ticket is open |

The database enforces these rules itself. Three kinds of rule appear in the schema file:
- **Foreign keys** (`REFERENCES`): an order can't belong to a customer who doesn't exist.
- **Checks** (`CHECK`): `status` can't be `'compleet'`, because it isn't on the list.
- **Indexes** (`CREATE INDEX`): not a rule but a shortcut, like the index of a book. They make it fast
  to find, for example, all orders of one customer.

### Follow one order

Splitting data over 8 tables seems odd until you follow one order. Here is order number 3:

```
orders        order 3, 2025-08-20, completed, customer_id ─► customers  Lucas, region_id ─► regions  West
order_items   Electronics Product 10       1 × 109.76, 10% off  =  98.78
              Home & Kitchen Product 07    4 ×  97.77, 10% off  = 351.97
              Books Product 06             4 × 103.71, 10% off  = 373.36
              Beauty Product 05            1 × 170.70           = 170.70
payments      994.81
```

Lucas's region is stored once, not copied onto every order, so a correction happens in one place. The
price of splitting is that most questions need a `JOIN` to put the pieces back together. Writing
those joins is exactly what the agent does for you.

> The payment is 994.81 and the lines add up to 994.81. Try to confirm it with your own query.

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

-- Customers who have never ordered (an "anti-join"). Expect 0 rows: here, everyone has ordered.
SELECT c.customer_id, c.first_name, c.last_name
FROM customers c
WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id);

-- Try a write. It fails: the user is read-only.
UPDATE orders SET status = 'pending' WHERE order_id = 1;
```

The [benchmark questions](../../api/benchmark/questions.yaml) contain 58 more questions with correct
SQL. They're excellent SQL practice: read the question, write your own query, then compare.

## Change the database

`analyst_ro` can't change anything, so connect as the administrator, `postgres`:

```powershell
docker compose exec db psql -U postgres -d analytics
```

**Example: add a table.** Always add comments, because the agent learns from them:

```sql
CREATE TABLE reviews (
    review_id  SERIAL PRIMARY KEY,
    product_id INT NOT NULL REFERENCES products(product_id),
    rating     INT NOT NULL CHECK (rating BETWEEN 1 AND 5)
);
COMMENT ON TABLE reviews IS 'Product reviews / ratings / feedback from customers.';
COMMENT ON COLUMN reviews.rating IS 'Star rating from 1 (worst) to 5 (best).';
```

`analyst_ro` can read it straight away, thanks to the `ALTER DEFAULT PRIVILEGES` line you saw above.
Then tell the running API to look again:

```powershell
$headers = @{ "X-API-Key" = "change-me-local-dev-key" }
Invoke-RestMethod -Method Post http://localhost:8080/v1/schema/refresh -Headers $headers
```

The answer should list `reviews`. To keep the change after a reset, add the same SQL to
`db/init/01_schema.sql`.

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
