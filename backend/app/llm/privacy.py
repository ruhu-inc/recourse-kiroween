"""Private provider calls cannot inherit ambient content exports or shared caches."""
from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any

from app.core.telemetry import quiet_library_logs
from app.llm.base import ModelPrivacyUnavailable

_CALLBACKS = (
    "callbacks", "input_callback", "success_callback", "failure_callback", "service_callback",
    "audit_log_callbacks", "_async_input_callback", "_async_success_callback",
    "_async_failure_callback", "pre_call_rules", "post_call_rules",
)
_SDK_CACHE_HOOKS = ("input_callback", "success_callback", "_async_success_callback")


def _has_integrations(sdk: ModuleType, utils: ModuleType, *, cache_import: bool = False) -> bool:
    for name in _CALLBACKS:
        hooks = getattr(sdk, name, None)
        if cache_import and name in _SDK_CACHE_HOOKS:
            if hooks and any(type(hook) is not str or hook != "cache" for hook in hooks):
                return True
        elif hooks:
            return True
    return bool(
        sdk.cache is not None or utils.add_breadcrumb is not None
        or utils.user_logger_fn is not None or utils.callback_list
        or sdk.cold_storage_custom_logger is not None
    )


def private_sdk() -> ModuleType:
    import litellm
    from litellm import utils

    quiet_library_logs()
    # These are process-wide privacy restrictions, not temporary changes around
    # an await. Concurrent private requests must never restore unsafe defaults.
    for name, value in {
        "set_verbose": False, "suppress_debug_info": True, "turn_off_message_logging": True,
        "log_raw_request_response": False, "log_client_error_tracebacks": False,
        "redact_messages_in_exceptions": True, "redact_user_api_key_info": True,
        "global_disable_no_log_param": False,
    }.items():
        setattr(litellm, name, value)
    if _has_integrations(litellm, utils):
        # Do not silently remove integrations. Their configuration must be
        # corrected before any private payload is handed to the SDK.
        raise ModelPrivacyUnavailable("Private model callbacks or shared caching are not permitted")
    # The installed Gemini helper constructs a local Cache merely to compute
    # context-cache keys. Its import adds orphan global "cache" hooks despite
    # caching=False. Load it before requests, validate that the SDK added only
    # those markers, and remove them while all real caches remain absent.
    # The initial check above still refuses any ambient cache or integration.
    import_module("litellm.llms.vertex_ai.context_caching.vertex_ai_context_caching")
    if _has_integrations(litellm, utils, cache_import=True):
        raise ModelPrivacyUnavailable("Private model callbacks or shared caching are not permitted")
    for name in _SDK_CACHE_HOOKS:
        hooks = getattr(litellm, name)
        while "cache" in hooks:
            hooks.remove("cache")
    return litellm


def private_options() -> dict[str, Any]:
    return {"no-log": True, "caching": False, "callbacks": [],
            "success_callback": [], "failure_callback": []}
