"""Single structured-output model adapter. Offline fixtures must be explicitly supplied."""

from typing import TypeVar

from pydantic import BaseModel

from app.core.config import Settings
from app.core.contracts import Usage
from app.core.errors import AppError, ModuleNotImplemented

T = TypeVar("T", bound=BaseModel)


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
        )
        response = await model.with_structured_output(
            output_model, method="function_calling", include_raw=True
        ).ainvoke([("system", instructions), ("human", input_json)])
        if response.get("parsing_error") or response.get("parsed") is None:
            raise AppError(
                "invalid_model_output", "Model returned an invalid structured response.", 502
            )
        metadata = response["raw"].usage_metadata or {}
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
        return output_model.model_validate(response["parsed"]), usage
