"""Private payloads cannot inherit provider hooks, caches or library debug output."""
import asyncio
import io
import logging
import os
import subprocess
import sys
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy import text

from app.core.config import Settings
from app.core.telemetry import RequestEvents, configure_events
from app.db.runtime import DatabaseRuntime
from app.llm.base import ChatMessage, ModelPrivacyUnavailable, ModelRole
from app.llm.litellm_provider import LiteLLMProvider
from app.llm.privacy import _CALLBACKS, private_sdk

PRIVATE = "private-client-narrative-not-for-logs"


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    import litellm
    from litellm import utils

    for name in _CALLBACKS:
        monkeypatch.setattr(litellm, name, [])
    monkeypatch.setattr(litellm, "cache", None)
    monkeypatch.setattr(utils, "add_breadcrumb", None)
    monkeypatch.setattr(utils, "user_logger_fn", None)
    monkeypatch.setattr(utils, "callback_list", [])
    monkeypatch.setattr(litellm, "cold_storage_custom_logger", None)
    return litellm


def settings():
    return Settings(_env_file=None, model_budget_rates={
        "vertex_ai/gemini-3.8-flash": {
            "location": "europe-west1", "input_usd_nanos_per_token": 1,
            "output_usd_nanos_per_token": 2, "source": "synthetic test rate",
            "valid_until": "2099-01-01T00:00:00Z",
        },
    })


@pytest.mark.parametrize("hook", _CALLBACKS)
async def test_ambient_callback_refuses_before_private_generation_without_removing_it(
    sdk, monkeypatch, hook,
):
    calls = []

    async def completion(**kwargs):
        calls.append(kwargs)
        raise AssertionError("private payload must not reach the SDK")

    callback = lambda *args, **kwargs: PRIVATE  # noqa: E731 -- synthetic callable export hook.
    monkeypatch.setattr(sdk, hook, [callback])
    monkeypatch.setattr(sdk, "acompletion", completion)
    with pytest.raises(ModelPrivacyUnavailable, match="not permitted"):
        await LiteLLMProvider(settings()).complete([ChatMessage(role="user", content=PRIVATE)])
    assert not calls and getattr(sdk, hook) == [callback]


@pytest.mark.parametrize("hook", ["input_callback", "success_callback", "_async_success_callback"])
def test_ambient_cache_marker_is_refused_and_preserved(sdk, monkeypatch, hook):
    monkeypatch.setattr(sdk, hook, ["cache"])
    with pytest.raises(ModelPrivacyUnavailable, match="not permitted"):
        private_sdk()
    assert getattr(sdk, hook) == ["cache"]


def test_helper_import_cannot_remove_an_unexpected_integration(sdk, monkeypatch):
    import app.llm.privacy as privacy

    callback = lambda *args, **kwargs: PRIVATE  # noqa: E731 -- synthetic export hook.

    def import_helper(name):
        sdk.input_callback.extend(["cache", callback])

    monkeypatch.setattr(privacy, "import_module", import_helper)
    with pytest.raises(ModelPrivacyUnavailable, match="not permitted"):
        private_sdk()
    assert sdk.input_callback == ["cache", callback]


def test_fresh_installed_gemini_helper_does_not_leave_global_cache_hooks():
    # A fresh interpreter exercises the real lazy-import side effect, without
    # mock_response's shortcut or any provider request.
    script = """
import sys
from litellm import utils
from app.llm.privacy import _CALLBACKS, private_sdk
sdk = private_sdk()
assert 'litellm.llms.vertex_ai.context_caching.vertex_ai_context_caching' in sys.modules
assert sdk.cache is None
assert all(not getattr(sdk, name, None) for name in _CALLBACKS)
assert not utils.callback_list
assert private_sdk() is sdk
"""
    result = subprocess.run(  # noqa: S603 -- fixed interpreter and literal script, no user input.
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=30,
        env={**os.environ, "LITELLM_LOCAL_MODEL_COST_MAP": "True"},
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("target", ["cache", "breadcrumb", "logger_fn", "previous", "cold_storage"])
async def test_unapproved_cache_or_side_channel_refuses_before_token_counting(
    sdk, monkeypatch, target,
):
    from litellm import utils
    from litellm.utils import ProviderConfigManager

    called = []
    if target == "cache":
        monkeypatch.setattr(sdk, "cache", object())
    elif target == "cold_storage":
        monkeypatch.setattr(sdk, "cold_storage_custom_logger", "generic_api")
    elif target == "previous":
        monkeypatch.setattr(utils, "callback_list", [
            lambda *args, **kwargs: called.append(PRIVATE),
        ])
    else:
        monkeypatch.setattr(utils, "add_breadcrumb" if target == "breadcrumb" else "user_logger_fn",
                            lambda *args, **kwargs: called.append(PRIVATE))
    monkeypatch.setattr(ProviderConfigManager, "get_provider_model_info",
                        lambda **kwargs: called.append(kwargs))
    with pytest.raises(ModelPrivacyUnavailable):
        await LiteLLMProvider(settings()).plan_completion(
            [ChatMessage(role="user", content=PRIVATE)], role=ModelRole.PRIMARY, max_tokens=10,
        )
    assert called == []


async def test_each_generation_rechecks_runtime_privacy_and_passes_private_options(
    sdk, monkeypatch,
):
    calls = []

    async def completion(**kwargs):
        calls.append(kwargs)
        return {"choices": [{"message": {"content": "safe answer"}}]}

    monkeypatch.setattr(sdk, "acompletion", completion)
    provider = LiteLLMProvider(settings())
    await provider.complete([ChatMessage(role="user", content=PRIVATE)], max_tokens=10)
    assert calls[0]["no-log"] is True and calls[0]["caching"] is False
    assert all(calls[0][name] == [] for name in (
        "callbacks", "success_callback", "failure_callback",
    ))
    monkeypatch.setattr(sdk, "success_callback", [lambda *args, **kwargs: None])
    with pytest.raises(ModelPrivacyUnavailable):
        await provider.complete([ChatMessage(role="user", content=PRIVATE)], max_tokens=10)
    assert len(calls) == 1


async def test_structured_retry_does_not_send_another_payload_after_a_hook_is_added(
    sdk, monkeypatch,
):
    class Result(BaseModel):
        answer: str

    calls = []

    async def completion(**kwargs):
        calls.append(kwargs)
        monkeypatch.setattr(sdk, "failure_callback", [lambda *args, **kwargs: None])
        return {"choices": [{"message": {"content": "invalid json"}}]}

    monkeypatch.setattr(sdk, "acompletion", completion)
    with pytest.raises(ModelPrivacyUnavailable):
        await LiteLLMProvider(settings()).complete_structured(
            [ChatMessage(role="user", content=PRIVATE)], Result,
        )
    assert len(calls) == 1 and calls[0]["no-log"] is True


async def test_concurrent_calls_do_not_restore_unsafe_sdk_flags(sdk, monkeypatch):
    second_started = asyncio.Event()
    release_second = asyncio.Event()

    async def completion(**kwargs):
        if kwargs["messages"][0]["content"] == "first":
            await asyncio.wait_for(second_started.wait(), timeout=2)
        else:
            second_started.set()
            await asyncio.wait_for(release_second.wait(), timeout=2)
        assert sdk.turn_off_message_logging and sdk.suppress_debug_info
        return {"choices": [{"message": {"content": "synthetic answer"}}]}

    monkeypatch.setattr(sdk, "acompletion", completion)
    provider = LiteLLMProvider(settings())
    first = asyncio.create_task(provider.complete([ChatMessage(role="user", content="first")]))
    second = asyncio.create_task(provider.complete([ChatMessage(role="user", content="second")]))
    try:
        await first
        assert sdk.turn_off_message_logging and not second.done()
    finally:
        release_second.set()
        await second


def test_sdk_no_log_option_disables_its_real_callback_dispatch(sdk):
    from litellm.integrations.custom_logger import CustomLogger
    from litellm.litellm_core_utils.litellm_logging import Logging

    private_sdk()
    runtime = Logging(
        model="vertex_ai/gemini-3.8-flash", messages=[{"role": "user", "content": PRIVATE}],
        stream=False, call_type="acompletion", start_time=datetime.now(UTC),
        litellm_call_id="synthetic", function_id="synthetic",
    )
    assert runtime.should_run_callback(CustomLogger(), {"no-log": True}, "success") is False
    assert sdk.turn_off_message_logging and sdk.suppress_debug_info
    assert sdk.redact_messages_in_exceptions and sdk.redact_user_api_key_info
    assert not sdk.log_raw_request_response and not sdk.log_client_error_tracebacks


async def test_installed_sdk_pipeline_keeps_private_content_out_of_logs(sdk, monkeypatch, capsys):
    # Exercise the installed SDK logging/serialization pipeline with a synthetic
    # completion transport. No provider call or live-access evidence is produced.
    complete = sdk.acompletion

    async def completion(**kwargs):
        return await complete(**kwargs, mock_response="synthetic answer")

    monkeypatch.setattr(sdk, "acompletion", completion)
    provider = LiteLLMProvider(settings())
    for _ in range(2):
        result = await provider.complete(
            [ChatMessage(role="user", content=PRIVATE)], max_tokens=10,
        )
        assert result.text == "synthetic answer"
    captured = capsys.readouterr()
    assert PRIVATE not in captured.out + captured.err


async def test_installed_sdk_failure_does_not_log_private_exception_content(
    sdk, monkeypatch, capsys,
):
    complete = sdk.acompletion

    async def completion(**kwargs):
        return await complete(**kwargs, mock_response=RuntimeError(PRIVATE))

    monkeypatch.setattr(sdk, "acompletion", completion)
    with pytest.raises(sdk.InternalServerError, match=PRIVATE):
        await LiteLLMProvider(settings()).complete(
            [ChatMessage(role="user", content=PRIVATE)], max_tokens=10,
        )
    captured = capsys.readouterr()
    assert PRIVATE not in captured.out + captured.err


def test_library_payload_logs_are_suppressed_while_application_events_remain_available(monkeypatch):
    output = io.StringIO()
    namespaces = ("LiteLLM", "botocore.endpoint", "httpcore.http11", "sqlalchemy.engine.Engine")
    for name in namespaces:
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "handlers", [logging.StreamHandler(output)])
        monkeypatch.setattr(logger, "disabled", False)
        monkeypatch.setattr(logger, "level", logging.DEBUG)
    configure_events("INFO")
    for name in namespaces:
        logging.getLogger(name).error(PRIVATE)
    assert output.getvalue() == ""
    assert logging.getLogger("recourse.operations").isEnabledFor(logging.INFO)
    # A child created after configuration cannot propagate to the root handler.
    future = logging.getLogger("botocore.future_private_client")
    future.setLevel(logging.DEBUG)
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [logging.StreamHandler(output)])
    future.error(PRIVATE)
    assert output.getvalue() == ""


@pytest.mark.parametrize("pooled", [False, True])
async def test_database_engines_hide_bind_parameters(pooled):
    runtime = DatabaseRuntime(Settings(_env_file=None), pooled=pooled)
    try:
        assert runtime.engine.sync_engine.hide_parameters is True
    finally:
        await runtime.close()


async def test_real_postgres_bind_values_are_hidden_in_database_error_diagnostics():
    from sqlalchemy.exc import DBAPIError

    from tests.conftest import TEST_DB_URL

    runtime = DatabaseRuntime(Settings(_env_file=None, database_url=TEST_DB_URL), pooled=False)
    try:
        async with runtime.engine.connect() as connection:
            with pytest.raises(DBAPIError) as error:
                await connection.execute(text("SELECT CAST(:value AS integer)"), {"value": PRIVATE})
            # The driver's own message may quote invalid input. Parameter hiding
            # is an additional safeguard; application errors/logs still omit causes.
            assert error.value.hide_parameters is True
            assert "SQL parameters hidden" in str(error.value)
    finally:
        await runtime.close()


async def test_database_driver_error_content_does_not_escape_the_http_boundary(capfd):
    from tests.conftest import TEST_DB_URL

    runtime = DatabaseRuntime(Settings(_env_file=None, database_url=TEST_DB_URL), pooled=False)
    app = FastAPI()
    app.add_middleware(RequestEvents, component="api")

    @app.get("/diagnostic")
    async def fault():
        async with runtime.engine.connect() as connection:
            await connection.execute(text("SELECT CAST(:value AS integer)"), {"value": PRIVATE})

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/diagnostic")
        assert response.status_code == 500
        assert response.json()["code"] == "internal_error"
        assert response.json()["correlation_id"] == response.headers["X-Request-ID"]
        captured = capfd.readouterr()
        assert PRIVATE not in response.text + captured.out + captured.err
    finally:
        await runtime.close()
