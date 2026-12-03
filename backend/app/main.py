"""FastAPI application entry point.

Stateless gateway: validates requests, derives the principal server-side, and
dispatches. Long-running work is delegated to durable workers (app/workers).
"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import (
    advisory,
    benchmarks,
    billing,
    builder,
    builder_test,
    capabilities,
    connections,
    consultations,
    coverage,
    delegation,
    direct_chat,
    documents,
    firm_presence,
    grounded_research,
    guest,
    health,
    inquiries,
    lawyer_sources,
    legal_agents,
    legal_agents_phases,
    memories,
    message_budget,
    model_budget,
    model_usage,
    network,
    notifications,
    professional,
    public_pages,
    readings,
    referrals,
    research,
    reviews,
    screening,
    translations,
)
from app.core.capabilities import log_capabilities
from app.core.config import get_settings
from app.core.deployment import require_deployment_settings
from app.core.problem import Problem
from app.core.response_headers import PrivateResponseHeaders
from app.core.telemetry import RequestEvents
from app.db.lifecycle import database_lifespan


def create_app() -> FastAPI:
    settings = get_settings()
    require_deployment_settings(settings, "api")
    # Interactive docs and the schema are served only in development (operations
    # Requirement 14.1, Open question 3 decided 2026-11-12).
    docs = settings.environment == "development"
    app = FastAPI(
        title="Recourse multi-agent legal network",
        version="0.1.0",
        docs_url="/docs" if docs else None,
        lifespan=database_lifespan,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_middleware(PrivateResponseHeaders)
    app.add_middleware(RequestEvents, component="api", level=settings.log_level)

    @app.exception_handler(Problem)
    async def _problem_handler(_: Request, exc: Problem) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)

    app.include_router(health.router)
    app.include_router(coverage.router)
    app.include_router(guest.router)
    app.include_router(inquiries.router)
    app.include_router(memories.router)
    app.include_router(network.router)
    app.include_router(direct_chat.router)
    app.include_router(professional.router)
    app.include_router(builder.router)
    app.include_router(builder_test.router)
    app.include_router(firm_presence.router)
    app.include_router(public_pages.router)
    app.include_router(delegation.router)
    app.include_router(reviews.router)
    app.include_router(capabilities.router)
    app.include_router(connections.router)
    app.include_router(referrals.router)
    app.include_router(model_usage.router)
    app.include_router(model_budget.router)
    app.include_router(message_budget.router)
    app.include_router(documents.router)
    app.include_router(documents.recipient_router)
    app.include_router(readings.router)
    app.include_router(research.router)
    app.include_router(lawyer_sources.router)
    app.include_router(grounded_research.router)
    app.include_router(screening.router)
    app.include_router(consultations.router)
    app.include_router(advisory.router)
    app.include_router(billing.router)
    app.include_router(notifications.router)
    app.include_router(legal_agents.router)
    app.include_router(legal_agents_phases.router)
    app.include_router(benchmarks.router)
    app.include_router(translations.router)
    log_capabilities(settings, component="api")
    return app


app = create_app()
