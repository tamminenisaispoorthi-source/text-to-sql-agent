import pytest

from app.prompts import (
    STRATEGIES,
    Example,
    ExampleSelector,
    build_messages,
    extract_cannot_answer,
    extract_sql,
    get_strategy,
    load_examples,
    message_text,
)


def test_extract_sql_from_fenced_block():
    assert extract_sql("Sure!\n```sql\nSELECT 1\n```\nDone.") == "SELECT 1"


def test_extract_sql_takes_last_block_after_plan():
    text = "<plan>join orders</plan>\n```sql\nSELECT 1\n```\nCorrected:\n```sql\nSELECT 2\n```"
    assert extract_sql(text) == "SELECT 2"


def test_extract_sql_without_fence():
    assert extract_sql("The answer is:\nSELECT count(*) FROM orders") == "SELECT count(*) FROM orders"


def test_extract_cannot_answer():
    assert extract_cannot_answer("CANNOT_ANSWER: no salary data") == "no salary data"
    assert extract_cannot_answer("```sql\nSELECT 1\n```") is None


def test_message_text_handles_content_blocks():
    assert message_text([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "ab"


def test_unknown_strategy_raises():
    with pytest.raises(ValueError, match="Unknown prompt strategy"):
        get_strategy("magic")


def test_build_messages_by_strategy(catalog):
    tables = catalog.get(["orders"])
    examples = [Example("How many orders?", "SELECT count(*) FROM orders")]

    zero = build_messages(STRATEGIES["retrieval_zero_shot"], "q?", tables, examples)
    few = build_messages(STRATEGIES["retrieval_few_shot"], "q?", tables, examples)
    plan = build_messages(STRATEGIES["retrieval_few_shot_plan"], "q?", tables, examples)

    assert "CREATE TABLE orders" in zero[0].content
    assert "CREATE TABLE customers" not in zero[0].content
    assert "Examples of good answers" not in zero[0].content
    assert "Examples of good answers" in few[0].content
    assert "<plan>" in plan[0].content
    assert zero[1].content == "Question: q?"


def test_example_selector_prefers_similar_questions():
    selector = ExampleSelector(
        [Example("weekly billing tickets", "s1"), Example("most expensive products", "s2")], k=1
    )
    assert selector.select("which products are most expensive")[0].sql == "s2"


def test_example_bank_does_not_leak_benchmark_questions():
    from benchmark.run_benchmark import load_questions

    bank = {e.question.lower().strip() for e in load_examples()}
    bench = {q["question"].lower().strip() for q in load_questions()}
    assert not bank & bench
