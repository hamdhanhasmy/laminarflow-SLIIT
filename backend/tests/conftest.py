import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        llm_mode="stub",
        llm_model="",
        llm_api_key="",
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def run_id(client):
    response = client.post("/api/v1/runs", json={"scenario": "healthy", "seed": 42})
    assert response.status_code == 201
    return response.json()["id"]


@pytest.fixture
def state():
    from app.core.contracts import Budgets, CreateRunRequest, Usage, new_id
    from app.modules.fleet.simulator import create_run, get_fleet

    run = create_run(CreateRunRequest())
    return {
        "case_id": new_id(),
        "run_id": run.summary.id,
        "system": "multi",
        "llm_mode": "stub",
        "fleet": get_fleet(run.summary.id, run.observations),
        "selection": None,
        "evidence": [],
        "hypotheses": [],
        "requested_tests": [],
        "investigation_complete": False,
        "risk": None,
        "action_costs": [],
        "proposal": None,
        "recommendation": None,
        "safety": None,
        "events": [],
        "investigation_round": 0,
        "budgets": Budgets(),
        "usage": Usage(),
        "errors": [],
    }
