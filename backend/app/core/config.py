"""Environment configuration anchored to the repository, never the working directory."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, JsonValue, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    app_env: str = "development"
    database_url: str = "sqlite:///./artifacts/jointguard.db"
    llm_mode: Literal["stub", "live"] = "stub"
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = ""
    # Provider-specific request fields as JSON, e.g. {"thinking": {"type": "disabled"}}.
    llm_extra_body: Annotated[dict[str, JsonValue], NoDecode] = Field(default_factory=dict)
    llm_timeout_seconds: float = Field(default=30, gt=0)
    max_followup_rounds: int = Field(default=2, ge=0, le=2)
    max_tool_calls: int = Field(default=12, ge=1, le=12)
    max_llm_calls: int = Field(default=12, ge=1, le=12)
    model_input_price_per_million: float | None = Field(default=None, ge=0)
    model_output_price_per_million: float | None = Field(default=None, ge=0)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator(
        "model_input_price_per_million", "model_output_price_per_million", mode="before"
    )
    @classmethod
    def blank_price(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("llm_extra_body", mode="before")
    @classmethod
    def parse_extra_body(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as error:
                raise ValueError("LLM_EXTRA_BODY must be a JSON object.") from error
        if not isinstance(value, dict):
            raise ValueError("LLM_EXTRA_BODY must be a JSON object.")
        return value

    @property
    def resolved_database_url(self) -> str:
        if self.database_url.startswith("sqlite:///"):
            raw = self.database_url.removeprefix("sqlite:///")
            if raw != ":memory:" and not Path(raw).is_absolute():
                return f"sqlite:///{(ROOT / raw).resolve().as_posix()}"
        return self.database_url
