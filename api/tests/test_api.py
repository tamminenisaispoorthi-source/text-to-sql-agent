import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.agent import TextToSQLAgent
from app.config import Settings
from app.db import QueryResult
from app.main import Services, create_app
from app.prompts import STRATEGIES, ExampleSelector, load_examples
from app.retriever import LexicalSchemaRetriever
from tests.conftest import FakeExecutor, ScriptedLLM, sql_reply

KEY = "test-key-123"
GOOD = "SELECT status, count(*) AS n FROM orders GROUP BY status"


def make_client(catalog, *replies, executor=None, **settings_overrides):
    llm = ScriptedLLM(*replies)
    agent = TextToSQLAgent(
        llm=llm,
        executor=executor or FakeExecutor({GOOD: QueryResult(["status", "n"], [("completed", 7)])}),
        catalog=catalog,
        retriever=LexicalSchemaRetriever(catalog),
        example_selector=ExampleSelector(load_examples()),
        strategy=STRATEGIES["retrieval_few_shot"],
    )
    settings = Settings(api_keys=KEY, log_format="json", **settings_overrides)
    app = create_app(settings, Services(agent=agent, catalog=catalog))
    return TestClient(app), llm


def ask(client, question="orders per status", key=KEY, **extra):
    headers = {"X-API-Key": key} if key else {}
    return client.post("/v1/query", json={"question": question, **extra}, headers=headers)


def test_query_success(catalog):
    client, _ = make_client(catalog, sql_reply(GOOD))
    with client:
        r = ask(client)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "success"
    assert body["sql"] == GOOD
    assert body["rows"] == [["completed", 7]]
    assert body["usage"] == {"input_tokens": 50, "output_tokens": 10}
    assert body["request_id"] == r.headers["X-Request-ID"]


@pytest.mark.parametrize("key", [None, "wrong-key"])
def test_rejects_missing_or_wrong_api_key(catalog, key):
    client, llm = make_client(catalog)
    with client:
        r = ask(client, key=key)
    assert r.status_code == 401
    assert llm.calls == []


def test_health_needs_no_auth(catalog):
    client, _ = make_client(catalog)
    with client:
        assert client.get("/health").json() == {"status": "ok"}


def test_unsafe_sql_returns_400(catalog):
    client, _ = make_client(catalog, sql_reply("DROP TABLE orders"))
    with client:
        r = ask(client, "drop the orders table")
    assert r.status_code == 400
    assert r.json()["status"] == "refused"


def test_unrepairable_sql_returns_422_with_attempts(catalog):
    bad = "SELECT nope FROM orders"
    client, _ = make_client(catalog, *[sql_reply(bad)] * 3, executor=FakeExecutor({bad: "ERROR: no column"}))
    with client:
        r = ask(client)
    assert r.status_code == 422
    assert len(r.json()["attempts"]) == 3


def test_llm_outage_returns_503(catalog):
    client, _ = make_client(catalog, RuntimeError("provider down"))
    with client:
        r = ask(client)
    assert r.status_code == 503
    assert "provider down" not in r.text  # internals are not leaked


def test_question_length_limit(catalog):
    client, llm = make_client(catalog, max_question_chars=20)
    with client:
        r = ask(client, "x" * 50)
    assert r.status_code == 400
    assert llm.calls == []


def test_oversized_body_rejected(catalog):
    client, _ = make_client(catalog)
    with client:
        r = client.post("/v1/query", content=b"{" + b" " * 20000 + b"}", headers={"X-API-Key": KEY,
                                                                              "Content-Type": "application/json"})
    assert r.status_code == 413


def test_unknown_strategy_returns_400(catalog):
    client, _ = make_client(catalog)
    with client:
        r = ask(client, strategy="nope")
    assert r.status_code == 400


def test_rate_limit(catalog):
    client, _ = make_client(catalog, *[sql_reply(GOOD)] * 2, rate_limit_per_minute=2)
    with client:
        codes = [ask(client).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_security_headers_and_request_id_passthrough(catalog):
    client, _ = make_client(catalog)
    with client:
        r = client.get("/health", headers={"X-Request-ID": "trace-abc"})
    assert r.headers["X-Request-ID"] == "trace-abc"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"


def test_malicious_request_id_is_replaced(catalog):
    client, _ = make_client(catalog)
    with client:
        r = client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})
    assert r.headers["X-Request-ID"] != "bad id\nwith newline"


def test_validate_endpoint(catalog):
    client, _ = make_client(catalog)
    with client:
        ok = client.post("/v1/sql/validate", json={"sql": "SELECT 1 FROM orders"}, headers={"X-API-Key": KEY})
        bad = client.post("/v1/sql/validate", json={"sql": "DELETE FROM orders"}, headers={"X-API-Key": KEY})
    assert ok.json()["valid"] is True
    assert bad.json() == {"valid": False, "sql": None, "error": "Only SELECT queries are allowed, got DELETE.",
                          "error_type": "UnsafeSQLError"}


def test_schema_endpoint(catalog):
    client, _ = make_client(catalog)
    with client:
        r = client.get("/v1/schema", headers={"X-API-Key": KEY})
    assert {t["name"] for t in r.json()} == catalog.table_names


def test_logs_are_json_with_request_id_and_never_contain_api_key_or_rows(catalog, capsys):
    client, _ = make_client(catalog, sql_reply(GOOD))
    with client:
        r = ask(client)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    request_id = r.headers["X-Request-ID"]

    audit = [entry for entry in lines if entry["logger"] == "app.audit"]
    assert audit and audit[0]["sql"] == GOOD and audit[0]["row_count"] == 1
    assert all(entry["request_id"] == request_id for entry in lines if entry["logger"].startswith("app."))
    raw = json.dumps(lines)
    assert KEY not in raw
    assert '["completed", 7]' not in raw  # result rows (possibly PII) are never logged


@pytest.fixture(autouse=True)
def _reset_logging():
    yield
    logging.getLogger().handlers.clear()


def _fake_ui_build(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!DOCTYPE html><div id=root></div>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log('ui')", encoding="utf-8")
    monkeypatch.setattr("app.main.STATIC_DIR", tmp_path)


def test_ui_is_served_without_auth_and_with_strict_csp(catalog, tmp_path, monkeypatch):
    _fake_ui_build(tmp_path, monkeypatch)
    client, _ = make_client(catalog)
    with client:
        page = client.get("/")
        asset = client.get("/static/assets/app.js")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]
    assert page.headers["X-Frame-Options"] == "DENY"
    assert asset.status_code == 200


def test_ui_not_built_gives_helpful_404(catalog, tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.STATIC_DIR", tmp_path / "missing")
    client, _ = make_client(catalog)
    with client:
        r = client.get("/")
    assert r.status_code == 404
    assert "npm run build" in r.json()["detail"]


def test_ui_can_be_disabled(catalog, tmp_path, monkeypatch):
    _fake_ui_build(tmp_path, monkeypatch)
    client, _ = make_client(catalog, enable_ui=False)
    with client:
        assert client.get("/").status_code == 404
        assert client.get("/static/assets/app.js").status_code == 404
