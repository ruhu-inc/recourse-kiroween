"""FastAPI application entry point.

Stateless gateway: validates requests and dispatches. Long-running work is
delegated to durable workers via Cloud Tasks (see app/workers).
"""
from fastapi import FastAPI

from app.api import health
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Recourse multi-agent legal network",
        version="0.1.0",
        docs_url="/docs" if settings.environment != "production" else None,
    )
    app.include_router(health.router)
    return app


app = create_app()
