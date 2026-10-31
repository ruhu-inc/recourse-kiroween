"""M0 smoke tests: app builds, config loads, health route registered.

These need no database or network — they prove the scaffold is wired correctly.
"""
from app.core.config import get_settings
from app.main import create_app


def test_config_defaults_match_locked_decisions() -> None:
    settings = get_settings()
    assert settings.gcp_region == "europe-west1"  # D24
    assert settings.primary_model == "vertex_ai/gemini-3.8-flash"  # D21
    # Unconfirmed integrations must default off
    assert settings.alvary_handoff_enabled is False
    assert settings.live_legal_corpus_enabled is False
    assert settings.autonomous_release_enabled is False


def test_app_builds_and_registers_health_routes() -> None:
    app = create_app()
    paths = {route.path for route in app.routes}
    assert "/healthz" in paths
    assert "/readyz" in paths
