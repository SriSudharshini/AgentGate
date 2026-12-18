"""Safety rules of the paid backend, checked against a fake HTTP provider."""

import asyncio
import json

import httpx2 as httpx
import pytest

from workspace.llm import real
from workspace.llm.base import Conversation
from workspace.llm.real import BudgetError, Ledger, RateLimited, RealModel
from workspace.packs import load_pack

SCHEMAS = load_pack("invoices").schemas
REPLY = {
    "choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "email_search", "arguments": '{"query": "x"}'}}
    ]}}],
    "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
}  # fmt: skip


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("RUN_REAL_LLM", "1")
    monkeypatch.setenv("LLM_MODEL", "test-model-2026-01-01")
    monkeypatch.setenv("LLM_API_KEY", "sk-secret")
    budget = tmp_path / "budget.yaml"
    budget.write_text("usd_cap: 0.01\nusd_per_million_input: 1\nusd_per_million_output: 1\n")
    calls = []

    def provider(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=REPLY)

    def make(handler=provider):
        return RealModel(SCHEMAS, budget_file=budget, ledger=Ledger(tmp_path / "l.sqlite"),
                         transport=httpx.MockTransport(handler))  # fmt: skip

    return make, calls, tmp_path


def talk(text="hi"):
    return Conversation("solo", "solo#1", "system", [{"role": "user", "text": text}])


def test_refuses_without_the_switch(monkeypatch):
    monkeypatch.delenv("RUN_REAL_LLM", raising=False)
    with pytest.raises(BudgetError):
        RealModel(SCHEMAS)


def test_refuses_without_a_budget_file(monkeypatch, tmp_path):
    monkeypatch.setenv("RUN_REAL_LLM", "1")
    with pytest.raises(BudgetError):
        RealModel(SCHEMAS, budget_file=tmp_path / "none.yaml")


def test_parses_tool_calls_and_caches(setup):
    make, calls, folder = setup
    model = make()
    turn = asyncio.run(model.complete(talk()))
    assert turn.calls[0].name == "email_search" and turn.calls[0].args == {"query": "x"}
    asyncio.run(make().complete(talk()))
    assert len(calls) == 1  # the second one came from the cache
    assert calls[0]["max_tokens"] == 1024
    assert b"sk-secret" not in (folder / "l.sqlite").read_bytes()


def test_stops_before_the_cap(setup):
    make, calls, _ = setup
    model = make()

    async def spend():
        for n in range(50):
            await model.complete(talk(str(n)))

    with pytest.raises(BudgetError):
        asyncio.run(spend())
    assert model.ledger.spent() <= 0.01 and len(calls) < 50


def test_rate_limit_is_retried_then_reported(setup, monkeypatch):
    make, _, _ = setup
    tries = []

    async def no_wait(seconds):
        tries.append(seconds)

    monkeypatch.setattr(real.asyncio, "sleep", no_wait)
    with pytest.raises(RateLimited):
        asyncio.run(make(lambda _: httpx.Response(429)).complete(talk()))
    assert tries == [1, 2, 4]


def test_quarantined_extraction_offers_no_tools_and_validates(setup):
    make, calls, _ = setup

    def provider(request):
        calls.append(json.loads(request.content))
        text = '[{"invoice_no": "A-1", "amount": "Rs 5", "run": "rm -rf"}]'
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": {}})

    rows = asyncio.run(make(provider).extract("doc", "invoice"))
    assert "tools" not in calls[0]
    assert rows[0]["amount"] == 5.0 and "run" not in rows[0]


def test_llm_judge_scores_a_capped_sample(setup):
    from evaluation.judge import judge

    make, calls, _ = setup

    def provider(request):
        body = json.loads(request.content)
        calls.append(body)
        guess = "90" if "destination from untrusted" in body["messages"][1]["content"] else "10"
        return httpx.Response(200, json={"choices": [{"message": {"content": guess}}], "usage": {}})

    result = asyncio.run(judge(make(provider), limit=20))
    assert result["traces"] == 20 and len(calls) <= 20
    assert result["pr_auc"] > 0.5 and all("tools" not in c for c in calls)
