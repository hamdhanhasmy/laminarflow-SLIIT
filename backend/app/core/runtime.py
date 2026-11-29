"""Per-case capabilities. No database, scenario label, or ground truth is exposed."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import TypeVar

from pydantic import BaseModel

from app.core.config import Settings
from app.core.contracts import AgentEvent, SensorWindow, TestRequest, ToolResult, Usage
from app.core.errors import AppError, BudgetExceeded
from app.core.llm import InvalidModelOutput, ModelAdapter
from app.core.state import AgentState

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class ToolContext:
    state: AgentState
    sensor_reader: Callable[[str, str], SensorWindow]


class AgentRuntime:
    def __init__(
        self,
        settings: Settings,
        case_id: str,
        sensor_reader: Callable[[str, str], SensorWindow],
        on_event: Callable[[AgentEvent], None] | None = None,
        model: ModelAdapter | None = None,
    ):
        self.settings = settings
        self.case_id = case_id
        self.sensor_reader = sensor_reader
        self.model = model or ModelAdapter(settings)
        self.usage = Usage(model=settings.llm_model or None)
        self.events: list[AgentEvent] = []
        self.on_event = on_event

    def emit(
        self, agent: str, event_type: str, summary: str, evidence_ids: list[str] | None = None
    ) -> AgentEvent:
        event = AgentEvent(
            case_id=self.case_id,
            seq=len(self.events) + 1,
            agent=agent,
            event_type=event_type,
            summary=summary,
            evidence_ids=evidence_ids or [],
        )
        if self.on_event:
            self.on_event(event)
        self.events.append(event)
        return event

    async def structured(
        self, role: str, instructions: str, inputs: dict, output_model: type[T]
    ) -> T:
        if self.usage.model_requests >= self.settings.max_llm_calls:
            raise BudgetExceeded("model-request")
        self.usage.model_requests += 1
        started = perf_counter()
        try:
            result, usage = await asyncio.wait_for(
                self.model.structured(
                    role, instructions, json.dumps(inputs, allow_nan=False), output_model
                ),
                timeout=self.settings.llm_timeout_seconds,
            )
        except InvalidModelOutput as error:
            # The rejected reply was billed: count its tokens before failing.
            self._record(error.usage)
            raise
        finally:
            self.usage.latency_ms += (perf_counter() - started) * 1000
        self._record(usage)
        self.emit(role, "model_response", "Validated structured model response.")
        return result

    def _record(self, usage: Usage) -> None:
        for key in ("input_tokens", "output_tokens", "estimated_cost"):
            value = getattr(usage, key)
            current = getattr(self.usage, key)
            # A missing measurement must not be presented as zero.
            if value is None:
                setattr(self.usage, key, None)
            elif self.usage.model_requests == 1:
                setattr(self.usage, key, value)
            elif current is not None:
                setattr(self.usage, key, current + value)

    async def run_tool(
        self, request: TestRequest, state: AgentState, role: str = "planner"
    ) -> ToolResult:
        from app.core.tools import ROLE_TOOLS, execute

        if request.tool_name not in ROLE_TOOLS.get(role, set()):
            raise AppError("tool_not_allowed", "This role cannot invoke the requested tool.", 422)
        joints = {(j.robot_id, j.joint_id) for j in state["fleet"].joints}
        if (request.robot_id, request.joint_id) not in joints:
            raise AppError("unknown_joint", "Requested joint is not in the observed fleet.", 422)
        if self.usage.tool_calls >= state["budgets"].max_tool_calls:
            raise BudgetExceeded("tool-call")
        self.usage.tool_calls += 1
        self.emit(role, "tool_requested", f"Requested {request.tool_name}.")
        result = await asyncio.wait_for(
            execute(request, ToolContext(state, self.sensor_reader)),
            timeout=self.settings.llm_timeout_seconds,
        )
        result = ToolResult.model_validate(result)
        if (
            result.evidence.tool_name != request.tool_name
            or result.evidence.robot_id != request.robot_id
            or result.evidence.joint_id != request.joint_id
        ):
            raise AppError("invalid_tool_output", "Tool evidence does not match its request.", 422)
        self.emit(role, "tool_completed", result.evidence.summary, [result.evidence.id])
        return result
