"""FastAPI application entry point.

Stateless gateway: validates requests, derives the principal server-side, and
dispatches. Long-running work is delegated to durable workers (app/workers).
"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import capabilities, coverage, health, inquiries, network, professional, reviews
from app.core.capabilities import log_capabilities
from app.core.config import get_settings
from app.core.problem import Problem


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Recourse multi-agent legal network",
        version="0.1.0",
        docs_url="/docs" if settings.environment != "production" else None,
    )

    @app.exception_handler(Problem)
    async def _problem_handler(_: Request, exc: Problem) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)

    app.include_router(health.router)
    app.include_router(coverage.router)
    app.include_router(inquiries.router)
    app.include_router(network.router)
    app.include_router(professional.router)
    app.include_router(reviews.router)
    app.include_router(capabilities.router)
    log_capabilities(settings, component="api")
    return app


app = create_app()
