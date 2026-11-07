"""Container process entry point shared by the API and private worker images."""
import os
from collections.abc import Mapping

from app.core.config import Settings, get_settings


def server_command(environ: Mapping[str, str], settings: Settings) -> list[str]:
    component = environ.get("RECOURSE_COMPONENT", "api")
    applications = {"api": "app.main:app", "worker": "app.workers.service:app"}
    if component not in applications:
        raise ValueError("RECOURSE_COMPONENT must be api or worker")
    port = environ.get("PORT", "8080")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("PORT must be a number between 1 and 65535")
    return [
        "gunicorn", applications[component],
        "--worker-class", "uvicorn.workers.UvicornWorker",
        "--bind", f"0.0.0.0:{port}", "--workers", "1",
        "--timeout", str(settings.worker_request_timeout_seconds),
        "--graceful-timeout", str(settings.worker_request_timeout_seconds),
        # Access logs contain full query strings, which may contain legal facts.
        # Use structured application/cloud request metadata without narratives.
        "--error-logfile", "-", "--log-level", settings.log_level.lower(),
    ]


def main() -> None:
    command = server_command(os.environ, get_settings())
    os.execvp(command[0], command)  # noqa: S606 -- fixed executable, no shell


if __name__ == "__main__":
    main()
