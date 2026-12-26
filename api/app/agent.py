"""The Text-to-SQL agent: retrieve schema -> generate -> validate -> execute -> repair.

Control flow is a plain, bounded loop rather than a free-form tool-calling
agent. Every request makes at most 1 + max_repairs LLM calls, which keeps cost
and latency predictable, and each step is easy to log and test.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from app.db import QueryExecutionError, QueryExecutor
from app.prompts import (
    ExampleSelector,
    PromptStrategy,
    build_messages,
    build_repair_message,
    extract_cannot_answer,
    extract_sql,
    message_text,
)
from app.retriever import SchemaRetriever
from app.schema_catalog import SchemaCatalog
from app.sql_guard import InvalidSQLError, UnsafeSQLError, validate_sql

logger = logging.getLogger("app.agent")
audit = logging.getLogger("app.audit")


class Status(StrEnum):
    SUCCESS = "success"  # query ran and returned a result
    FAILED = "failed"  # out of repair attempts
    REFUSED = "refused"  # unsafe SQL or a question the schema cannot answer


class LLMUnavailableError(Exception):
    pass


@dataclass
class Attempt:
    sql: str
    error: str | None = None
    stage: str | None = None  # "validation" | "execution" | None when it succeeded
    llm_latency_ms: int = 0
    db_latency_ms: int = 0


@dataclass
class AgentResult:
    question: str
    strategy: str
    status: Status
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    truncated: bool = False
    tables_considered: list[str] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0

    @property
    def repaired(self) -> bool:
        return self.status == Status.SUCCESS and len(self.attempts) > 1


class TextToSQLAgent:
    def __init__(
        self,
        llm,
        executor: QueryExecutor,
        catalog: SchemaCatalog,
        retriever: SchemaRetriever,
        example_selector: ExampleSelector,
        strategy: PromptStrategy,
        max_repairs: int = 2,
        log_sql: bool = True,
    ):
        self.llm = llm
        self.executor = executor
        self.catalog = catalog
        self.retriever = retriever
        self.example_selector = example_selector
        self.strategy = strategy
        self.max_repairs = max_repairs
        self.log_sql = log_sql

    def run(self, question: str, strategy: PromptStrategy | None = None) -> AgentResult:
        strategy = strategy or self.strategy
        started = time.perf_counter()
        tables = self.retriever.retrieve(question) if strategy.use_retrieval else self.catalog.all()
        examples = self.example_selector.select(question) if strategy.use_few_shot else []
        messages: list[BaseMessage] = build_messages(strategy, question, tables, examples)

        result = AgentResult(
            question=question,
            strategy=strategy.name,
            status=Status.FAILED,
            tables_considered=[t.name for t in tables],
        )
        logger.info(
            "agent_started",
            extra={"strategy": strategy.name, "tables": result.tables_considered, "examples": len(examples)},
        )

        for attempt_no in range(1, self.max_repairs + 2):
            reply, llm_ms = self._call_llm(messages, result)
            text = message_text(reply.content)

            reason = extract_cannot_answer(text)
            if reason:
                result.status, result.error = Status.REFUSED, reason
                logger.info("agent_cannot_answer", extra={"reason": reason})
                break

            attempt = Attempt(sql=extract_sql(text), llm_latency_ms=llm_ms)
            result.attempts.append(attempt)

            try:
                sql = validate_sql(attempt.sql, allowed_tables=self.catalog.table_names)
            except UnsafeSQLError as e:
                # Never "repair" a policy violation: that would teach the loop to
                # launder a destructive request into something that runs.
                attempt.error, attempt.stage = str(e), "validation"
                result.status, result.error = Status.REFUSED, f"Unsafe query blocked: {e}"
                self._audit("blocked", attempt, attempt_no, strategy)
                break
            except InvalidSQLError as e:
                attempt.error, attempt.stage = str(e), "validation"
                self._audit("invalid", attempt, attempt_no, strategy)
                messages += [reply, build_repair_message(str(e), "validation")]
                continue

            db_started = time.perf_counter()
            try:
                query_result = self.executor.execute(sql)
            except QueryExecutionError as e:
                attempt.db_latency_ms = _ms_since(db_started)
                attempt.error, attempt.stage = str(e), "execution"
                self._audit("db_error", attempt, attempt_no, strategy)
                messages += [reply, build_repair_message(str(e), "execution")]
                continue

            attempt.db_latency_ms = _ms_since(db_started)
            result.status = Status.SUCCESS
            result.sql = sql
            result.columns = query_result.columns
            result.rows = query_result.rows
            result.truncated = query_result.truncated
            self._audit("executed", attempt, attempt_no, strategy, row_count=len(query_result.rows))
            break
        else:
            result.error = result.attempts[-1].error if result.attempts else "No SQL generated."

        result.latency_ms = _ms_since(started)
        logger.info(
            "agent_finished",
            extra={
                "status": str(result.status),
                "attempts": len(result.attempts),
                "repaired": result.repaired,
                "latency_ms": result.latency_ms,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            },
        )
        return result

    def _call_llm(self, messages: list[BaseMessage], result: AgentResult) -> tuple[AIMessage, int]:
        started = time.perf_counter()
        try:
            reply = self.llm.invoke(messages)
        except Exception as e:  # provider SDKs raise many exception types
            logger.exception("llm_call_failed")
            raise LLMUnavailableError("The language model is unavailable. Try again later.") from e
        usage = getattr(reply, "usage_metadata", None) or {}
        result.input_tokens += usage.get("input_tokens", 0)
        result.output_tokens += usage.get("output_tokens", 0)
        return reply, _ms_since(started)

    def _audit(self, event: str, attempt: Attempt, attempt_no: int, strategy: PromptStrategy, **extra) -> None:
        """One audit record per SQL statement the model produced. Rows are never logged."""
        record = {
            "event": event,
            "attempt": attempt_no,
            "strategy": strategy.name,
            "sql_sha256": hashlib.sha256(attempt.sql.encode()).hexdigest()[:16],
            "error": attempt.error,
            "llm_latency_ms": attempt.llm_latency_ms,
            "db_latency_ms": attempt.db_latency_ms,
            **extra,
        }
        if self.log_sql:
            record["sql"] = attempt.sql
        level = logging.WARNING if event == "blocked" else logging.INFO
        audit.log(level, f"sql_{event}", extra=record)


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
