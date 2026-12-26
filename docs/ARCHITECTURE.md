# Architecture

> New to the project? Start with [The architecture, explained](guide/09-architecture.md).

## 1. Problem

Business users have questions; the answers sit in a relational database; writing SQL is the
bottleneck. An LLM can write SQL, but four problems come with it:

1. **It doesn't know your schema.** It invents table and column names.
2. **It gets SQL wrong.** Wrong join, wrong column, wrong categorical value (`'Completed'` vs `'completed'`).
3. **It is dangerous.** Generated SQL could modify data, read system tables, or run forever.
4. **"Looks right" isn't measurable.** You need a benchmark to know whether a prompt change helped.

The service answers each one: **schema retrieval**, a **self-correction loop**, a **layered read-only
safety model**, and an **execution-accuracy benchmark**.

## 2. System overview

```mermaid
flowchart LR
    C[Client] -->|POST /v1/query<br/>X-API-Key| MW[Middleware<br/>request-id · size limit · headers · access log]
    MW --> SEC[Auth + rate limit]
    SEC --> AG[TextToSQLAgent]

    subgraph Agent loop  [bounded: 1 + max_repairs LLM calls]
      AG --> RET[Schema retriever<br/>BM25 + glossary + FK paths]
      RET --> PR[Prompt builder<br/>strategy + few-shot]
      PR --> LLM[(Claude / GPT<br/>via LangChain)]
      LLM --> EX[Extract SQL]
      EX --> G[SQL guard<br/>sqlglot AST]
      G -->|InvalidSQLError| REP[Repair prompt]
      G -->|UnsafeSQLError| REF[Refuse]
      G -->|ok| DB[(PostgreSQL<br/>read-only role)]
      DB -->|error + HINT| REP
      REP --> LLM
    end

    DB -->|rows| RESP[QueryResponse]
    CAT[SchemaCatalog<br/>introspected at startup] -.-> RET
    CAT -.-> G
    CAT -.-> PR
```

### Components

| Module | Responsibility |
|---|---|
| `frontend/` | React UI. Built to static files that FastAPI serves at `/`; uses the same public API as any client |
| `api/app/main.py` | App factory, dependency wiring, middleware, routes, HTTP status mapping |
| `api/app/agent.py` | The control loop; records attempts, tokens and latency; audit logging |
| `api/app/schema_catalog.py` | Introspects Postgres: columns, types, `COMMENT`s, PK/FK, categorical values |
| `api/app/retriever.py` | Picks relevant tables (BM25 or FAISS), then adds FK bridge tables |
| `api/app/prompts.py` | 4 prompt strategies, dynamic few-shot selection, SQL extraction |
| `api/app/sql_guard.py` | Static read-only policy on the parsed AST |
| `api/app/db.py` | Connection pool, read-only transactions, timeouts, row caps, LLM-friendly errors |
| `api/app/security.py` | API keys, rate limiter, security headers |
| `api/app/schemas.py` | Request and response models |
| `api/app/llm.py` | Creates the Claude or GPT client |
| `api/app/config.py` | Settings from environment variables and `.env` |
| `api/app/logging_config.py` | JSON logging and request-id propagation via `contextvars` |
| `api/benchmark/` | Questions + gold SQL, runner, result-set comparison |

## 3. Request lifecycle

1. **Middleware** assigns a request ID. It reuses `X-Request-ID` if it matches a safe pattern,
   otherwise generates a new one, and stores it in a `ContextVar`, so every log line carries it.
   Bodies over 16 KB are rejected with `413`.
2. **Auth and rate limit** (`security.enforce`): the API key is compared in constant time, then
   checked against a per-client token bucket.
3. **Retrieval**: BM25 scores each table's document (name, comments, column names, categorical
   values). Glossary terms expand the query (`spend` → `order_items`, `orders`). Up to `top_k` tables
   are kept if they score at least 25% of the best match, then the shortest FK path between every
   pair is added.
4. **Prompting**: a system prompt with rules, compact DDL with comments for the selected tables, and
   optionally the 3 most similar solved examples and a "plan first" instruction.
5. **Generation → validation → execution**, looping:
   - The model says `CANNOT_ANSWER: …` → **refused** (400).
   - The guard raises `UnsafeSQLError` → **refused**, no repair (400).
   - The guard raises `InvalidSQLError` (syntax error, unknown table) → repair prompt.
   - Postgres raises an error (unknown column, type mismatch, timeout) → repair prompt with the
     Postgres message, `DETAIL` and `HINT`.
   - Success → return rows (200).
   - Out of attempts → **failed** with the full attempt history (422).
6. **Response** includes the SQL, rows, tables considered, every attempt, token usage and latency,
   so a client can show its work.

## 4. Key design decisions

### 4.1 A bounded loop, not a free-form agent
The "agent" is a deterministic loop with at most `1 + max_repairs` LLM calls, not a tool-calling
agent that decides its own next step. Cost and latency are predictable, every branch is unit
tested, and failure modes are explicit. A ReAct-style agent (one that can call "list tables" or
"sample rows" tools) gives more flexibility at the cost of unbounded loops. The benchmark is the way
to decide whether that flexibility pays off.

### 4.2 Retrieval with join-path expansion
Sending the whole schema works for 8 tables but not for 300 (context cost, distraction). Pure
similarity retrieval has a specific failure for SQL: "revenue by category" matches `order_items` and
`categories`, but the join needs `products` in between, and `products` isn't semantically similar to
the question. A BFS over the FK graph adds those bridge tables. The design favors recall over
precision: a missing table is fatal, while an extra one costs only tokens.

**Why BM25 by default, not embeddings?** It is deterministic, needs no API call, is easy to test,
and works well because schema documents are short and keyword-heavy. Paraphrase gaps are covered
by table/column `COMMENT`s and a small business glossary (a minimal semantic layer). FAISS with
embeddings is available (`RETRIEVER=faiss`) for larger schemas with vaguer vocabulary.

### 4.3 Metadata is the prompt
The schema text the model sees comes from the database itself: `COMMENT ON TABLE/COLUMN` (business
definitions such as "revenue = quantity × unit_price × (1 − discount), completed and shipped only")
and **categorical values** sampled from low-cardinality text columns. That last piece removes a
whole class of errors (`status = 'Complete'`). Columns that hold personal data (`email`,
`first_name`, …) are never sampled.

### 4.4 Self-correction from real errors
Postgres error messages are precise and often contain a fix: `column "state" does not exist. HINT:
Perhaps you meant "orders.status"`. Passing the model its previous answer plus the error is cheap
and effective. Errors are split by type:
- **Repairable:** syntax errors, unknown tables (caught by the guard before reaching the DB),
  unknown columns, type errors, timeouts.
- **Not repairable:** policy violations. "Repairing" a `DELETE` would turn a destructive request
  into something that runs, so it is refused instead.

### 4.5 The guard validates; it never rewrites
The guard parses SQL into an AST with sqlglot and checks it. It does **not** rewrite it (for
example by injecting `LIMIT`), because rewriting can change semantics and means you log one query
and run another. Row capping happens at execution instead: a **server-side cursor** streams only
`max_rows + 1` rows from Postgres.

### 4.6 Synchronous code by design
Endpoints are `def`, not `async def`. FastAPI runs them in a threadpool. psycopg's sync pool and
LangChain's `invoke` are simple and thread-safe. At this service's concurrency (bounded by LLM
latency and rate limits) async adds complexity without throughput gains. The move to `ainvoke` and
`AsyncConnectionPool` is mechanical if needed.

### 4.7 Provider-agnostic LLM
LangChain's `BaseChatModel` gives one interface over Claude and GPT, so switching providers or
benchmarking them against each other is a config change. The agent only calls `.invoke()`, so tests
substitute a scripted fake.

## 5. Data model (demo database)

E-commerce analytics: `regions`, `customers`, `categories`, `products`, `orders`, `order_items`,
`payments`, `support_tickets`. Every column is described in
[guide chapter 6](guide/06-database.md#every-column). 500 customers, 4,000 orders, 10,000 line items, 800 tickets. Seed data
is **deterministic** (`setseed`, fixed date ranges), so benchmark gold answers stay stable across
machines.

```
regions 1─* customers 1─* orders 1─* order_items *─1 products *─1 categories
                 │             └──1 payments
                 └─* support_tickets
```

## 6. Deployment

- **Container:** a Node stage builds the UI, then `python:3.12-slim` serves it with the API as a
  non-root user. `uvicorn --factory` builds the app at startup,
  so importing the module never opens DB connections.
- **Cloud Run** via `cloudbuild.yaml`: lint + tests → build → push → deploy with
  `--no-allow-unauthenticated`. Secrets come from Secret Manager; JSON logs go to Cloud Logging.
- **Health:** `/health` (liveness, no dependencies) and `/ready` (DB reachable).
- **CI** (GitHub Actions): ruff, a Postgres service container with the init scripts, unit and
  integration tests, a benchmark oracle run, and a Docker build.

## 7. Limitations and next steps

| Limitation | Next step |
|---|---|
| Rate limiter is in-memory (per instance) | Redis token bucket or API-gateway limits |
| BM25 retrieval misses heavy paraphrase | Hybrid BM25 + embeddings; retrieve columns, not just tables |
| Glossary and few-shot bank are hand-written | Mine them from query logs; dynamic examples from a vector store |
| No semantic check of results | An LLM or rule-based check of empty/implausible results; repair on "0 rows" |
| No caching | Cache question → SQL for repeated questions; Anthropic prompt caching for the static system prompt |
| Single database | Per-tenant catalogs and connection pools; row-level security for multi-tenant data |
| Text answers only | Natural-language summary and chart suggestion from the result set |
