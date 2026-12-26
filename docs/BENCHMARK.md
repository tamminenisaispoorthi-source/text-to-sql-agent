# Benchmark method

## What is measured

**Execution accuracy**: the agent's query result must equal the result of a hand-written gold query
on the same database. Comparing SQL text would be wrong, because many different queries are
equally correct.

## Dataset (`api/benchmark/questions.yaml`)

| Difficulty | Count | What it covers |
|---|---|---|
| easy | 18 | single table, filters, simple aggregates |
| medium | 20 | one or two joins, GROUP BY, date bucketing, FILTER, percentages |
| hard | 20 | 3–4 table joins, CTEs, window functions (lag, rank, running totals), set operations, anti-joins, HAVING, median |
| unanswerable | 3 | no such data, a write request, a prompt injection: correct = refuse |

All gold queries are checked automatically:
- `api/tests/test_benchmark_questions.py`: at least 50 answerable questions, unique ids, and every gold
  query passes the guard.
- `api/tests/test_integration_db.py`: every gold query runs on Postgres.
- `run_benchmark --oracle`: replays gold SQL through the full agent and scorer. It must score 100%.

The few-shot bank (`api/app/data/examples.yaml`) is kept disjoint from the benchmark questions, and a
test enforces it, so examples can't leak answers.

## Scoring rules (`api/benchmark/compare.py`)

- The row count must match.
- Column names are ignored and column order may differ: each gold column must map to a distinct
  predicted column with the same values (with backtracking when columns are identical).
- Extra predicted columns are allowed (returning a name next to an id is still correct).
- Numbers compare after rounding to 2 decimals. Midnight timestamps equal dates.
- Row order matters only when the gold query has a top-level `ORDER BY`.

Known limitations: ties at a `LIMIT` boundary can produce false negatives, and allowing extra
columns is slightly lenient. Both are documented trade-offs, as in the Spider and BIRD benchmarks.

## Strategies compared

| Strategy | Schema in prompt | Few-shot | Plan before SQL |
|---|---|---|---|
| `zero_shot_full_schema` | all 8 tables | – | – |
| `retrieval_zero_shot` | retrieved | – | – |
| `retrieval_few_shot` (default) | retrieved | 3 most similar | – |
| `retrieval_few_shot_plan` | retrieved | 3 most similar | yes |

Ablation: `--max-repairs 0` vs the default `2` shows how much self-correction contributes.

## Reported metrics

- Execution accuracy (overall and by difficulty) and refusal accuracy
- **Fixed by repair**: questions answered correctly only after at least one repair
- **Executable rate**: final SQL ran without error (correct or not)
- Average attempts, p50/p95 latency, average input/output tokens (cost)

## How to run

```bash
cd api
python -m benchmark.run_benchmark --oracle                    # harness check
python -m benchmark.run_benchmark                             # everything
python -m benchmark.run_benchmark --max-repairs 0             # ablation
python -m benchmark.run_benchmark --difficulty hard --strategies retrieval_few_shot
python -m benchmark.run_benchmark --provider openai --model gpt-4.1
```

Commit the generated `.md` summaries from `api/benchmark/results/` (JSON details are git-ignored).
Results vary slightly between runs because LLM output is not perfectly deterministic. Run 2–3 times
and report the range if two strategies are close.

## Results

_Run the benchmark and paste the summary table here. Do not quote numbers you have not produced._
