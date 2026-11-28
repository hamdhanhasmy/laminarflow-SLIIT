from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request

from app.core.contracts import (
    AgentEvent,
    BenchmarkSummary,
    CaseDetail,
    CaseSummary,
    CreateCaseRequest,
    CreateRunRequest,
    ErrorResponse,
    FleetSnapshot,
    JointId,
    Review,
    ReviewRequest,
    RobotId,
    RunSummary,
    ScenarioSummary,
    SensorWindow,
)
from app.services.application import ApplicationService

router = APIRouter(
    prefix="/api/v1",
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        501: {"model": ErrorResponse},
    },
)


def service(request: Request) -> ApplicationService:
    return request.app.state.service


Service = Annotated[ApplicationService, Depends(service)]


@router.get("/scenarios", response_model=list[ScenarioSummary])
def scenarios(app: Service):
    return app.scenarios()


@router.post("/runs", status_code=201, response_model=RunSummary)
def create_run(body: CreateRunRequest, app: Service):
    return app.create_run(body)


@router.get("/runs/{run_id}/fleet", response_model=FleetSnapshot)
def fleet(run_id: str, app: Service):
    return app.fleet(run_id)


@router.get("/runs/{run_id}/joints/{robot_id}/{joint_id}/sensors", response_model=SensorWindow)
def sensors(run_id: str, robot_id: RobotId, joint_id: JointId, app: Service):
    return app.sensors(run_id, robot_id, joint_id)


@router.post("/cases", status_code=202, response_model=CaseSummary)
def create_case(body: CreateCaseRequest, background_tasks: BackgroundTasks, app: Service):
    case = app.create_case(body)
    background_tasks.add_task(app.investigate, case.id)
    return case


@router.get("/cases/{case_id}", response_model=CaseDetail)
def case_detail(case_id: str, app: Service):
    return app.repository.get_case(case_id)


@router.get("/cases/{case_id}/events", response_model=list[AgentEvent])
def events(case_id: str, app: Service, after_seq: int = Query(default=0, ge=0)):
    return app.repository.get_events(case_id, after_seq)


@router.post("/cases/{case_id}/reviews", status_code=201, response_model=Review)
def add_review(case_id: str, body: ReviewRequest, app: Service):
    return app.repository.add_review(case_id, body)


@router.get("/cases/{case_id}/reviews", response_model=list[Review])
def reviews(case_id: str, app: Service):
    return app.repository.get_reviews(case_id)


@router.get("/benchmarks/latest", response_model=BenchmarkSummary)
def benchmark(app: Service):
    return app.repository.latest_benchmark()
