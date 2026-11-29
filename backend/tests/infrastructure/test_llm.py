"""Live adapter request shape, tested offline. No provider is contacted."""

import json

import langchain_openai
import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field, SecretStr

from app.core.config import Settings
from app.core.errors import AppError
from app.core.llm import ModelAdapter

DEEPSEEK = {
    "llm_mode": "live",
    "llm_model": "deepseek-flash",
    "llm_api_key": SecretStr("test-key"),
    "llm_base_url": "https://api.deepseek.com",
    "llm_extra_body": {"thinking": {"type": "disabled"}},
    "model_input_price_per_million": 0.3,
    "model_output_price_per_million": 1.2,
}


class Choice(BaseModel):
    action: str = Field(min_length=1)


def live_settings(**changes) -> Settings:
    return Settings(_env_file=None, **{**DEEPSEEK, **changes})


@pytest.fixture
def fake_client(monkeypatch):
    captured: dict = {"reply": None}

    class FakeChat:
        def __init__(self, **kwargs):
            captured["init"] = kwargs

        def bind_tools(self, tools, **kwargs):
            captured["tools"], captured["bind"] = tools, kwargs
            return self

        async def ainvoke(self, messages):
            captured["messages"] = messages
            return captured["reply"]

    monkeypatch.setattr(langchain_openai, "ChatOpenAI", FakeChat)
    return captured


def reply(calls, usage=None):
    return AIMessage(content="", tool_calls=calls, usage_metadata=usage)


async def test_live_call_forwards_provider_fields_and_reports_usage(fake_client):
    fake_client["reply"] = reply(
        [{"name": "Choice", "args": {"action": "inspect_now"}, "id": "1"}],
        {"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200},
    )
    parsed, usage = await ModelAdapter(live_settings()).structured(
        "decision", "Decide.", json.dumps({"x": 1}), Choice
    )
    assert parsed == Choice(action="inspect_now")
    assert fake_client["init"]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert fake_client["init"]["base_url"] == "https://api.deepseek.com"
    assert fake_client["init"]["max_retries"] == 0
    assert fake_client["tools"] == [Choice]
    assert fake_client["bind"] == {"tool_choice": "Choice"}
    assert (usage.model, usage.input_tokens, usage.output_tokens) == ("deepseek-flash", 1000, 200)
    assert usage.estimated_cost == pytest.approx((1000 * 0.3 + 200 * 1.2) / 1_000_000)


@pytest.mark.parametrize(
    "calls",
    [
        [],
        [{"name": "Other", "args": {"action": "x"}, "id": "1"}],
        [{"name": "Choice", "args": {"action": ""}, "id": "1"}],
        [
            {"name": "Choice", "args": {"action": "a"}, "id": "1"},
            {"name": "Choice", "args": {"action": "b"}, "id": "2"},
        ],
    ],
)
async def test_invalid_tool_calls_are_rejected(fake_client, calls):
    fake_client["reply"] = reply(calls)
    with pytest.raises(AppError) as error:
        await ModelAdapter(live_settings()).structured("decision", "Decide.", "{}", Choice)
    assert error.value.code == "invalid_model_output"


async def test_missing_usage_stays_unknown(fake_client):
    fake_client["reply"] = reply([{"name": "Choice", "args": {"action": "a"}, "id": "1"}])
    _, usage = await ModelAdapter(live_settings()).structured("decision", "x", "{}", Choice)
    assert usage.input_tokens is None and usage.estimated_cost is None


def test_request_payload_avoids_unsupported_tool_fields():
    """Guard against a library upgrade reintroducing fields some providers reject."""
    from langchain_openai import ChatOpenAI

    settings = live_settings()
    model = ChatOpenAI(
        model=settings.llm_model,
        api_key="test-key",
        base_url=settings.llm_base_url,
        extra_body=settings.llm_extra_body,
    )
    bound = model.bind_tools([Choice], tool_choice="Choice")
    payload = model._get_request_payload([("human", "hi")], **bound.kwargs)
    assert payload["tool_choice"] == {"type": "function", "function": {"name": "Choice"}}
    assert payload["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "parallel_tool_calls" not in payload
    assert "strict" not in json.dumps(payload["tools"])


def test_extra_body_is_read_as_json_from_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_EXTRA_BODY", '{"thinking": {"type": "disabled"}}')
    assert Settings(_env_file=None).llm_extra_body == {"thinking": {"type": "disabled"}}
    monkeypatch.setenv("LLM_EXTRA_BODY", "")
    assert Settings(_env_file=None).llm_extra_body == {}
    for invalid in ("not json", "[1, 2]"):
        monkeypatch.setenv("LLM_EXTRA_BODY", invalid)
        with pytest.raises(ValueError, match="JSON object"):
            Settings(_env_file=None)


class Step(BaseModel):
    action: str
    tests: list[str] = Field(default_factory=list)
    note: str | None = None


async def test_null_optional_fields_are_treated_as_absent(fake_client):
    fake_client["reply"] = reply(
        [{"name": "Step", "args": {"action": "a", "tests": None, "note": None}, "id": "1"}]
    )
    parsed, _ = await ModelAdapter(live_settings()).structured("single", "x", "{}", Step)
    assert parsed == Step(action="a", tests=[], note=None)


async def test_null_required_field_is_still_rejected(fake_client):
    fake_client["reply"] = reply([{"name": "Step", "args": {"action": None}, "id": "1"}])
    with pytest.raises(AppError):
        await ModelAdapter(live_settings()).structured("single", "x", "{}", Step)


async def test_rejected_replies_still_count_toward_case_usage(fake_client):
    """A billed but unusable reply must appear in the case cost, not vanish."""
    from app.core.runtime import AgentRuntime

    settings = live_settings()
    runtime = AgentRuntime(settings, "case-1", lambda *_: None, model=ModelAdapter(settings))
    tokens = {"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200}
    fake_client["reply"] = reply([], tokens)
    with pytest.raises(AppError) as error:
        await runtime.structured("decision", "Decide.", {}, Choice)
    assert error.value.code == "invalid_model_output"
    fake_client["reply"] = reply(
        [{"name": "Choice", "args": {"action": "inspect_now"}, "id": "1"}], tokens
    )
    await runtime.structured("decision", "Decide.", {}, Choice)
    usage = runtime.usage
    assert (usage.model_requests, usage.input_tokens, usage.output_tokens) == (2, 2000, 400)
    assert usage.estimated_cost == pytest.approx(2 * (1000 * 0.3 + 200 * 1.2) / 1_000_000)
