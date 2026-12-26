# 11. Exercises, FAQ and troubleshooting

## Exercises

Reading builds familiarity; changing code builds understanding. Each exercise is small, uses what
earlier chapters taught, and has a way to check you got it right. Do them in order.

### Exercise 1: Play with the SQL guard (no LLM needed)

With the API running, open http://localhost:8080/docs → `POST /v1/sql/validate` and try:

```sql
SELECT count(*) FROM orders
SELECT * FROM orders; DELETE FROM orders
WITH x AS (DELETE FROM orders RETURNING *) SELECT * FROM x
SELECT pg_sleep(30)
SELECT * FROM sales
SELEC * FROM orders
```

For each, predict first: **valid**, **UnsafeSQLError** (refused) or **InvalidSQLError** (repaired)?
Then check. Find the line in [sql_guard.py](../../api/app/sql_guard.py) responsible for each result.

### Exercise 2: See the exact prompt for any question

Create a file `show_prompt.py` in the `api/` folder (don't commit it). The database must be running:

```python
import sys

from app.config import get_settings
from app.db import Database
from app.main import build_retriever
from app.prompts import ExampleSelector, build_messages, get_strategy, load_examples

question = sys.argv[1]
settings = get_settings()
db = Database(settings.database_url.get_secret_value())
catalog = db.load_catalog(settings.db_schema)
db.close()

retriever = build_retriever(settings, catalog)
print("BM25 scores:", [(name, round(score, 2)) for name, score in retriever.score(question)])
tables = retriever.retrieve(question)
print("Tables sent:", [t.name for t in tables])
examples = ExampleSelector(load_examples(), k=settings.few_shot_k).select(question)
for message in build_messages(get_strategy("retrieval_few_shot"), question, tables, examples):
    print(f"\n===== {message.type.upper()} =====\n{message.content}")
```

```powershell
python show_prompt.py "Which region has the most enterprise customers?"
python show_prompt.py "How many complaints were about billing?"
```

Questions to answer: Which tables scored highest, and why (look at the comments in
[01_schema.sql](../../db/init/01_schema.sql))? Were any bridge tables added? Which examples were
chosen?

### Exercise 3: Write a test for a hallucinated column

In [tests/test_agent.py](../../api/tests/test_agent.py), add a test where the fake LLM first writes
`SELECT region FROM orders` (no such column), the fake database raises
`'ERROR [42703]: column "region" does not exist'`, and the second reply is correct. Assert that the
result is `SUCCESS`, that `result.repaired` is true, and that the second LLM call's last message
contains the error. Use `test_repairs_after_database_error_and_feeds_error_back` as your model.

Run: `pytest -q -k region`

### Exercise 4: Add a glossary term

Users say "income" when they mean revenue. Add `income: [order_items, orders]` to
[glossary.yaml](../../api/app/data/glossary.yaml). Then add a test to
[tests/test_retriever.py](../../api/tests/test_retriever.py) that checks
`"income by category"` retrieves `order_items`. Does it pass **without** your glossary change?
(Check by temporarily removing the line.) Why or why not?

### Exercise 5: Block another function

`inet_server_addr()` reveals the database server's IP address. Add it to `FORBIDDEN_FUNCTIONS` in
[sql_guard.py](../../api/app/sql_guard.py) and add it to the parametrized list in
`test_blocks_dangerous_functions_and_system_catalogs`. Run `pytest -q tests/test_sql_guard.py`.

### Exercise 6: Add a benchmark question

Add a new medium question to [questions.yaml](../../api/benchmark/questions.yaml) with a unique `id` and
your own gold SQL. Test it in `psql` first. Then run:

```powershell
pytest -q tests/test_benchmark_questions.py           # passes the guard? unique id?
python -m benchmark.run_benchmark --oracle --ids <your-id>
```

The oracle must score 100% on it.

### Exercise 7: Trace one request through the logs

Send a question with your own request ID:

```powershell
Invoke-RestMethod -Method Post http://localhost:8080/v1/query `
  -Headers @{ "X-API-Key" = "change-me-local-dev-key"; "X-Request-ID" = "my-trace-001" } `
  -ContentType "application/json" -Body '{"question": "Average order value by channel"}'
```

Find every log line with `my-trace-001`. Map each line to a step in
[chapter 4](04-life-of-a-request.md). (With Docker: `docker compose logs api | Select-String my-trace-001`.)

### Exercise 8: Compare strategies on a few questions (uses API credits)

```powershell
python -m benchmark.run_benchmark --limit 10
```

Open the `.md` in `api/benchmark/results/`. Which strategy used the most input tokens and why? Open the
`.json` and find a question one strategy got wrong: what SQL did it write?

### Exercise 9: Explain it back

Without looking, explain out loud or on paper:
1. Why are unsafe queries refused but invalid ones repaired?
2. Why does the retriever add tables that didn't score well?
3. Name the five safety layers. Which one does not stop a `DELETE`?
4. Why does the benchmark compare results, not SQL text?
5. Why do tests not need an API key?

If you can answer all five, you understand the core of the project.

---

## FAQ

**Is this an "AI agent"?**
In a loose sense. It's a **fixed, bounded loop** (generate → check → run → repair, at most 3 LLM
calls), not an open-ended agent that picks its own tools. That's a deliberate choice for predictable
cost and easy testing. See [ARCHITECTURE.md §4.1](../ARCHITECTURE.md#41-a-bounded-loop-not-a-free-form-agent).

**Does the LLM see my data?**
It sees the **structure** (table/column names, comments) and the distinct values of low-variety
text columns like `status`. It never sees result rows, although a database error message shown to it during a
repair can quote a single value ([chapter 10](10-security.md#part-4-who-sees-your-data)). Personal-data columns (`email`, names, phone,
address) are never sampled.

**Why not just tell the LLM "only write SELECT"?**
The prompt does say that, but an LLM can make mistakes or be manipulated (prompt injection). Safety
must not depend on the model behaving, so the guard and the database enforce it.

**Why are results capped at 200 rows?**
To protect the API and the client from huge results. `truncated: true` tells you there were more.
Change it with `MAX_ROWS`.

**Can it modify data if I ask nicely?**
No. "Delete all cancelled orders" is one of the benchmark questions, and the correct behaviour is
refusal. Even if every application check failed, the `analyst_ro` user has no write permission.

**Why does the same question sometimes give slightly different SQL?**
LLMs aren't fully deterministic. Set `LLM_TEMPERATURE=0` for more consistency (if the model accepts
it). Different SQL can still return the same, correct result.

**What's the difference between `/health` and `/ready`?**
`/health` = "the process is running". `/ready` = "it can reach the database". Load balancers use
the first to restart crashed containers and the second to decide whether to send traffic.

**I changed the database. Do I need to restart?**
No: call `POST /v1/schema/refresh`. Also update the glossary and examples if names changed.

**Can I use a model other than Claude or GPT?**
Any model LangChain supports can be added in [llm.py](../../api/app/llm.py) as another
`if provider == ...` branch, plus a new value in `llm_provider`'s `Literal` in
[config.py](../../api/app/config.py).

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `python` not found, or the wrong version | Python not installed / not on PATH | Install Python 3.11+; on Windows try `py -3.12` |
| `Activate.ps1 cannot be loaded because running scripts is disabled` | PowerShell execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `ModuleNotFoundError: No module named 'fastapi'` (or `app`) | venv not activated, or not in the `api/` folder | Activate `.venv`; run Python commands from `api/` |
| `ImportError: cannot import name 'StrEnum'` / `'UTC'` | Python older than 3.11 | Use Python 3.11+ |
| API startup fails with `connection refused` / `could not connect to server` | Postgres not running, or wrong `DATABASE_URL` | `docker compose ps`; check host/port in `.env` |
| `password authentication failed for user "analyst_ro"` | Init scripts didn't run (old volume, or wrong DB name) | `docker compose down -v` then `up`; locally, make sure the DB is named `analytics` and `03_readonly_role.sql` ran |
| `role "analyst_ro" already exists` when loading scripts | Running the scripts twice | Drop and recreate the database, or skip the role script |
| Port 5432 or 8080 already in use | Another Postgres or app is running | Stop it, or change the port mapping in `docker-compose.yml` |
| `401 Missing or invalid API key` | Header missing or different from `API_KEYS` | Send `X-API-Key: change-me-local-dev-key` (or your value) |
| `503 The language model is unavailable` | LLM key missing/invalid, no credits, network issue. Without Docker: API started without `--env-file ../.env` | Check `ANTHROPIC_API_KEY`/`OPENAI_API_KEY` in `.env`; the API logs show the real error |
| `429 Rate limit exceeded` | More than `RATE_LIMIT_PER_MINUTE` requests | Wait (`Retry-After` header), or raise the limit locally |
| `422` with several failed attempts | The model couldn't fix its SQL | Read `attempts[*].error`; try another `strategy`; improve column comments |
| `curl` in PowerShell behaves strangely | `curl` is an alias for `Invoke-WebRequest` in Windows PowerShell 5.1 | Use `curl.exe` or `Invoke-RestMethod` |
| Integration tests show as `skipped` | `TEST_DATABASE_URL` not set | `$env:TEST_DATABASE_URL = "postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics"` |
| Changes to `db/init/*.sql` have no effect in Docker | Init scripts only run on an empty volume | `docker compose down -v`, then `docker compose up --build` |
| Oracle benchmark below 100% | A gold query or the scorer is wrong, or the data differs | Read the "Incorrect answers" table in the result `.md` |

Still stuck? Look at the API logs first. Find the request ID from the response and search the logs
for it. The `app.audit` line shows the SQL and the exact error.

---

Congratulations, you've finished the guide. Next, read [ARCHITECTURE.md](../ARCHITECTURE.md) and
[SECURITY.md](../SECURITY.md); they'll now read as a summary of things you already understand.
