from fastapi.testclient import TestClient

from app.main import create_app


def test_foundation_lifecycle_and_review_survive_restart(client, settings, run_id):
    fleet = client.get(f"/api/v1/runs/{run_id}/fleet").json()
    assert len(fleet["joints"]) == 9
    assert client.get(f"/api/v1/runs/{run_id}/joints/R1/J1/sensors").status_code == 200
    created = client.post("/api/v1/cases", json={"run_id": run_id, "system": "multi"})
    assert created.status_code == 202
    case_id = created.json()["id"]
    record = client.get(f"/api/v1/cases/{case_id}").json()
    assert record["status"] == "needs_human_review"
    assert record["fixture_only"] is False
    assert record["recommendation"]["action"] == "urgent_human_review"
    assert record["proposal"] is None
    assert record["usage"]["input_tokens"] is None
    # Without explicit stub fixtures the first role cannot run, so review is required.
    assert record["errors"]
    assert record["safety"]["applied_rule_ids"] == ["missing_proposal"]
    response = client.post(
        f"/api/v1/cases/{case_id}/reviews",
        json={
            "decision": "defer",
            "reason": "Agent implementation is pending",
            "reviewer_name": "Test reviewer",
        },
    )
    assert response.status_code == 201
    with TestClient(create_app(settings)) as restarted:
        record = restarted.get(f"/api/v1/cases/{case_id}").json()
        assert record["review_status"] == "deferred"
        history = restarted.get(f"/api/v1/cases/{case_id}/reviews").json()
        assert len(history) == 1
        assert history[0]["created_at"].endswith(("Z", "+00:00"))
        assert restarted.get(f"/api/v1/runs/{run_id}/fleet").json() == fleet


def test_baseline_is_explicitly_pending(client, run_id):
    case_id = client.post("/api/v1/cases", json={"run_id": run_id, "system": "single"}).json()["id"]
    case = client.get(f"/api/v1/cases/{case_id}").json()
    assert case["status"] == "needs_human_review"
    assert any("Hamdhan" in error for error in case["errors"])


def test_events_are_ordered_and_incrementally_readable(client, run_id):
    case_id = client.post("/api/v1/cases", json={"run_id": run_id}).json()["id"]
    events = client.get(f"/api/v1/cases/{case_id}/events").json()
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert client.get(f"/api/v1/cases/{case_id}/events?after_seq={events[-1]['seq']}").json() == []


def test_missing_resources_and_benchmarks_return_structured_404(client):
    for path in ("/api/v1/cases/missing", "/api/v1/benchmarks/latest", "/unknown"):
        response = client.get(path)
        assert response.status_code == 404
        assert set(response.json()) == {"code", "message", "details"}


def test_every_scenario_creates_a_run_and_unknown_ones_are_rejected(client):
    for scenario in (
        "healthy",
        "bearing_wear",
        "lubrication_deterioration",
        "workload_change",
        "temperature_sensor_fault",
        "mixed_uncertain",
    ):
        response = client.post("/api/v1/runs", json={"scenario": scenario, "seed": 42})
        assert response.status_code == 201
        assert response.json()["fixture_only"] is False
    response = client.post("/api/v1/runs", json={"scenario": "meteor_strike", "seed": 42})
    assert response.status_code == 422
    assert "meteor_strike" not in response.text


def test_validation_does_not_echo_invalid_inputs(client, run_id):
    response = client.post(
        f"/api/v1/cases/{run_id}/reviews",
        json={
            "decision": "approve",
            "reason": " ",
            "reviewer_name": "SECRET_SENTINEL",
        },
    )
    assert response.status_code == 422
    assert "SECRET_SENTINEL" not in response.text


def test_invalid_joint_returns_422(client, run_id):
    assert client.get(f"/api/v1/runs/{run_id}/joints/R99/J1/sensors").status_code == 422


def test_localhost_and_loopback_frontends_can_reach_api(client):
    for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        response = client.options(
            "/api/v1/runs",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
