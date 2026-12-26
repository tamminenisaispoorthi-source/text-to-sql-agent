# 3. Set up and run it

There are two ways to run the project. **Option A (Docker)** is easiest: one command starts
both the database and the API. **Option B (without Docker)** teaches you more about each piece.

Commands are shown for **Windows PowerShell**, with macOS/Linux equivalents where they differ.

## What you need

| Tool | Why | Check it's installed |
|---|---|---|
| Python **3.11 or newer** | Runs the app (the code uses `StrEnum` and `datetime.UTC`, added in 3.11) | `python --version` |
| Git | You already have the repo | `git --version` |
| Docker Desktop (Option A) | Runs Postgres + the API in containers | `docker --version` |
| PostgreSQL 16 (Option B only) | The database, installed directly | `psql --version` |
| An **Anthropic** or **OpenAI** API key | To call Claude or GPT | from console.anthropic.com or platform.openai.com |

> You can run the **unit tests** and the **oracle benchmark** without an API key. You only need
> one to ask real questions.

---

## Step 1: Create your `.env` file

`.env` holds your settings and secrets. It is ignored by Git so you never commit keys.

```powershell
Copy-Item .env.example .env        # macOS/Linux: cp .env.example .env
```

Open `.env` and set your LLM key:

```ini
LLM_PROVIDER=anthropic
LLM_MODEL=claude-sonnet-5-5
ANTHROPIC_API_KEY=sk-ant-...your key...
```

Or, for OpenAI:

```ini
LLM_PROVIDER=openai
LLM_MODEL=gpt-4.1
OPENAI_API_KEY=sk-...your key...
```

Leave the rest as is for now. The important defaults:

- `API_KEYS=change-me-local-dev-key`: the key **you** send to **this** API. (Different from the
  LLM key: that one is what this API sends to Anthropic/OpenAI.)
- `DATABASE_URL=postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics`: connect as the
  read-only user `analyst_ro`, to database `analytics` on your machine.

Every setting is described in the [settings reference](#settings-reference) at the end of this
chapter.

---

## Option A: Run with Docker (recommended)

> Installing Docker for the first time on Windows? Follow [LOCAL_RUN.md](../LOCAL_RUN.md); it
> covers WSL 2, the Virtual Machine Platform feature, and every step after.

```powershell
docker compose up --build
```

What happens (see [docker-compose.yml](../../docker-compose.yml)):

1. A **Postgres 16** container (`db`) starts. On its first start it runs every file in
   [db/init/](../../db/init/) in order: create tables, fill them with demo data, create the read-only
   user.
2. Docker builds the **API image** from the [Dockerfile](../../Dockerfile).
3. Once Postgres reports healthy, the **API container** (`api`) starts on port **8080**.

You'll see JSON log lines. Wait for one with `"message": "schema_loaded"`: the API has read the
database structure and is ready.

To stop: `Ctrl+C`, then `docker compose down`. To **wipe the database** and start fresh:
`docker compose down -v`.

> The database data lives in a Docker volume and the init scripts only run the **first** time.
> If you change anything in `db/init/`, run `docker compose down -v` so they run again.

---

## Option B: Run without Docker

### B1. Create a virtual environment and install libraries

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1              # macOS/Linux: source .venv/bin/activate
pip install -r api/requirements-dev.txt
```

If PowerShell says running scripts is disabled, run this once and try again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Your prompt now starts with `(.venv)`. You need to activate it in every new terminal.

### B2. Create and fill the database

Install PostgreSQL 16 and make sure `psql` is on your PATH. Then, as the `postgres` superuser:

```powershell
createdb -U postgres analytics
Get-ChildItem db\init\*.sql | Sort-Object Name | ForEach-Object {
    psql -U postgres -d analytics -v ON_ERROR_STOP=1 -f $_.FullName
}
```

macOS/Linux:

```bash
createdb analytics
for f in db/init/*.sql; do psql -d analytics -v ON_ERROR_STOP=1 -f "$f"; done
```

The database **must** be called `analytics`, because the read-only role script grants
`CONNECT ON DATABASE analytics`.

### B3. Start the API

```powershell
cd api
uvicorn app.main:create_app --factory --reload --port 8080 --env-file ../.env
```

- `app.main:create_app`: the function in `api/app/main.py` that builds the app.
- `--factory`: call that function to get the app (rather than importing a ready-made app object).
- `--reload`: restart automatically when you edit code. Handy while learning.
- `--env-file ../.env`: **needed for your LLM key.** The app finds its own settings in `.env`, but the
  Claude and GPT libraries only look at environment variables. This option copies `.env` into them.
  Without it, questions fail with `503`.

---

## Step 2: Ask your first question

### Using the web UI (easiest)

With Docker (Option A) the UI is built into the image, so just open **http://localhost:8080/**.

Without Docker (Option B), build it once. You need [Node.js](https://nodejs.org) 20 or newer.
In a second terminal, from the repo root:

```powershell
cd frontend
npm install          # download React and Vite into frontend/node_modules
npm run build        # compile the UI into api/app/static/
cd ..
```

Then open **http://localhost:8080/**:

1. Paste `change-me-local-dev-key` into the **API key** box at the top right and click **Connect**.
   The dot next to it is green when the database is reachable. The Schema panel on the left fills
   with the tables.
2. Type a question, or click one of the example chips, and press **Ask** (or Ctrl+Enter).
3. You'll see the status, the generated SQL (with a Copy button), the result table, and the
   **Attempts** list. Open it to see each try, and any error that triggered a repair.

**Changing the UI?** Run `npm run dev` in `frontend/` and open **http://localhost:5173**
instead. Edits show up instantly, and API calls are forwarded to the API on port 8080 (keep it
running). See [chapter 5](05-code-tour.md#frontend-the-react-ui).

### Using the interactive API docs

Open **http://localhost:8080/docs** in your browser.

1. Click **Authorize** (top right), enter `change-me-local-dev-key`, click Authorize.
2. Open **POST /v1/query** → **Try it out**.
3. Body: `{"question": "How many orders are there in each status?"}` → **Execute**.

### Using PowerShell

In Windows PowerShell 5.1, `curl` is an alias for a different command, so use `Invoke-RestMethod`:

```powershell
$headers = @{ "X-API-Key" = "change-me-local-dev-key" }
$body = @{ question = "What is the total revenue by product category, highest first?" } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post -Uri http://localhost:8080/v1/query -Headers $headers `
     -ContentType "application/json" -Body $body
$r.sql
$r.rows
```

Or use the real curl, `curl.exe`:

```powershell
curl.exe -s localhost:8080/v1/query -H "X-API-Key: change-me-local-dev-key" -H "Content-Type: application/json" `
  -d '{\"question\": \"Top 5 customers by revenue\"}'
```

macOS/Linux:

```bash
curl -s localhost:8080/v1/query \
  -H "X-API-Key: change-me-local-dev-key" -H "Content-Type: application/json" \
  -d '{"question": "Top 5 customers by revenue"}'
```

### Things to try

| Try this | What you'll see |
|---|---|
| `"How many customers do we have?"` | Simple success |
| `"Revenue by category"` | `tables_considered` includes `products`, the bridge table |
| `"What is the average employee salary?"` | `refused`: there's no employee data |
| `"Delete all cancelled orders"` | `refused`: write request blocked |
| `{"question": "...", "strategy": "retrieval_few_shot_plan"}` | Uses the plan-first strategy |
| No `X-API-Key` header | `401` |

### The other endpoints

```powershell
Invoke-RestMethod http://localhost:8080/health                       # no key needed
Invoke-RestMethod http://localhost:8080/ready                        # checks the DB connection
Invoke-RestMethod http://localhost:8080/v1/strategies -Headers $headers
Invoke-RestMethod http://localhost:8080/v1/schema -Headers $headers  # what the agent "sees"
Invoke-RestMethod -Method Post http://localhost:8080/v1/sql/validate -Headers $headers `
  -ContentType "application/json" -Body '{"sql": "DELETE FROM orders"}'   # guard only, runs nothing
```

| Method | Path | Key? | Purpose |
|---|---|---|---|
| POST | `/v1/query` | yes | Question → SQL → results |
| POST | `/v1/sql/validate` | yes | Run only the safety check on SQL you write |
| GET | `/v1/schema` | yes | Tables, columns, comments and categorical values the agent knows |
| POST | `/v1/schema/refresh` | yes | Re-read the database structure after it changed, without restarting |
| GET | `/v1/strategies` | yes | The 4 prompt strategies and which is the default |
| GET | `/health` | no | "Is the process alive?" |
| GET | `/ready` | no | "Can it reach the database?" |

---

## Step 3: Watch the logs

Every request produces several log lines in the terminal where the API runs. With
`LOG_FORMAT=text` (the `.env.example` default) they look like:

```
2026-12-25 10:00:01 INFO    [5be34873...] app.retriever: schema_retrieved {'tables': [...], 'join_path_tables': ['products']}
2026-12-25 10:00:01 INFO    [5be34873...] app.agent: agent_started {...}
2026-12-25 10:00:03 INFO    [5be34873...] app.audit: sql_executed {'sql': 'SELECT ...', 'row_count': 6, ...}
2026-12-25 10:00:03 INFO    [5be34873...] app.agent: agent_finished {'status': 'success', 'attempts': 1, ...}
2026-12-25 10:00:03 INFO    [5be34873...] app.access: request {'method': 'POST', 'status_code': 200, ...}
```

The value in `[...]` is the **request ID**. It's the same on every line for one request, and it's
also in the response (`request_id` field and `X-Request-ID` header).

---

## Step 4: Run the tests

Run these from the `api/` folder:

```powershell
cd api
pytest -q
```

You should see `98 passed, 7 skipped`. The 7 skipped are **integration tests** that need a
real database. To include them (with the database from Option A or B running):

```powershell
$env:TEST_DATABASE_URL = "postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics"
pytest -q
```

macOS/Linux: `TEST_DATABASE_URL=postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics pytest -q`

And the linter:

```powershell
ruff check .
```

More in [chapter 7](07-tests-and-benchmark.md).

---

## Settings reference

All settings live in [app/config.py](../../api/app/config.py) and can be set in `.env` or as
environment variables (upper-case names).

| Setting | Default | What it does |
|---|---|---|
| **Database** | | |
| `DATABASE_URL` | `postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics` | Where to connect. Always use the read-only user. |
| `DB_SCHEMA` | `public` | Which Postgres namespace to read tables from |
| `STATEMENT_TIMEOUT_MS` | `5000` | Cancel any query that runs longer than this |
| `MAX_ROWS` | `200` | Return at most this many rows (`truncated: true` if there were more) |
| **LLM** | | |
| `LLM_PROVIDER` | `anthropic` | `anthropic` or `openai` |
| `LLM_MODEL` | `claude-sonnet-5-5` | Model name for that provider |
| `LLM_TEMPERATURE` | unset | Randomness; set `0` for more repeatable benchmark runs |
| `LLM_MAX_TOKENS` | `1024` | Max length of the model's reply |
| `LLM_TIMEOUT_S` | `60` | Give up on the LLM after this many seconds |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | – | Read from environment variables by the provider library. Docker Compose sets them from `.env`; without Docker, use `--env-file` (step B3) |
| **Agent** | | |
| `PROMPT_STRATEGY` | `retrieval_few_shot` | Default strategy (see [chapter 5](05-code-tour.md#apppromptspy)) |
| `RETRIEVER` | `lexical` | `lexical` (BM25) or `faiss` (embeddings; needs `requirements-faiss.txt` and an OpenAI key) |
| `SCHEMA_TOP_K` | `4` | Max tables picked by scoring (before bridge tables are added) |
| `FEW_SHOT_K` | `3` | Number of examples put in the prompt |
| `MAX_REPAIR_ATTEMPTS` | `2` | Fix attempts after the first try, so at most 3 LLM calls per question |
| **Security** | | |
| `API_KEYS` | empty | Comma-separated accepted keys. **Empty disables auth** (local only!) |
| `RATE_LIMIT_PER_MINUTE` | `30` | Requests per minute per client |
| `MAX_QUESTION_CHARS` | `500` | Longer questions get `400` |
| `CORS_ORIGINS` | empty | Websites allowed to call the API from a browser |
| `ENABLE_DOCS` | `true` | Show `/docs`. Turn off in production |
| `ENABLE_UI` | `true` | Serve the React web page at `/` |
| **Logging** | | |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, ... |
| `LOG_FORMAT` | `json` | `json` (production) or `text` (easier to read) |
| `LOG_SQL` | `true` | Include SQL text in the audit log. Result rows are **never** logged |

Next: [4. Life of a request](04-life-of-a-request.md)
