"""Container entry-point configuration cannot select arbitrary code or shell arguments."""
import pytest

from app.core.config import Settings
from app.server import server_command


@pytest.mark.parametrize("component,application", [
    ("api", "app.main:app"), ("worker", "app.workers.service:app"),
])
def test_api_and_worker_use_the_same_bounded_server(component, application):
    command = server_command({"RECOURSE_COMPONENT": component, "PORT": "8099"}, Settings())
    assert command[:2] == ["gunicorn", application]
    assert command[command.index("--bind") + 1] == "0.0.0.0:8099"
    assert command[command.index("--timeout") + 1] == "300"
    assert command[command.index("--workers") + 1] == "1"
    assert "--preload" not in command
    assert "--access-logfile" not in command


@pytest.mark.parametrize("environ", [
    {"RECOURSE_COMPONENT": "arbitrary.module:app"}, {"RECOURSE_COMPONENT": "api; sh"},
    {"PORT": "0"}, {"PORT": "65536"}, {"PORT": "8080 --reload"},
    {"PORT": "８０８０"}, {"PORT": ""},
])
def test_invalid_container_arguments_are_refused(environ):
    with pytest.raises(ValueError):
        server_command(environ, Settings())
