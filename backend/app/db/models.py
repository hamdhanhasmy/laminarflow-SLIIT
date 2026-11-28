"""Portable SQLAlchemy tables. JSON values contain serialized contract models."""

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RunRow(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    seed: Mapped[int] = mapped_column(Integer)
    scenario: Mapped[str] = mapped_column(String)
    created_at = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String, default="ready")
    fixture_only: Mapped[bool]
    config_snapshot_json: Mapped[dict] = mapped_column(JSON)
    observations_json: Mapped[dict] = mapped_column(JSON)
    ground_truth_json: Mapped[dict] = mapped_column(JSON)


class CaseRow(Base):
    __tablename__ = "cases"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    system: Mapped[str] = mapped_column(String)
    llm_mode: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    review_status: Mapped[str] = mapped_column(String)
    selected_robot_id: Mapped[str | None] = mapped_column(String, nullable=True)
    selected_joint_id: Mapped[str | None] = mapped_column(String, nullable=True)
    state_json: Mapped[dict] = mapped_column(JSON)
    usage_json: Mapped[dict] = mapped_column(JSON)
    created_at = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at = mapped_column(DateTime(timezone=True), nullable=False)


class EventRow(Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("case_id", "seq"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    timestamp = mapped_column(DateTime(timezone=True), nullable=False)
    agent: Mapped[str] = mapped_column(String)
    event_type: Mapped[str] = mapped_column(String)
    payload_json: Mapped[dict] = mapped_column(JSON)


class ReviewRow(Base):
    __tablename__ = "reviews"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), index=True)
    decision: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String)
    reviewer_name: Mapped[str] = mapped_column(String)
    created_at = mapped_column(DateTime(timezone=True), nullable=False)


class BenchmarkRow(Base):
    __tablename__ = "benchmark_runs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at = mapped_column(DateTime(timezone=True), nullable=False)
    config_json: Mapped[dict] = mapped_column(JSON)
    metrics_json: Mapped[dict] = mapped_column(JSON)
    artifact_path: Mapped[str | None] = mapped_column(String, nullable=True)
