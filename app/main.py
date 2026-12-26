"""FastAPI service exposing the Text-to-SQL agent."""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Security, status
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agent import LLMUnavailableError, Status, TextToSQLAgent
from app.config import Settings, get_settings
from app.logging_config import configure_logging, request_id_var
from app.prompts import STRATEGIES, ExampleSelector, get_strategy, load_examples
from app.retriever import FaissSchemaRetriever, LexicalSchemaRetriever, load_glossary
from app.schema_catalog import SchemaCatalog
from app.schemas import (
    ColumnOut,
    ErrorResponse,
    QueryRequest,
    QueryResponse,
    TableOut,
    ValidateRequest,
    ValidateResponse,
)
from app.security import SECURITY_HEADERS, APIKeyAuth, RateLimiter, api_key_header, enforce
from app.sql_guard import InvalidSQLError, UnsafeSQLError, validate_sql

logger = logging.getLogger("app.api")
access_logger = logging.getLogger("app.access")

MAX_BODY_BYTES = 16 * 1024
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

# The React UI's production build (see frontend/). Generated, not committed.
STATIC_DIR = Path(__file__).parent / "static"
# The UI loads only its own script and stylesheet and talks only to this API.
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


@dataclass
class Services:
    """Everything a request needs. Built once at startup; injectable in tests."""

    agent: TextToSQLAgent
    catalog: SchemaCatalog
    database: object | None = None  # app.db.Database in production


def build_retriever(settings: Settings, catalog: SchemaCatalog):
    if settings.retriever == "faiss":
        from app.llm import build_embeddings

        return FaissSchemaRetriever(catalog, build_embeddings(), top_k=settings.schema_top_k)
    return LexicalSchemaRetriever(catalog, top_k=settings.schema_top_k, glossary=load_glossary())


def build_services(settings: Settings) -> Services:
    from app.db import Database
    from app.llm import build_chat_model

    database = Database(settings.database_url.get_secret_value(), settings.statement_timeout_ms, settings.max_rows)
    catalog = database.load_catalog(settings.db_schema)
    logger.info("schema_loaded", extra={"tables": sorted(catalog.table_names)})
    agent = TextToSQLAgent(
        llm=build_chat_model(settings),
        executor=database,
        catalog=catalog,
        retriever=build_retriever(settings, catalog),
        example_selector=ExampleSelector(load_examples(), k=settings.few_shot_k),
        strategy=get_strategy(settings.prompt_strategy),
        max_repairs=settings.max_repair_attempts,
        log_sql=settings.log_sql,
    )
    return Services(agent=agent, catalog=catalog, database=database)


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.services is None:
            app.state.services = build_services(settings)
        if not app.state.auth.enabled:
            logger.warning("api_key_auth_disabled", extra={"hint": "set API_KEYS outside local development"})
        yield
        db = app.state.services.database
        if db is not None:
            db.close()

    app = FastAPI(
        title="Text-to-SQL Analytics Agent",
        version="1.0.0",
        description="Ask business questions in English; get read-only PostgreSQL and results.",
        lifespan=lifespan,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    app.state.settings = settings
    app.state.services = services
    app.state.auth = APIKeyAuth(settings.api_keys)
    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.refresh_lock = threading.Lock()

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["X-API-Key", "Content-Type", "X-Request-ID"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
                response = JSONResponse({"detail": "Request body too large.", "request_id": request_id}, 413)
            else:
                response = await call_next(request)
        except Exception:
            # Never leak stack traces or internals to the client.
            logger.exception("unhandled_error")
            response = JSONResponse({"detail": "Internal server error.", "request_id": request_id}, 500)
        response.headers["X-Request-ID"] = request_id
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        access_logger.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "client": getattr(request.state, "client", None),
            },
        )
        request_id_var.reset(token)
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(
            {"detail": exc.detail, "request_id": getattr(request.state, "request_id", "-")},
            status_code=exc.status_code,
            headers=exc.headers,
        )

    def authorized(request: Request, api_key: str | None = Security(api_key_header)) -> str:
        return enforce(request, api_key)

    def get_services(request: Request) -> Services:
        return request.app.state.services

    error_responses = {
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    }

    @app.get("/health", tags=["ops"])
    def health():
        """Liveness: the process is up. No auth so load balancers can call it."""
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"])
    def ready(svc: Services = Depends(get_services)):
        """Readiness: the database is reachable."""
        try:
            if svc.database is not None:
                svc.database.ping()
        except Exception:
            logger.exception("readiness_check_failed")
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unavailable.") from None
        return {"status": "ready", "tables": len(svc.catalog)}

    @app.post(
        "/v1/query",
        response_model=QueryResponse,
        responses={**error_responses, 422: {"model": QueryResponse, "description": "SQL could not be repaired."}},
        tags=["query"],
    )
    def query(
        body: QueryRequest,
        request: Request,
        _client: str = Depends(authorized),
        svc: Services = Depends(get_services),
    ):
        question = body.question.strip()
        if len(question) > settings.max_question_chars:
            raise HTTPException(400, f"Question must be at most {settings.max_question_chars} characters.")
        try:
            strategy = get_strategy(body.strategy) if body.strategy else None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

        try:
            result = svc.agent.run(question, strategy)
        except LLMUnavailableError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None

        payload = QueryResponse.from_result(result, request.state.request_id)
        code = {Status.SUCCESS: 200, Status.REFUSED: 400, Status.FAILED: 422}[result.status]
        return JSONResponse(jsonable_encoder(payload), status_code=code)

    @app.post("/v1/sql/validate", response_model=ValidateResponse, responses=error_responses, tags=["query"])
    def validate(body: ValidateRequest, _client: str = Depends(authorized), svc: Services = Depends(get_services)):
        """Run the SQL guard without executing anything. Useful for debugging."""
        try:
            return ValidateResponse(valid=True, sql=validate_sql(body.sql, svc.catalog.table_names))
        except (UnsafeSQLError, InvalidSQLError) as e:
            return ValidateResponse(valid=False, error=str(e), error_type=type(e).__name__)

    @app.get("/v1/schema", response_model=list[TableOut], responses=error_responses, tags=["schema"])
    def schema(_client: str = Depends(authorized), svc: Services = Depends(get_services)):
        return [
            TableOut(
                name=t.name,
                comment=t.comment,
                columns=[ColumnOut(name=c.name, data_type=c.data_type, comment=c.comment,
                                   sample_values=c.sample_values) for c in t.columns],
            )
            for t in svc.catalog.all()
        ]

    @app.post("/v1/schema/refresh", responses=error_responses, tags=["schema"])
    def refresh_schema(request: Request, _client: str = Depends(authorized), svc: Services = Depends(get_services)):
        """Re-introspect the database after a migration, without a restart."""
        if svc.database is None:
            raise HTTPException(400, "No database configured.")
        with request.app.state.refresh_lock:
            catalog = svc.database.load_catalog(settings.db_schema)
            svc.agent.catalog = catalog
            svc.agent.retriever = build_retriever(settings, catalog)
            svc.catalog = catalog
        logger.info("schema_refreshed", extra={"tables": sorted(catalog.table_names)})
        return {"tables": sorted(catalog.table_names)}

    @app.get("/v1/strategies", tags=["query"])
    def strategies(_client: str = Depends(authorized)):
        return [
            {"name": s.name, "description": s.description, "default": s.name == settings.prompt_strategy}
            for s in STRATEGIES.values()
        ]

    if settings.enable_ui:
        # The page itself is public; every API call it makes still needs the API key.
        app.mount("/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static")

        @app.get("/", include_in_schema=False)
        def ui():
            index = STATIC_DIR / "index.html"
            if not index.is_file():
                raise HTTPException(404, "UI not built. Run `npm install` and `npm run build` in frontend/.")
            return FileResponse(index, headers={"Content-Security-Policy": UI_CSP})

    return app

