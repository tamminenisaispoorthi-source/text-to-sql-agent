from collections import Counter

from app.sql_guard import validate_sql
from benchmark.run_benchmark import load_questions

TABLES = {"regions", "customers", "categories", "products", "orders", "order_items", "payments", "support_tickets"}


def test_at_least_fifty_answerable_questions():
    questions = load_questions()
    assert sum(q["gold_sql"] is not None for q in questions) >= 50


def test_ids_unique_and_difficulties_valid():
    questions = load_questions()
    ids = Counter(q["id"] for q in questions)
    assert all(count == 1 for count in ids.values())
    assert {q["difficulty"] for q in questions} <= {"easy", "medium", "hard", "unanswerable"}


def test_every_gold_query_passes_the_guard():
    for q in load_questions():
        if q["gold_sql"]:
            validate_sql(q["gold_sql"], TABLES)
