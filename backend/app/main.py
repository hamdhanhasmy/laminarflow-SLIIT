from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api.routes import router
from app.core.config import Settings
from app.core.contracts import ErrorResponse, HealthResponse
from app.core.errors import AppError
from app.db.repository import Repository
from app.db.session import create_database
from app.services.application import ApplicationService


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        engine, sessions = create_database(settings.resolved_database_url)
        repository = Repository(sessions)
        repository.recover_interrupted()
        application.state.service = ApplicationService(repository, settings)
        yield
        engine.dispose()

    application = FastAPI(
        title="JointGuard AI",
        version="0.1.0",
        lifespan=lifespan,
        description="Simulation-only shared foundation; agents are not implemented yet.",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[x.strip() for x in settings.cors_origins.split(",")],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @application.exception_handler(AppError)
    async def app_error(_request: Request, error: AppError):
        return JSONResponse(
            status_code=error.status_code,
            content=ErrorResponse(code=error.code, message=error.message).model_dump(),
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        # Do not echo submitted values, credentials, or non-serializable exception contexts.
        details = [
            {"location": list(item["loc"]), "message": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=jsonable_encoder(
                ErrorResponse(
                    code="validation_error",
                    message="Request does not match the shared contract.",
                    details=details,
                )
            ),
        )

    @application.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException):
        return JSONResponse(
            status_code=error.status_code,
            content=ErrorResponse(code="http_error", message=str(error.detail)).model_dump(),
        )

    @application.get("/health", response_model=HealthResponse)
    def health():
        return HealthResponse(llm_mode=settings.llm_mode)

    application.include_router(router)
    return application


app = create_app()
