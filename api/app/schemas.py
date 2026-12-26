from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.agent import AgentResult


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000, examples=["Total revenue by category in 2025"])
    strategy: str | None = Field(None, description="Override the default prompt strategy.")


class AttemptOut(BaseModel):
    sql: str
    error: str | None
    stage: str | None
    llm_latency_ms: int
    db_latency_ms: int


class Usage(BaseModel):
    input_tokens: int
    output_tokens: int


class QueryResponse(BaseModel):
    request_id: str
    status: str
    question: str
    strategy: str
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    tables_considered: list[str]
    attempts: list[AttemptOut]
    error: str | None
    usage: Usage
    latency_ms: int

    @classmethod
    def from_result(cls, result: AgentResult, request_id: str) -> QueryResponse:
        return cls(
            request_id=request_id,
            status=str(result.status),
            question=result.question,
            strategy=result.strategy,
            sql=result.sql,
            columns=result.columns,
            rows=[list(r) for r in result.rows],
            row_count=len(result.rows),
            truncated=result.truncated,
            tables_considered=result.tables_considered,
            attempts=[AttemptOut(**a.__dict__) for a in result.attempts],
            error=result.error,
            usage=Usage(input_tokens=result.input_tokens, output_tokens=result.output_tokens),
            latency_ms=result.latency_ms,
        )


class ValidateRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)


class ValidateResponse(BaseModel):
    valid: bool
    sql: str | None = None
    error: str | None = None
    error_type: str | None = None


class ColumnOut(BaseModel):
    name: str
    data_type: str
    comment: str | None
    sample_values: list[str]


class TableOut(BaseModel):
    name: str
    comment: str | None
    columns: list[ColumnOut]


class ErrorResponse(BaseModel):
    detail: str
    request_id: str
