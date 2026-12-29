"""Time, tokens and cost per model call: what is recorded, and that nothing is guessed or leaked."""

import logging

import httpx
import pytest

from insurithm.agent.llm import GeminiLLM
from insurithm.agent.usage import CallUsage, UsageLog, cost_usd, percentile
from insurithm.evals.compare import CaseRun, usage_summary

REPLY = {
    "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}, "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 80, "thoughtsTokenCount": 20},
}


@pytest.fixture(autouse=True)
def no_prices(monkeypatch):
    monkeypatch.delenv("GEMINI_PRICE_IN", raising=False)
    monkeypatch.delenv("GEMINI_PRICE_OUT", raising=False)


async def _call(replies, **kwargs):
    async def no_wait(_):
        return None

    queue = list(replies)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: queue.pop(0))) as client:
        return await GeminiLLM("key", "test-model", client=client, sleep=no_wait, **kwargs).complete_json("draft", "sys", "SECRET LETTER")


async def test_a_call_records_stage_tokens_and_attempts():
    usage = UsageLog()
    await _call([httpx.Response(503, json={}), httpx.Response(200, json=REPLY)], on_call=usage.add)
    (call,) = usage.calls
    assert (call.stage, call.attempts, call.prompt_tokens, call.output_tokens) == ("draft", 2, 1200, 100)
    assert call.seconds >= 0


async def test_a_reply_without_token_counts_still_works():
    usage = UsageLog()
    reply = {k: v for k, v in REPLY.items() if k != "usageMetadata"}
    assert await _call([httpx.Response(200, json=reply)], on_call=usage.add) == {"ok": True}
    assert usage.calls[0].prompt_tokens == 0


async def test_the_default_log_line_has_numbers_but_no_letter_text_or_key(caplog):
    with caplog.at_level(logging.INFO, logger="insurithm.usage"):
        await _call([httpx.Response(200, json=REPLY)])
    assert "prompt_tokens=1200" in caplog.text
    assert "SECRET" not in caplog.text and "key" not in caplog.text


def test_cost_is_left_empty_unless_both_prices_are_set(monkeypatch):
    assert cost_usd(1_000_000, 1_000_000) is None
    monkeypatch.setenv("GEMINI_PRICE_IN", "0.5")
    assert cost_usd(1_000_000, 1_000_000) is None
    monkeypatch.setenv("GEMINI_PRICE_OUT", "2")
    assert cost_usd(1_000_000, 500_000) == pytest.approx(1.5)


def test_percentiles_are_values_that_were_measured():
    values = [float(v) for v in range(1, 21)]
    assert (percentile(values, 50), percentile(values, 95), percentile([], 50)) == (10.0, 19.0, None)


def test_usage_is_split_by_case():
    usage = UsageLog()
    usage.add(CallUsage("a", 1.0, 1, 10, 1))
    mark = usage.mark()
    usage.add(CallUsage("b", 2.0, 1, 20, 2))
    usage.add(CallUsage("c", 3.0, 1, 30, 3))
    assert usage.since(mark) == {"seconds": 5.0, "prompt_tokens": 50, "output_tokens": 5}


def test_no_summary_when_some_saved_cases_were_never_measured():
    measured = CaseRun("C01", "agent", usage={"seconds": 4.0, "prompt_tokens": 100, "output_tokens": 10})
    assert usage_summary([measured])["model_seconds_p50"] == 4.0
    assert usage_summary([measured, CaseRun("C02", "agent")])["model_seconds_p50"] is None
