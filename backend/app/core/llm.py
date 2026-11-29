"""Single structured-output model adapter. Offline fixtures must be explicitly supplied."""

from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.contracts import Usage
from app.core.errors import AppError, ModuleNotImplemented

T = TypeVar("T", bound=BaseModel)


class InvalidModelOutput(AppError):
    """An unusable reply that was still billed; carries its usage so budgets count it."""

    def __init__(self, usage: Usage):
        super().__init__(
            "invalid_model_output", "Model returned an invalid structured response.", 502
        )
        self.usage = usage


class ModelAdapter:
    def __init__(self, settings: Settings, fixtures: dict[str, dict] | None = None):
        self.settings = settings
        self.fixtures = fixtures or {}

    def ensure_ready(self) -> None:
        if self.settings.llm_mode == "live" and (
            not self.settings.llm_model or not self.settings.llm_api_key.get_secret_value()
        ):
            raise AppError(
                "model_not_configured", "Set LLM_MODEL and LLM_API_KEY for live mode.", 503
            )

    async def structured(
        self, role: str, instructions: str, input_json: str, output_model: type[T]
    ) -> tuple[T, Usage]:
        self.ensure_ready()
        if self.settings.llm_mode == "stub":
            if role not in self.fixtures:
                raise ModuleNotImplemented("the role owner", f"Explicit {role} stub fixture")
            return output_model.model_validate(self.fixtures[role]), Usage()

        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(
            model=self.settings.llm_model,
            api_key=self.settings.llm_api_key.get_secret_value(),
            base_url=self.settings.llm_base_url or None,
            timeout=self.settings.llm_timeout_seconds,
            max_retries=0,  # Runtime budgets must count every attempt.
            extra_body=self.settings.llm_extra_body or None,
        )
        # Force one named function call. Only widely supported tool-calling fields are
        # sent (no parallel_tool_calls or strict), so OpenAI-compatible providers accept it.
        name = output_model.__name__
        raw = await model.bind_tools([output_model], tool_choice=name).ainvoke(
            [("system", instructions), ("human", input_json)]
        )
        # Measure usage first: an unusable reply is still billed and must be counted.
        usage = self._usage(raw.usage_metadata or {})
        calls = raw.tool_calls
        if len(calls) != 1 or calls[0]["name"] != name:
            raise InvalidModelOutput(usage)
        # Providers often send null for an optional field; treat it as not provided.
        fields = output_model.model_fields
        args = {
            key: value
            for key, value in calls[0]["args"].items()
            if not (value is None and key in fields and not fields[key].is_required())
        }
        try:
            parsed = output_model.model_validate(args)
        except ValidationError as error:
            raise InvalidModelOutput(usage) from error
        return parsed, usage

    def _usage(self, metadata: dict) -> Usage:
        usage = Usage(
            model=self.settings.llm_model,
            input_tokens=metadata.get("input_tokens"),
            output_tokens=metadata.get("output_tokens"),
        )
        prices = (
            self.settings.model_input_price_per_million,
            self.settings.model_output_price_per_million,
        )
        if None not in (*prices, usage.input_tokens, usage.output_tokens):
            usage.estimated_cost = (
                usage.input_tokens * prices[0] + usage.output_tokens * prices[1]
            ) / 1_000_000
        return usage
