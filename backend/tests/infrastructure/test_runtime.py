import pytest

from app.core.contracts import Selection
from app.core.contracts import TestRequest as ToolRequest
from app.core.errors import AppError, BudgetExceeded, ModuleNotImplemented
from app.core.llm import ModelAdapter
from app.core.runtime import AgentRuntime


def test_live_credentials_required(settings):
    model = ModelAdapter(
        settings.model_copy(update={"llm_mode": "live", "llm_api_key": settings.llm_api_key})
    )
    with pytest.raises(AppError, match="LLM_MODEL"):
        model.ensure_ready()


async def test_no_automatic_stub_reasoning(settings):
    with pytest.raises(ModuleNotImplemented):
        await ModelAdapter(settings).structured("fleet", "instructions", "{}", Selection)


async def test_model_requests_have_hard_limit(settings, state):
    runtime = AgentRuntime(
        settings.model_copy(update={"max_llm_calls": 1}), state["case_id"], lambda r, j: None
    )
    with pytest.raises(ModuleNotImplemented):
        await runtime.structured("fleet", "instructions", {}, Selection)
    with pytest.raises(BudgetExceeded):
        await runtime.structured("fleet", "instructions", {}, Selection)
    assert runtime.usage.model_requests == 1
    assert runtime.usage.input_tokens is None


async def test_role_permissions_apply_before_tool_execution(settings, state):
    runtime = AgentRuntime(settings, state["case_id"], lambda r, j: None)
    request = ToolRequest(tool_name="thermal_analysis", robot_id="R1", joint_id="J1", reason="test")
    with pytest.raises(AppError, match="cannot invoke"):
        await runtime.run_tool(request, state, role="decision")
    assert runtime.usage.tool_calls == 0


def test_baseline_has_same_available_tool_union():
    from app.core.tools import ALL_TOOLS, ROLE_TOOLS

    assert ROLE_TOOLS["single"] == ALL_TOOLS
    assert ROLE_TOOLS["planner"] | ROLE_TOOLS["risk"] | ROLE_TOOLS["economics"] == ALL_TOOLS


def test_root_configuration_is_not_working_directory(settings, tmp_path, monkeypatch):
    from app.core.config import ROOT

    monkeypatch.chdir(tmp_path)
    default = settings.model_copy(update={"database_url": "sqlite:///./artifacts/elsewhere.db"})
    assert (ROOT / "docs/Proposal.docx").exists()
    assert (
        default.resolved_database_url == f"sqlite:///{(ROOT / 'artifacts/elsewhere.db').as_posix()}"
    )
