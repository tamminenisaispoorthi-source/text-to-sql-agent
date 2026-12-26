"""Benchmark prompt strategies by execution accuracy.

Usage:
    python -m benchmark.run_benchmark                       # all strategies, all questions
    python -m benchmark.run_benchmark --strategies retrieval_few_shot --limit 10
    python -m benchmark.run_benchmark --max-repairs 0       # ablation: no self-correction
    python -m benchmark.run_benchmark --provider openai --model gpt-4.1

Writes a JSON file with every question's result and a Markdown summary to
benchmark/results/.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import yaml
from langchain_core.messages import AIMessage

from app.agent import LLMUnavailableError, Status, TextToSQLAgent
from app.config import get_settings
from app.db import Database
from app.llm import build_chat_model
from app.logging_config import configure_logging
from app.main import build_retriever
from app.prompts import CANNOT_ANSWER, STRATEGIES, ExampleSelector, get_strategy, load_examples
from benchmark.compare import is_ordered, results_match

HERE = Path(__file__).parent


def load_questions(path: Path = HERE / "questions.yaml") -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class OracleLLM:
    """Stands in for the model and answers with the gold SQL."""

    def __init__(self, questions: list[dict]):
        self.gold = {q["question"]: q["gold_sql"] for q in questions}

    def invoke(self, messages):
        question = messages[1].content.removeprefix("Question: ")
        sql = self.gold.get(question)
        return AIMessage(f"```sql\n{sql}\n```" if sql else f"{CANNOT_ANSWER}: not in schema")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--strategies", default=",".join(STRATEGIES), help="Comma-separated strategy names.")
    parser.add_argument("--ids", help="Comma-separated question ids to run.")
    parser.add_argument("--difficulty", help="Only run questions of this difficulty.")
    parser.add_argument("--limit", type=int, help="Run only the first N questions.")
    parser.add_argument("--max-repairs", type=int, help="Override MAX_REPAIR_ATTEMPTS.")
    parser.add_argument("--provider", choices=["anthropic", "openai"])
    parser.add_argument("--model")
    parser.add_argument("--workers", type=int, default=4, help="Questions run in parallel.")
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument(
        "--oracle",
        action="store_true",
        help="Replay gold SQL instead of calling an LLM. Sanity-checks the harness and scorer (expect 100%%).",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging("WARNING", "text")  # keep the console readable

    questions = load_questions()
    if args.ids:
        wanted = set(args.ids.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    if args.difficulty:
        questions = [q for q in questions if q["difficulty"] == args.difficulty]
    if args.limit:
        questions = questions[: args.limit]
    strategies = [get_strategy(s.strip()) for s in args.strategies.split(",")]
    max_repairs = settings.max_repair_attempts if args.max_repairs is None else args.max_repairs
    provider = "oracle" if args.oracle else (args.provider or settings.llm_provider)
    model = "gold-sql" if args.oracle else (args.model or settings.llm_model)

    db = Database(settings.database_url.get_secret_value(), settings.statement_timeout_ms, max_rows=10_000)
    try:
        catalog = db.load_catalog(settings.db_schema)
        gold = {q["id"]: db.execute(q["gold_sql"]).rows for q in questions if q["gold_sql"]}
        agent = TextToSQLAgent(
            llm=OracleLLM(questions) if args.oracle else build_chat_model(settings, model=model, provider=provider),
            executor=db,
            catalog=catalog,
            retriever=build_retriever(settings, catalog),
            example_selector=ExampleSelector(load_examples(), k=settings.few_shot_k),
            strategy=strategies[0],
            max_repairs=max_repairs,
            log_sql=False,
        )

        def evaluate(question: dict, strategy) -> dict:
            row = {"id": question["id"], "difficulty": question["difficulty"], "strategy": strategy.name}
            try:
                result = agent.run(question["question"], strategy)
            except LLMUnavailableError as e:
                return {**row, "status": "llm_error", "correct": False, "error": str(e.__cause__ or e)}
            if question["gold_sql"] is None:
                correct = result.status == Status.REFUSED
            else:
                correct = result.status == Status.SUCCESS and results_match(
                    gold[question["id"]], result.rows, ordered=is_ordered(question["gold_sql"])
                )
            return {
                **row,
                "status": str(result.status),
                "correct": correct,
                "attempts": len(result.attempts),
                "repaired": result.repaired,
                "latency_ms": result.latency_ms,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "tables_considered": result.tables_considered,
                "sql": result.sql or (result.attempts[-1].sql if result.attempts else None),
                "error": result.error,
                "attempt_log": [asdict(a) for a in result.attempts],
            }

        rows: list[dict] = []
        started = time.time()
        for strategy in strategies:
            print(f"Running {strategy.name} on {len(questions)} questions ...", flush=True)
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                rows += list(pool.map(lambda q, s=strategy: evaluate(q, s), questions))
    finally:
        db.close()

    summary = summarize(rows, strategies)
    meta = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "provider": provider,
        "model": model,
        "temperature": settings.llm_temperature,
        "retriever": settings.retriever,
        "max_repairs": max_repairs,
        "questions": len(questions),
        "wall_time_s": round(time.time() - started, 1),
    }
    report = render_markdown(meta, summary, rows)
    print("\n" + report)

    args.out.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d_%H%M%S}_{model.replace('/', '-')}_r{max_repairs}"
    (args.out / f"{stem}.json").write_text(json.dumps({"meta": meta, "summary": summary, "results": rows},
                                                      indent=2, default=str), encoding="utf-8")
    (args.out / f"{stem}.md").write_text(report, encoding="utf-8")
    print(f"Saved {args.out / stem}.json and .md")


def summarize(rows: list[dict], strategies) -> dict:
    summary = {}
    for strategy in strategies:
        rs = [r for r in rows if r["strategy"] == strategy.name]
        answerable = [r for r in rs if r["difficulty"] != "unanswerable"]
        latencies = [r["latency_ms"] for r in rs if "latency_ms" in r]
        by_difficulty = {}
        for level in ("easy", "medium", "hard", "unanswerable"):
            subset = [r for r in rs if r["difficulty"] == level]
            if subset:
                by_difficulty[level] = _pct(sum(r["correct"] for r in subset), len(subset))
        summary[strategy.name] = {
            "n": len(rs),
            "execution_accuracy": _pct(sum(r["correct"] for r in answerable), len(answerable)),
            "overall_accuracy": _pct(sum(r["correct"] for r in rs), len(rs)),
            "by_difficulty": by_difficulty,
            "first_try_correct": sum(r["correct"] and r.get("attempts") == 1 for r in answerable),
            "fixed_by_repair": sum(r["correct"] and r.get("repaired", False) for r in answerable),
            "executable_rate": _pct(sum(r["status"] == "success" for r in answerable), len(answerable)),
            "avg_attempts": round(statistics.mean(r.get("attempts", 0) for r in rs), 2) if rs else 0,
            "p50_latency_ms": int(statistics.median(latencies)) if latencies else None,
            "p95_latency_ms": int(_percentile(latencies, 95)) if latencies else None,
            "avg_input_tokens": int(statistics.mean(r.get("input_tokens", 0) for r in rs)) if rs else 0,
            "avg_output_tokens": int(statistics.mean(r.get("output_tokens", 0) for r in rs)) if rs else 0,
        }
    return summary


def render_markdown(meta: dict, summary: dict, rows: list[dict]) -> str:
    lines = [
        f"# Benchmark: {meta['model']} ({meta['provider']})",
        "",
        f"{meta['questions']} questions | retriever={meta['retriever']} | max_repairs={meta['max_repairs']} | "
        f"temperature={meta['temperature']} | {meta['timestamp']}",
        "",
        "| Strategy | Exec acc. | Easy | Medium | Hard | Refusals | Fixed by repair | Executable "
        "| Avg attempts | p50 ms | p95 ms | Avg in tok | Avg out tok |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, s in summary.items():
        d = s["by_difficulty"]
        lines.append(
            f"| {name} | **{s['execution_accuracy']}%** | {d.get('easy', '-')}% | {d.get('medium', '-')}% "
            f"| {d.get('hard', '-')}% | {d.get('unanswerable', '-')}% | {s['fixed_by_repair']} "
            f"| {s['executable_rate']}% | {s['avg_attempts']} | {s['p50_latency_ms']} | {s['p95_latency_ms']} "
            f"| {s['avg_input_tokens']} | {s['avg_output_tokens']} |"
        )
    failures = [r for r in rows if not r["correct"]]
    if failures:
        lines += ["", "## Incorrect answers", "", "| Strategy | Id | Status | Error |", "|---|---|---|---|"]
        for r in failures:
            error = (r.get("error") or "wrong result").replace("\n", " ").replace("|", "/")[:120]
            lines.append(f"| {r['strategy']} | {r['id']} | {r['status']} | {error} |")
    return "\n".join(lines) + "\n"


def _pct(num: int, den: int) -> float:
    return round(100 * num / den, 1) if den else 0.0


def _percentile(values: list[int], pct: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round(pct / 100 * (len(ordered) - 1))))
    return ordered[idx]


if __name__ == "__main__":
    main()
