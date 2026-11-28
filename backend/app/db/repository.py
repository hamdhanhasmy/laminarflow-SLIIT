"""Short-transaction repository. Never return ORM rows to API or agent callers."""

from datetime import UTC

from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.core.contracts import (
    AgentEvent,
    BenchmarkSummary,
    CaseDetail,
    Review,
    ReviewRequest,
    RunSummary,
    new_id,
    utc_now,
)
from app.core.errors import AppError
from app.db.models import BenchmarkRow, CaseRow, EventRow, ReviewRow, RunRow


class Repository:
    def __init__(self, sessions: sessionmaker):
        self.sessions = sessions

    def save_run(
        self,
        summary: RunSummary,
        scenario: str,
        observations: dict,
        ground_truth: dict,
        config: dict,
    ) -> None:
        with self.sessions.begin() as session:
            session.add(
                RunRow(
                    id=summary.id,
                    seed=summary.seed,
                    scenario=scenario,
                    created_at=summary.created_at,
                    status=summary.status,
                    fixture_only=summary.fixture_only,
                    observations_json=observations,
                    ground_truth_json=ground_truth,
                    config_snapshot_json=config,
                )
            )

    def get_run(self, run_id: str) -> RunSummary:
        with self.sessions() as session:
            row = session.get(RunRow, run_id)
            if row is None:
                raise AppError("not_found", "Run not found", 404)
            return RunSummary(
                id=row.id,
                seed=row.seed,
                status=row.status,
                created_at=row.created_at.replace(tzinfo=UTC),
                fixture_only=row.fixture_only,
            )

    def get_observations(self, run_id: str) -> dict:
        """Agent-safe observations only; scenario and answers are deliberately excluded."""
        with self.sessions() as session:
            row = session.get(RunRow, run_id)
            if row is None:
                raise AppError("not_found", "Run not found", 404)
            return row.observations_json

    def get_evaluation_truth(self, run_id: str) -> dict:
        """Evaluator-only capability. Never provide Repository to an agent runtime."""
        with self.sessions() as session:
            row = session.get(RunRow, run_id)
            if row is None:
                raise AppError("not_found", "Run not found", 404)
            return row.ground_truth_json

    def save_case(self, case: CaseDetail) -> None:
        with self.sessions.begin() as session:
            row = session.get(CaseRow, case.id)
            if row is None:
                row = CaseRow(
                    id=case.id,
                    run_id=case.run_id,
                    system=case.system,
                    llm_mode=case.llm_mode,
                    created_at=case.created_at,
                )
                session.add(row)
            row.status = case.status
            # Reviews are a separate transaction; investigation writes never undo a review.
            if row.review_status is None:
                row.review_status = case.review_status
            row.selected_robot_id = case.selection.robot_id if case.selection else None
            row.selected_joint_id = case.selection.joint_id if case.selection else None
            row.state_json = case.model_dump(mode="json")
            row.usage_json = case.usage.model_dump(mode="json")
            row.updated_at = case.updated_at

    def get_case(self, case_id: str) -> CaseDetail:
        with self.sessions() as session:
            row = session.get(CaseRow, case_id)
            if row is None:
                raise AppError("not_found", "Case not found", 404)
            case = CaseDetail.model_validate(row.state_json)
            return case.model_copy(
                update={
                    "review_status": row.review_status,
                    "updated_at": row.updated_at.replace(tzinfo=UTC),
                }
            )

    def append_event(self, item: AgentEvent) -> None:
        with self.sessions.begin() as session:
            existing = session.scalar(
                select(EventRow).where(EventRow.case_id == item.case_id, EventRow.seq == item.seq)
            )
            payload = item.model_dump(mode="json")
            if existing:
                if existing.payload_json != payload:
                    raise AppError("event_conflict", "Event sequence is already recorded", 409)
                return
            session.add(
                EventRow(
                    case_id=item.case_id,
                    seq=item.seq,
                    timestamp=item.timestamp,
                    agent=item.agent,
                    event_type=item.event_type,
                    payload_json=payload,
                )
            )

    def get_events(self, case_id: str, after_seq: int = 0) -> list[AgentEvent]:
        self.get_case(case_id)
        with self.sessions() as session:
            rows = session.scalars(
                select(EventRow)
                .where(EventRow.case_id == case_id, EventRow.seq > after_seq)
                .order_by(EventRow.seq)
            )
            return [AgentEvent.model_validate(row.payload_json) for row in rows]

    def add_review(self, case_id: str, request: ReviewRequest) -> Review:
        review = Review(id=new_id(), case_id=case_id, created_at=utc_now(), **request.model_dump())
        with self.sessions.begin() as session:
            row = session.get(CaseRow, case_id)
            if row is None:
                raise AppError("not_found", "Case not found", 404)
            if row.status not in ("completed", "needs_human_review"):
                raise AppError(
                    "invalid_transition", "Only finished investigations can be reviewed", 409
                )
            row.review_status = {"approve": "approved", "defer": "deferred", "reject": "rejected"}[
                request.decision
            ]
            row.updated_at = review.created_at
            session.add(ReviewRow(**review.model_dump()))
        return review

    def get_reviews(self, case_id: str) -> list[Review]:
        self.get_case(case_id)
        with self.sessions() as session:
            rows = session.scalars(
                select(ReviewRow).where(ReviewRow.case_id == case_id).order_by(ReviewRow.created_at)
            )
            return [
                Review(
                    id=row.id,
                    case_id=row.case_id,
                    decision=row.decision,
                    reason=row.reason,
                    reviewer_name=row.reviewer_name,
                    created_at=row.created_at.replace(tzinfo=UTC),
                )
                for row in rows
            ]

    def recover_interrupted(self) -> None:
        with self.sessions.begin() as session:
            session.execute(
                update(CaseRow)
                .where(CaseRow.status.in_(["queued", "investigating"]))
                .values(status="failed", updated_at=utc_now())
            )
            for row in session.scalars(select(CaseRow).where(CaseRow.status == "failed")):
                data = dict(row.state_json)
                if data.get("status") in ("queued", "investigating"):
                    data.update(
                        status="failed",
                        updated_at=utc_now().isoformat(),
                        errors=["Backend restarted during execution; create a new case to retry."],
                    )
                    row.state_json = data

    def save_benchmark(
        self, result: BenchmarkSummary, config: dict, artifact_path: str | None = None
    ) -> None:
        with self.sessions.begin() as session:
            session.add(
                BenchmarkRow(
                    id=result.id,
                    created_at=result.created_at,
                    config_json=config,
                    metrics_json=result.model_dump(mode="json"),
                    artifact_path=artifact_path,
                )
            )

    def latest_benchmark(self) -> BenchmarkSummary:
        with self.sessions() as session:
            row = session.scalar(select(BenchmarkRow).order_by(BenchmarkRow.created_at.desc()))
            if row is None:
                raise AppError("not_found", "No benchmark has been recorded", 404)
            return BenchmarkSummary.model_validate(row.metrics_json)
