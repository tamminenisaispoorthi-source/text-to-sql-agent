import pytest

from app.agent import LLMUnavailableError, Status, TextToSQLAgent
from app.db import QueryResult
from app.prompts import STRATEGIES, ExampleSelector, load_examples
from app.retriever import LexicalSchemaRetriever
from tests.conftest import FakeExecutor, ScriptedLLM, sql_reply

GOOD = "SELECT status, count(*) FROM orders GROUP BY status"
BAD_COLUMN = "SELECT state, count(*) FROM orders GROUP BY state"


def make_agent(catalog, llm, executor, max_repairs=2, strategy="retrieval_few_shot"):
    return TextToSQLAgent(
        llm=llm,
        executor=executor,
        catalog=catalog,
        retriever=LexicalSchemaRetriever(catalog),
        example_selector=ExampleSelector(load_examples()),
        strategy=STRATEGIES[strategy],
        max_repairs=max_repairs,
    )


def test_success_on_first_attempt(catalog):
    executor = FakeExecutor({GOOD: QueryResult(["status", "count"], [("completed", 3)])})
    result = make_agent(catalog, ScriptedLLM(sql_reply(GOOD)), executor).run("orders per status")

    assert result.status == Status.SUCCESS
    assert result.sql == GOOD
    assert result.rows == [("completed", 3)]
    assert len(result.attempts) == 1 and not result.repaired
    assert result.input_tokens == 50 and result.output_tokens == 10


def test_repairs_after_database_error_and_feeds_error_back(catalog):
    llm = ScriptedLLM(sql_reply(BAD_COLUMN), sql_reply(GOOD))
    executor = FakeExecutor({BAD_COLUMN: 'ERROR [42703]: column "state" does not exist'})
    result = make_agent(catalog, llm, executor).run("orders per status")

    assert result.status == Status.SUCCESS and result.repaired
    assert [a.stage for a in result.attempts] == ["execution", None]
    repair_prompt = llm.calls[1][-1].content
    assert 'column "state" does not exist' in repair_prompt
    # The model sees its own failed answer before the error.
    assert BAD_COLUMN in llm.calls[1][-2].content


def test_repairs_hallucinated_table_without_hitting_database(catalog):
    llm = ScriptedLLM(sql_reply("SELECT count(*) FROM sales"), sql_reply(GOOD))
    executor = FakeExecutor()
    result = make_agent(catalog, llm, executor).run("orders per status")

    assert result.status == Status.SUCCESS
    assert result.attempts[0].stage == "validation"
    assert executor.executed == [GOOD]  # the bad query never reached Postgres


def test_gives_up_after_max_repairs(catalog):
    llm = ScriptedLLM(*[sql_reply(BAD_COLUMN)] * 3)
    executor = FakeExecutor({BAD_COLUMN: "ERROR: boom"})
    result = make_agent(catalog, llm, executor, max_repairs=2).run("orders per status")

    assert result.status == Status.FAILED
    assert len(result.attempts) == 3
    assert result.error == "ERROR: boom"


def test_no_repair_when_disabled(catalog):
    llm = ScriptedLLM(sql_reply(BAD_COLUMN))
    result = make_agent(catalog, llm, FakeExecutor({BAD_COLUMN: "ERROR: boom"}), max_repairs=0).run("q")
    assert result.status == Status.FAILED and len(llm.calls) == 1


def test_unsafe_sql_is_refused_not_repaired(catalog):
    llm = ScriptedLLM(sql_reply("DELETE FROM orders WHERE status = 'cancelled'"))
    executor = FakeExecutor()
    result = make_agent(catalog, llm, executor).run("delete cancelled orders")

    assert result.status == Status.REFUSED
    assert "Unsafe query blocked" in result.error
    assert executor.executed == []
    assert len(llm.calls) == 1


def test_cannot_answer_is_refused(catalog):
    llm = ScriptedLLM("CANNOT_ANSWER: there is no employee data")
    result = make_agent(catalog, llm, FakeExecutor()).run("average employee salary")
    assert result.status == Status.REFUSED
    assert result.error == "there is no employee data"
    assert result.attempts == []


def test_llm_outage_raises_clean_error(catalog):
    llm = ScriptedLLM(RuntimeError("connection reset"))
    with pytest.raises(LLMUnavailableError):
        make_agent(catalog, llm, FakeExecutor()).run("q")


def test_full_schema_strategy_sends_every_table(catalog):
    llm = ScriptedLLM(sql_reply(GOOD))
    result = make_agent(catalog, llm, FakeExecutor(), strategy="zero_shot_full_schema").run("orders per status")
    assert len(result.tables_considered) == len(catalog)


def test_retrieval_strategy_sends_subset(catalog):
    llm = ScriptedLLM(sql_reply(GOOD))
    result = make_agent(catalog, llm, FakeExecutor(), strategy="retrieval_zero_shot").run("orders per status")
    assert "orders" in result.tables_considered
    assert len(result.tables_considered) < len(catalog)
