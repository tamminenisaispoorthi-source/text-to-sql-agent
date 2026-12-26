# 1. The big picture

## The problem

A company keeps its data (customers, orders, products, payments) in a **database**. To get answers
out of a database you write **SQL**, a language for asking questions about tables of data:

```sql
SELECT c.name AS category, sum(oi.quantity * oi.unit_price) AS revenue
FROM order_items oi
JOIN products p   ON p.product_id = oi.product_id
JOIN categories c ON c.category_id = p.category_id
GROUP BY c.name;
```

Most people in a business (managers, sales, marketing) can't write that. They can ask the question
in English, though: *"What is the revenue for each category?"*

**Large language models (LLMs)** like Claude and GPT can write SQL. Simply connecting an LLM to a
database causes four problems:

| Problem | Example | How this project solves it |
|---|---|---|
| The LLM doesn't know your tables | It invents a table called `sales` that doesn't exist | **Schema retrieval**: describe the real tables to it in the prompt |
| The LLM makes mistakes | It writes `status = 'Complete'` when the real value is `'completed'` | **Self-correction**: show it the database error and ask it to fix the query |
| The LLM could do damage | It writes `DELETE FROM orders` | **Five safety layers**, so queries can only read, and only briefly |
| You can't tell if it's good | "It looks right" is not a measurement | **A benchmark**: 61 questions with known correct answers |

## An analogy: a careful research assistant

Imagine you hire a research assistant to answer questions using the company's filing room.

1. **You ask a question** at the front desk. The receptionist checks your ID badge
   (*API key*) and makes sure you are not asking 1,000 questions a minute (*rate limit*).
2. **The assistant looks at the index of the filing room** and pulls out the descriptions of only
   the 3 or 4 cabinets that matter for your question (*schema retrieval*). If two cabinets are
   connected only through a third one, they grab that one too (*join-path expansion*).
3. **They hand those descriptions, plus a few examples of past answers, to an expert** who writes
   the exact instructions for finding the answer (*the LLM writes SQL*).
4. **A supervisor reads the instructions** before anyone acts on them. If they say "shred files",
   the supervisor refuses outright. If they refer to a cabinet that doesn't exist, the supervisor
   sends them back to be fixed (*the SQL guard*).
5. **A clerk who only has a read-only key** goes into the filing room and follows the instructions,
   with a stopwatch (5-second limit) and a basket that only holds 200 pages (*read-only database
   execution*).
6. **If the clerk comes back saying "there's no drawer called 'state', did you mean 'status'?"**,
   that message goes back to the expert, who fixes the instructions. This can happen at most twice
   (*the repair loop*).
7. **You get the answer**, plus the exact instructions that were used, so you can check the work.

Every step is written into a logbook with a ticket number (*request ID*), so if an answer is wrong
you can trace exactly what happened.

## The flow, as a diagram

```
  You:  POST /v1/query  {"question": "Top 5 customers by revenue"}
          │
          ▼
  ┌──────────────────────┐
  │ FastAPI web server   │  checks API key, rate limit, request size
  └──────────┬───────────┘
             ▼
  ┌──────────────────────┐
  │ Schema retriever     │  picks the relevant tables (BM25 + glossary + foreign-key paths)
  └──────────┬───────────┘
             ▼
  ┌──────────────────────┐
  │ Prompt builder       │  rules + table descriptions + similar examples
  └──────────┬───────────┘
             ▼
  ┌──────────────────────┐
  │ LLM (Claude or GPT)  │◄────────────────────────┐
  └──────────┬───────────┘                         │
             ▼                                     │  "repair": here is the error,
  ┌──────────────────────┐   broken SQL            │  please fix it
  │ SQL guard            ├─────────────────────────┤  (at most 2 times)
  └──────────┬───────────┘                         │
             │ dangerous SQL → refuse (400)        │
             ▼                                     │
  ┌──────────────────────┐   database error        │
  │ PostgreSQL           ├─────────────────────────┘
  │ (read-only user)     │
  └──────────┬───────────┘
             ▼
  Response: the SQL, the rows, every attempt, tokens used, time taken
```

## What you get back

```json
{
  "request_id": "5be34873...",
  "status": "success",
  "sql": "SELECT c.name AS category, round(sum(oi.quantity * oi.unit_price * (1 - oi.discount)), 2) AS revenue ...",
  "columns": ["category", "revenue"],
  "rows": [["Beauty", 574561.43], ["Toys", 520074.25]],
  "tables_considered": ["order_items", "orders", "products", "categories"],
  "attempts": [{"sql": "...", "error": null, "stage": null, "llm_latency_ms": 1840, "db_latency_ms": 12}],
  "usage": {"input_tokens": 1650, "output_tokens": 95},
  "latency_ms": 1870
}
```

The `status` field is one of three values:

| status | HTTP code | Meaning |
|---|---|---|
| `success` | 200 | The query ran and you have rows |
| `refused` | 400 | The question can't be answered from this data, or the SQL was dangerous |
| `failed` | 422 | The LLM couldn't produce working SQL even after the repairs |

## The main parts of the repository

```
text-to-sql-agent/
├── api/                 ← everything Python; run Python commands from here
│   ├── app/                 ← the web service (the actual product)
│   │   ├── main.py          ← web server: routes, middleware, startup
│   │   ├── agent.py         ← the brain: retrieve → generate → check → run → repair loop
│   │   ├── retriever.py     ← picks the relevant tables for a question
│   │   ├── prompts.py       ← builds the text sent to the LLM; pulls SQL out of the reply
│   │   ├── sql_guard.py     ← checks SQL is read-only before it runs
│   │   ├── db.py            ← runs SQL on PostgreSQL safely
│   │   ├── schema_catalog.py← reads the database structure (tables, columns, comments)
│   │   ├── security.py      ← API keys, rate limiting, security headers
│   │   ├── llm.py           ← creates the Claude or GPT client
│   │   ├── config.py        ← all settings, read from environment variables
│   │   ├── logging_config.py← structured JSON logs with request IDs
│   │   ├── schemas.py       ← shapes of the JSON requests and responses
│   │   └── data/            ← few-shot examples and the business glossary (YAML)
│   ├── benchmark/           ← 61 test questions + the script that scores the agent
│   ├── tests/               ← automated tests (pytest)
│   ├── requirements*.txt    ← Python libraries the project needs
│   └── pyproject.toml       ← settings for pytest and ruff (the linter)
├── frontend/            ← React web page for asking questions (built into api/app/static/)
├── db/init/             ← SQL scripts that create and fill the demo database
├── docs/                ← documentation (you are here)
├── Dockerfile           ← how to package the app into a container
├── docker-compose.yml   ← runs the database + the app together locally
├── cloudbuild.yaml      ← deploys to Google Cloud Run
├── .github/workflows/   ← GitHub Actions: runs tests on every push
└── .env.example         ← template for your local settings and secrets
```

Next: [2. Concepts and vocabulary](02-concepts.md)
