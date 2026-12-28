"""API tests. Gemini is replaced with a fake that records what it was sent."""
import json
import sqlite3

import httpx
import pytest
from google.genai import errors
from fastapi.testclient import TestClient

import main
from shield import llm
from shield.limiter import RateLimiter
from shield.store import ConsentLog, SQLite, Turso

RAW = ["9999 4105 7058", "ABCPE1234F", "rahul@okaxis"]
MESSAGE = f"Suresh here, Aadhaar {RAW[0]}, PAN {RAW[1]}, UPI {RAW[2]}"
USER = "u_test_0001"


def fake_turso(path):
    """A Turso client whose HTTP calls are answered from a local SQLite file."""
    backing = SQLite(path)

    def handle(request):
        assert request.url.path == "/v2/pipeline"
        stmt = json.loads(request.content)["requests"][0]["stmt"]
        args = [int(a["value"]) if a["type"] == "integer" else a["value"] for a in stmt["args"]]
        rows, changed = backing.run(stmt["sql"], args)
        cells = [[{"type": "integer", "value": str(c)} if isinstance(c, int)
                  else {"type": "text", "value": c} for c in row] for row in rows]
        return httpx.Response(200, json={"results": [
            {"type": "ok", "response": {"type": "execute", "result": {
                "rows": cells, "affected_row_count": changed}}},
            {"type": "ok", "response": {"type": "close"}}]})

    db = Turso("libsql://example.test", "token")
    db.http = httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handle))
    return db


@pytest.fixture(params=["sqlite", "turso"])
def api(request, tmp_path, monkeypatch):
    path = str(tmp_path / "test.db")
    db = SQLite(path) if request.param == "sqlite" else fake_turso(path)
    sent = []
    monkeypatch.setattr(main, "consent_log", ConsentLog(db))
    monkeypatch.setattr(main, "limiter", RateLimiter(10))
    monkeypatch.setattr(main.llm, "ask_gemini", lambda text, purpose: sent.append(text) or "ok")
    client = TestClient(main.app)
    client.sent, client.path = sent, path
    return client


def send(api, **changes):
    return api.post("/chat", json={"message": MESSAGE, "purpose": "support", "consent": True,
                                   "user_id": USER, **changes})


def test_gemini_never_sees_raw_pii(api):
    body = send(api).json()
    assert body["counts"] == {"AADHAAR": 1, "PAN": 1, "UPI": 1}
    assert api.sent == [body["masked"]]
    assert not any(value in api.sent[0] for value in RAW)


def test_gate_blocks_unmasked_text(monkeypatch):
    monkeypatch.setattr(llm, "_client", lambda: pytest.fail("network was reached"))
    with pytest.raises(ValueError):
        llm.ask_gemini("call 9876543210", "support")


def test_database_holds_no_message_text(api):
    send(api)
    with open(api.path, "rb") as f:
        stored = f.read()
    for value in RAW + ["Suresh"]:
        assert value.encode() not in stored


def test_erasure_removes_only_that_user(api):
    send(api), send(api), send(api, user_id="u_someone_else")
    assert api.delete(f"/users/{USER}").json() == {
        "user_id": USER, "rows_deleted": 2, "rows_remaining": 0}
    assert api.delete(f"/users/{USER}").json()["rows_deleted"] == 0
    assert sqlite3.connect(api.path).execute("SELECT user_id FROM consent_log").fetchall() == [("u_someone_else",)]


def test_audit_totals_and_shortened_ids(api):
    send(api), send(api, message="hello")
    data = api.get("/audit/data").json()
    assert (data["calls"], data["users"]) == (2, 1)
    assert data["by_type"] == {"AADHAAR": 1, "PAN": 1, "UPI": 1}
    assert data["rows"][1]["counts"] == data["by_type"]
    assert USER not in json.dumps(data)


def test_consent_is_required(api):
    assert send(api, consent=False).status_code == 403
    assert api.sent == [] and api.get("/audit/data").json()["calls"] == 0


@pytest.mark.parametrize("changes", [
    {"message": ""}, {"message": "x" * 2001}, {"purpose": "marketing"},
    {"user_id": "short"}, {"user_id": "9876543210"},
])
def test_bad_input_is_rejected(api, changes):
    assert send(api, **changes).status_code == 422
    assert api.sent == []


def test_user_id_is_generated_when_missing(api):
    assert send(api, user_id=None).json()["user_id"].startswith("u_")


def test_rate_limit(api):
    assert [send(api).status_code for _ in range(11)] == [200] * 10 + [429]


def test_rate_limit_window_slides():
    now = [0.0]
    limiter = RateLimiter(2, 60, clock=lambda: now[0])
    assert [limiter.retry_after("ip") for _ in range(3)] == [0, 0, 61]
    assert limiter.retry_after("other") == 0
    now[0] = 60.5
    assert limiter.retry_after("ip") == 0


def test_gemini_failure_still_masks_and_logs(api, monkeypatch):
    def fail(text, purpose):
        raise RuntimeError("quota")
    monkeypatch.setattr(main.llm, "ask_gemini", fail)
    body = send(api).json()
    assert body["reply"] is None and body["error"]
    assert "[PAN_MASKED]" in body["masked"]
    assert api.get("/audit/data").json()["calls"] == 1


def test_pages_load(api):
    assert api.get("/").status_code == api.get("/audit").status_code == 200


def test_stream_sends_masked_result_then_reply(api):
    first, second = [json.loads(line) for line in send(api, stream=True).text.splitlines()]
    assert "[PAN_MASKED]" in first["masked"] and "reply" not in first
    assert second == {"reply": "ok", "error": None}


def api_error(code):
    return errors.APIError(code, {"error": {"message": "x", "status": "x"}})


@pytest.mark.parametrize("failure,attempts", [
    (httpx.ConnectError("down"), 2), (httpx.ReadTimeout("slow"), 2),
    (api_error(429), 2), (api_error(503), 2), (api_error(403), 1),
])
def test_retry_with_fallback_model(monkeypatch, failure, attempts):
    models = []

    def generate(model, text, purpose):
        models.append(model)
        if len(models) == 1:
            raise failure
        return "ok"

    monkeypatch.setattr(llm, "_generate", generate)
    if attempts == 1:
        with pytest.raises(errors.APIError):
            llm.ask_gemini("hello", "support")
    else:
        assert llm.ask_gemini("hello", "support") == "ok"
    assert models == [llm.MODEL, llm.FALLBACK_MODEL][:attempts]


@pytest.mark.parametrize("failure,words", [
    (httpx.ConnectError("down"), "internet connection"), (api_error(429), "quota"),
    (api_error(403), "GEMINI_API_KEY"), (KeyError("GEMINI_API_KEY"), "GEMINI_API_KEY"),
    (RuntimeError("empty"), "not responding"),
])
def test_error_names_the_cause(failure, words):
    assert words in llm.explain(failure)


def test_mask_endpoint_needs_no_model_and_stores_nothing(api):
    body = api.post("/mask", json={"message": MESSAGE}).json()
    assert body["counts"] == {"AADHAAR": 1, "PAN": 1, "UPI": 1}
    assert not any(value in body["masked"] for value in RAW)
    assert api.sent == [] and api.get("/audit/data").json()["calls"] == 0
