import pytest
from pydantic import ValidationError

from app.core.contracts import ActionCost, CreateRunRequest, SensorWindow
from app.modules.fleet.simulator import create_run


def test_commands_reject_unknown_fields():
    with pytest.raises(ValidationError):
        CreateRunRequest.model_validate({"seed": 42, "hidden_fault": "bearing_wear"})


def test_arrays_must_match_time_base():
    run = create_run(CreateRunRequest())
    data = run.observations["windows"]["R1/J1"].copy()
    data["temperature_c"] = [35]
    with pytest.raises(ValidationError):
        SensorWindow.model_validate(data)


def test_nonfinite_numbers_rejected():
    with pytest.raises(ValidationError):
        ActionCost(
            action="inspect_now",
            direct_cost=float("nan"),
            downtime_cost=0,
            expected_failure_loss=0,
            total_expected_cost=0,
            assumptions=[],
            feasible=True,
        )


def test_cost_totals_must_match_components():
    with pytest.raises(ValidationError):
        ActionCost(
            action="inspect_now",
            direct_cost=10,
            downtime_cost=20,
            expected_failure_loss=30,
            total_expected_cost=0,
            assumptions=[],
            feasible=True,
        )


def test_openapi_matches_committed_snapshot():
    import json

    from app.core.config import ROOT
    from app.main import app

    assert app.openapi() == json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))
