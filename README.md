# Text-to-SQL Analytics Agent

A FastAPI service that turns business questions ("What was revenue by category last quarter?") into
**read-only PostgreSQL**, runs it safely, and returns the results. It finds the tables relevant to each
question, and when a query fails it sends the Postgres error back to the LLM to fix the SQL.
A 61-question benchmark compares prompting strategies by execution accuracy.

**Stack:** Python · FastAPI · React (Vite) · LangChain (Claude or GPT) · PostgreSQL · sqlglot · psycopg 3 · pytest · Docker · GitHub Actions / Cloud Build

```
POST /v1/query  {"question": "Top 5 customers by revenue"}
        │
        ▼
 schema retrieval ──► prompt (strategy) ──► LLM ──► SQL guard ──► Postgres (read-only)
                                             ▲            │              │
                                             └── repair ◄─┴── error ◄────┘   (max 2 repairs)
```

## Features

- **Schema retrieval.** BM25 over table/column comments and categorical values, plus a business
  glossary. Foreign-key path expansion then adds the bridge tables a join needs. Optional FAISS
  embeddings.
- **Self-correction.** Validation errors and Postgres errors (including its `HINT`s) go back to the
  model. The number of repair attempts is capped.
- **Defense in depth for read-only access.** Five independent layers: an AST guard (sqlglot), a
  read-only DB role with only `SELECT` grants, `READ ONLY` transactions that always roll back, a
  statement timeout, and a server-side cursor that caps rows.
- **API security.** API keys with constant-time comparison, per-client rate limiting, size limits,
  security headers, and no internal errors leaked to clients.
- **Observability.** Structured JSON logs with request IDs, an access log, and an audit log of every
  generated SQL statement. Result rows are never logged.
- **Benchmark.** 58 answerable and 3 must-refuse questions, scored by execution accuracy across
  4 prompt strategies, with a repair ablation.
- **Tests.** 105 pytest tests: 98 use a scripted fake LLM and need no API key or database; 7 run
  against a real Postgres.

## Quick start (Docker)

First time on Windows? [docs/LOCAL_RUN.md](docs/LOCAL_RUN.md) walks through installing Docker, starting the
database, and using the web UI, step by step.

```bash
cp .env.example .env            # add ANTHROPIC_API_KEY (or OPENAI_API_KEY + LLM_PROVIDER=openai)
docker compose up --build       # Postgres with seeded data + API on :8080
```

```bash
curl -s localhost:8080/v1/query \
  -H "X-API-Key: change-me-local-dev-key" -H "Content-Type: application/json" \
  -d '{"question": "What is the total revenue by product category, highest first?"}'
```

Web UI: http://localhost:8080/ (enter the API key at the top right) · Interactive API docs: http://localhost:8080/docs

## Quick start (without Docker)

```bash
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r api/requirements-dev.txt
# Create the database and load it (as a superuser):
createdb analytics
for f in db/init/*.sql; do psql -d analytics -v ON_ERROR_STOP=1 -f "$f"; done
cp .env.example .env                                 # set your API key and DATABASE_URL
cd api
uvicorn app.main:create_app --factory --reload --port 8080 --env-file ../.env
```

Web UI (needs Node.js 20+; from the repo root, in a second terminal):

```bash
cd frontend
npm install
npm run build      # builds into api/app/static; FastAPI then serves it at http://localhost:8080/
npm run dev        # or: live-reloading dev server on http://localhost:5173 (calls the API on :8080)
```

## API

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/v1/query` | key | Question → SQL → results. `200` success, `400` refused, `422` could not repair, `503` LLM down |
| POST | `/v1/sql/validate` | key | Run the SQL guard only (no execution) |
| GET | `/v1/schema` | key | Introspected tables, columns, comments, categorical values |
| POST | `/v1/schema/refresh` | key | Re-introspect after a migration, no restart |
| GET | `/v1/strategies` | key | Available prompt strategies |
| GET | `/` | none | React web UI (its API calls still need the key; `ENABLE_UI=false` to turn off) |
| GET | `/health` | none | Liveness |
| GET | `/ready` | none | Readiness (DB reachable) |

Example response (abridged):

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

## Tests

```bash
cd api
pytest -q                                   # unit tests: no DB, no API key
TEST_DATABASE_URL=postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics pytest -q   # + integration
ruff check .
```

## Benchmark

```bash
cd api
python -m benchmark.run_benchmark --oracle          # harness sanity check, no LLM calls (expect 100%)
python -m benchmark.run_benchmark                   # all 4 strategies × 61 questions
python -m benchmark.run_benchmark --max-repairs 0   # ablation: no self-correction
python -m benchmark.run_benchmark --provider openai --model gpt-4.1
```

Results are written to `api/benchmark/results/` as Markdown (summary) and JSON (every question, SQL and
attempt). See [docs/BENCHMARK.md](docs/BENCHMARK.md) for the method.

## Documentation

**New to the project?** Start with the [Beginner's Guide](docs/guide/README.md). It explains every
concept, the database, architecture and security, follows a question through the code step by step,
and ends with hands-on exercises. [docs/README.md](docs/README.md) lists every document by topic.

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, request lifecycle, design decisions and trade-offs
- [docs/SECURITY.md](docs/SECURITY.md): threat model, security layers, logging and audit
- [docs/BENCHMARK.md](docs/BENCHMARK.md): evaluation method, metrics, how to read results

## Project layout

```
api/                   Python service (run its commands from this folder)
  app/
    main.py            FastAPI app factory, middleware, routes
    agent.py           generate → validate → execute → repair loop
    retriever.py       BM25 / FAISS schema retrieval + FK join-path expansion
    prompts.py         prompt strategies, few-shot selection, SQL extraction
    sql_guard.py       sqlglot AST read-only policy
    db.py              read-only execution (pool, READ ONLY tx, timeout, server-side cursor)
    schema_catalog.py  Postgres introspection (columns, comments, keys, categorical values)
    security.py        API keys, rate limiting, security headers
    logging_config.py  JSON logs + request-id context
    llm.py             Claude / GPT via LangChain
    config.py          settings from env
    data/              few-shot examples, business glossary
  benchmark/           questions.yaml, runner, result comparison
  tests/               unit + integration tests
  requirements*.txt    Python dependencies
frontend/              React UI (Vite); `npm run build` outputs to api/app/static/
db/init/               schema (with COMMENTs), deterministic seed, read-only role
docs/                  architecture, security, benchmark, beginner's guide
Dockerfile             one image: builds frontend/, then packages it with api/
docker-compose.yml     Postgres + the app, for local use
```
