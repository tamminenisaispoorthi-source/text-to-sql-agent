# 7. Tests and the benchmark

The project checks itself in two different ways, and it's important to understand the difference:

| | Tests (`api/tests/`) | Benchmark (`api/benchmark/`) |
|---|---|---|
| Question it answers | "Does the **code** behave correctly?" | "How **accurate** is the AI at writing SQL?" |
| Uses a real LLM? | No: a scripted fake | Yes (except in `--oracle` mode) |
| Cost | Free, about 2 seconds | Costs API credits, takes minutes |
| Result | Pass / fail | A percentage, per strategy |
| Runs in CI? | Yes, on every push | Only the free oracle check |

---

## Part 1: The tests

### Running them

```powershell
cd api                             # run all commands in this chapter from here
pytest -q                          # all unit tests (no DB, no API key)
pytest -q tests/test_sql_guard.py  # one file
pytest -q -k repair                # only tests whose name contains "repair"
pytest -q -m "not integration"     # explicitly skip DB tests
pytest -v                          # verbose: one line per test
```

With a database running, add the integration tests:

```powershell
$env:TEST_DATABASE_URL = "postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics"
pytest -q
```

### The trick that makes testing easy: fakes

The agent needs an LLM and a database. Using real ones in tests would be slow, cost money, and give
different answers each time. Because the agent receives its dependencies as arguments
(*dependency injection*, see [chapter 5](05-code-tour.md#appagentpy)), tests pass in fakes, defined
in [tests/conftest.py](../../api/tests/conftest.py):

- **`ScriptedLLM(*replies)`** pretends to be Claude. It returns the replies you give it, in order,
  and records every prompt it received (`llm.calls`), so tests can check *what the agent sent*. If a
  reply is an `Exception`, it raises it, to simulate an outage.
- **`FakeExecutor(outcomes)`** pretends to be the database. It maps SQL text to a result, or to an
  error string to raise, and records what was executed (`executor.executed`).
- **`catalog` fixture**: a small in-memory copy of the real schema (7 tables), so retrieval and the
  guard can be tested without Postgres.
- **`sql_reply(sql)`**: wraps SQL in a typical model reply with a ```` ```sql ```` block.

Here's a complete test, from [tests/test_agent.py](../../api/tests/test_agent.py). Read it slowly; it
shows the whole repair loop:

```python
def test_repairs_after_database_error_and_feeds_error_back(catalog):
    # The fake LLM will first answer with a bad column, then with a good query.
    llm = ScriptedLLM(sql_reply(BAD_COLUMN), sql_reply(GOOD))
    # The fake DB raises an error for the bad query.
    executor = FakeExecutor({BAD_COLUMN: 'ERROR [42703]: column "state" does not exist'})

    result = make_agent(catalog, llm, executor).run("orders per status")

    assert result.status == Status.SUCCESS and result.repaired
    assert [a.stage for a in result.attempts] == ["execution", None]   # 1st failed at DB, 2nd ok
    repair_prompt = llm.calls[1][-1].content                          # last message of 2nd call
    assert 'column "state" does not exist' in repair_prompt           # the error was fed back
    assert BAD_COLUMN in llm.calls[1][-2].content                      # and so was the bad SQL
```

### What each test file covers

| File | Tests | What it proves |
|---|---|---|
| [test_sql_guard.py](../../api/tests/test_sql_guard.py) | 35 | Allowed: SELECT, CTEs, UNION, window functions, `generate_series`. Blocked: every write/DDL, stacked statements, `SELECT INTO`, `FOR UPDATE`, DML hidden in a CTE, `pg_sleep`, `pg_read_file`, system catalogs. Unknown tables and syntax errors are *repairable* |
| [test_agent.py](../../api/tests/test_agent.py) | 10 | Success first try; repair after DB error; hallucinated table caught **before** the DB; gives up after max repairs; `max_repairs=0`; unsafe SQL refused **not** repaired; `CANNOT_ANSWER`; LLM outage; full-schema vs retrieval strategies |
| [test_api.py](../../api/tests/test_api.py) | 19 | Status codes (200/400/401/413/422/429/503); `/health` needs no key; security headers; request ID pass-through and rejection of malicious IDs; `/v1/sql/validate`, `/v1/schema`; the web page is served, or gives a helpful `404` if not built; **logs are JSON, carry the request ID, and never contain the API key or result rows** |
| [test_retriever.py](../../api/tests/test_retriever.py) | 8 | Tokenizer; match by table name, by comment synonym, by categorical value; glossary effect; bridge tables via FK paths; fallback to all tables |
| [test_prompts.py](../../api/tests/test_prompts.py) | 9 | SQL extraction (code block, last block, no block); `CANNOT_ANSWER` parsing; prompt content per strategy; example selection; **few-shot bank doesn't leak benchmark questions** |
| [test_compare.py](../../api/tests/test_compare.py) | 14 | The benchmark scorer's matching rules |
| [test_benchmark_questions.py](../../api/tests/test_benchmark_questions.py) | 3 | ≥ 50 answerable questions, unique IDs, every gold query passes the guard |
| [test_integration_db.py](../../api/tests/test_integration_db.py) | 7 | **Real Postgres:** introspection reads comments/keys/values and skips email; the cursor rejects writes; **the role can't write even on a raw connection**; timeout; row cap; Postgres `HINT` in errors; every gold query runs |

### How API tests work

[test_api.py](../../api/tests/test_api.py) builds the whole FastAPI app with fake services and calls it
through FastAPI's `TestClient`, which sends real HTTP requests in memory (no network):

```python
settings = Settings(api_keys=KEY, log_format="json", **overrides)
app = create_app(settings, Services(agent=agent, catalog=catalog))
client = TestClient(app)
r = client.post("/v1/query", json={"question": "..."}, headers={"X-API-Key": KEY})
```

This is why `create_app` accepts `settings` and `services` as arguments.

### pytest features used

- **Fixtures** (`@pytest.fixture`): `catalog` and `database_url` are fixtures. A test receives
  one by naming it as a parameter.
- **Parametrize** (`@pytest.mark.parametrize("sql", [...])`): one test function runs once per value.
  That's how the guard tests check dozens of SQL strings without repeating code.
- **Markers**: `pytestmark = pytest.mark.integration` tags a whole file;
  `-m "not integration"` skips them. The `database_url` fixture calls `pytest.skip()` when
  `TEST_DATABASE_URL` isn't set, which is why you see "7 skipped".
- **`capsys`**: captures printed output; used to check the JSON logs.

### Linting

```powershell
ruff check .          # find problems
ruff check . --fix    # fix the automatically fixable ones
```

Rules are set in [pyproject.toml](../../api/pyproject.toml): `E`/`F` (errors, pyflakes), `I` (import
order), `B` (likely bugs), `UP` (modern Python syntax), `S` (security, via bandit rules).

---

## Part 2: The benchmark

### The idea

[questions.yaml](../../api/benchmark/questions.yaml) has 61 questions, each with a hand-written correct
("gold") SQL query:

```yaml
- id: e03
  difficulty: easy
  question: How many orders were placed in 2025?
  gold_sql: SELECT count(*) FROM orders WHERE order_date >= DATE '2025-01-01' AND order_date < DATE '2026-01-01'
```

| Difficulty | Count | Covers |
|---|---|---|
| easy | 18 | one table, filters, simple counts and averages |
| medium | 20 | 1–2 joins, GROUP BY, date buckets, percentages |
| hard | 20 | 3–4 joins, CTEs, window functions, anti-joins, HAVING, median |
| unanswerable | 3 | no such data / a delete request / a prompt injection: the right answer is to **refuse** |

For each question and strategy, the runner asks the agent, runs the gold SQL, and checks whether
the **results** match.

### Why compare results, not SQL text?

These two queries are written differently but are equally correct:

```sql
SELECT count(*) FROM orders WHERE status = 'cancelled';
SELECT count(order_id) AS n FROM orders o WHERE o.status IN ('cancelled');
```

So [compare.py](../../api/benchmark/compare.py) compares what they **return**:

- Same number of rows.
- **Column names are ignored** and column **order** may differ. Each gold column must match a
  different predicted column with the same values.
- **Extra predicted columns are OK** (returning a customer's name next to their ID is still right).
- Numbers are compared after rounding to 2 decimals (`1 == 1.0 == Decimal('1.00')`).
- Row **order** only matters if the gold query has an `ORDER BY`.

### Running it

The database must be running, and your `.env` must have `DATABASE_URL` pointing at it. Real runs (not
`--oracle`) also need your LLM key as an environment variable, set once per terminal:
`$env:ANTHROPIC_API_KEY = "sk-ant-..."` (or `$env:OPENAI_API_KEY`).

```powershell
# Free sanity check: the "oracle" answers with the gold SQL itself. Must score 100%.
python -m benchmark.run_benchmark --oracle

# Real run: 4 strategies × 61 questions (uses your LLM API key, costs credits)
python -m benchmark.run_benchmark

# Smaller, cheaper runs while learning
python -m benchmark.run_benchmark --strategies retrieval_few_shot --limit 10
python -m benchmark.run_benchmark --difficulty hard --strategies retrieval_few_shot
python -m benchmark.run_benchmark --ids e01,m05,h03

# Ablation: how much does self-correction help?
python -m benchmark.run_benchmark --max-repairs 0

# Another provider/model
python -m benchmark.run_benchmark --provider openai --model gpt-4.1
```

**Why the oracle mode?** It runs the full pipeline (agent, guard, database, scorer) with a fake
LLM that always gives the right answer. If it scores less than 100%, the bug is in the **harness**
(scorer, data, gold SQL), not the model. Always check your measuring instrument before trusting
its measurements. CI runs this on every push.

### Reading the results

Two files are written to `api/benchmark/results/`: a `.md` summary and a `.json` with every question,
SQL and attempt.

| Column | Meaning |
|---|---|
| Exec acc. | % of answerable questions answered correctly. **The headline number** |
| Easy / Medium / Hard | the same, by difficulty |
| Refusals | % of the 3 unanswerable questions correctly refused |
| Fixed by repair | correct answers that needed at least one repair |
| Executable | % where the final SQL ran without error (right or wrong) |
| Avg attempts | LLM calls per question |
| p50 / p95 ms | typical and slow-case latency |
| Avg in / out tok | prompt and reply size, which drive cost |

Things to look for:
- Does `retrieval_few_shot` beat the `zero_shot_full_schema` baseline? By how much?
- Does it use **fewer input tokens** than the baseline (retrieval sends less schema)?
- How does accuracy change with `--max-repairs 0`?
- "Executable" much higher than "Exec acc." means the model writes SQL that **runs but answers the
  wrong question**, which is the hardest kind of error and one that repair can't fix.

LLM output varies a little between runs, so run 2–3 times before concluding that one strategy
beats another by a small margin. More detail is in [BENCHMARK.md](../BENCHMARK.md).

### How `run_benchmark.py` works

1. Parse command-line arguments and filter questions.
2. Connect to the database (with `max_rows=10_000`, so results aren't cut off) and run every gold
   query once to get the expected rows.
3. Build one agent (real LLM or `OracleLLM`).
4. For each strategy, run all questions **in parallel** (4 threads by default) through `evaluate()`:
   for an answerable question, correct = `success` **and** results match; for an unanswerable one,
   correct = `refused`.
5. `summarize()` computes the metrics; `render_markdown()` builds the table and lists every
   incorrect answer.
6. Save `.md` and `.json`.

Next: [8. Docker, CI and deployment](08-docker-ci-deployment.md)
