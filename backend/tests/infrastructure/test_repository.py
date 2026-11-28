import pytest

from app.core.contracts import AgentEvent, CreateCaseRequest, ReviewRequest
from app.core.errors import AppError


def test_review_cannot_approve_queued_investigation(client, run_id):
    service = client.app.state.service
    case = service.create_case(CreateCaseRequest(run_id=run_id))
    with pytest.raises(AppError) as error:
        service.repository.add_review(
            case.id, ReviewRequest(decision="approve", reason="too early", reviewer_name="Reviewer")
        )
    assert error.value.status_code == 409


def test_events_are_idempotent_but_cannot_be_overwritten(client, run_id):
    service = client.app.state.service
    case = service.create_case(CreateCaseRequest(run_id=run_id))
    event = AgentEvent(case_id=case.id, seq=1, agent="test", event_type="test", summary="original")
    service.repository.append_event(event)
    service.repository.append_event(event)
    assert len(service.repository.get_events(case.id)) == 1
    with pytest.raises(AppError):
        service.repository.append_event(event.model_copy(update={"summary": "replacement"}))


def test_restart_marks_interrupted_case_failed(client, run_id):
    service = client.app.state.service
    case = service.create_case(CreateCaseRequest(run_id=run_id))
    service.repository.recover_interrupted()
    restored = service.repository.get_case(case.id)
    assert restored.status == "failed"
    assert "restarted" in restored.errors[0]
