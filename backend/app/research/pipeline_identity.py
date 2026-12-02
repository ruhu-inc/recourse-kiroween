"""Content identity of the deployed research pipeline.

The hash is computed from what actually runs: the configured model names, the
prompt texts, and the source of the validator, retrieval, extraction and
orchestration modules. Editing any of them changes the hash, so an advisory
category or legal-agent capability bound to an earlier hash stops admitting
work until someone re-evaluates and re-binds it. Labels such as "prompts-v1"
are not used, because editing a prompt never changes a label.
"""

from __future__ import annotations

import hashlib
import importlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import Settings, get_settings
from app.services.durable_step import hash_payload

PREFIX = "sha256:"

# Modules whose source decides what the pipeline does. Order does not matter;
# each group is hashed as a sorted mapping of module name to source digest.
_VALIDATOR_MODULES = (
    "app.legal.assessment.models",
    "app.legal.assessment.validators",
    "app.legal.assessment.evidence",
    "app.legal.assessment.freshness",
    "app.research.admission",
    "app.research.legal_guard",
    "app.research.release",
    # research-quality checks: quote location, claim support, coverage, specifics.
    "app.research.quotes",
    "app.research.support",
    "app.research.coverage",
    "app.research.specifics",
)
_RETRIEVAL_MODULES = (
    "app.research.retrieval",
    "app.research.queries",
    "app.research.adapter",
)
_EXTRACTION_MODULES = ("app.services.extraction",)
_ORCHESTRATION_MODULES = (
    "app.research.runner",
    "app.research.service",
    "app.research.ledger",
    "app.research.inputs",
    "app.research.planning",
    "app.research.assessing",
    "app.research.repair",
    "app.research.reply",
    "app.research.stored_calls",
    "app.research.document_index",
    "app.research.document_reading",
)

# Settings that change what a run does: the research-quality switches and limits.
# They go into the orchestration digest, so a run with a check on and one with it
# off never share a pipeline hash (research-quality R8.2, R8.3).
_BEHAVIOUR_SETTINGS = (
    "research_whole_document_enabled",
    "research_claim_support_enabled",
    "research_max_repair_rounds",
    "research_max_support_calls",
    "research_max_document_windows",
    "research_document_prompt_chars",
    "research_document_window_chars",
    "research_max_issues",
)


@dataclass(frozen=True)
class PipelineIdentity:
    model_version: str
    prompts_version: str
    validators_version: str
    retrieval_version: str
    extraction_version: str
    orchestration_version: str

    def components(self) -> dict[str, str]:
        return {
            "model_version": self.model_version,
            "prompts_version": self.prompts_version,
            "validators_version": self.validators_version,
            "retrieval_version": self.retrieval_version,
            "extraction_version": self.extraction_version,
            "orchestration_version": self.orchestration_version,
        }

    @property
    def pipeline_hash(self) -> str:
        return hash_payload(self.components())


def _digest(data: bytes) -> str:
    return PREFIX + hashlib.sha256(data).hexdigest()


def _module_source_digest(name: str) -> str:
    module = importlib.import_module(name)
    path = getattr(module, "__file__", None)
    if not path:
        raise RuntimeError(f"pipeline module {name} has no source file")
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _group_digest(names: tuple[str, ...]) -> str:
    return PREFIX + hash_payload({name: _module_source_digest(name) for name in names})


def _prompts_digest() -> str:
    from app.research import assessing, document_reading, planning, repair, support

    return PREFIX + hash_payload({
        "research.planning": planning._SYSTEM,
        "research.assessing": assessing._SYSTEM,
        "research.document_window": document_reading._SYSTEM,
        "research.support": support._SYSTEM,
        "research.repair": repair._SYSTEM,
    })


def _models_digest(primary_model: str, fallback_model: str) -> str:
    return PREFIX + hash_payload({"primary": primary_model, "fallback": fallback_model})


def _behaviour(settings: Settings) -> tuple[tuple[str, object], ...]:
    return tuple((name, getattr(settings, name)) for name in _BEHAVIOUR_SETTINGS)


@lru_cache(maxsize=8)
def _identity_for(
    primary_model: str, fallback_model: str,
    behaviour: tuple[tuple[str, object], ...] = (),
) -> PipelineIdentity:
    orchestration = _group_digest(_ORCHESTRATION_MODULES)
    if behaviour:
        orchestration = PREFIX + hash_payload(
            {"modules": orchestration, "settings": dict(behaviour)})
    return PipelineIdentity(
        model_version=_models_digest(primary_model, fallback_model),
        prompts_version=_prompts_digest(),
        validators_version=_group_digest(_VALIDATOR_MODULES),
        retrieval_version=_group_digest(_RETRIEVAL_MODULES),
        extraction_version=_group_digest(_EXTRACTION_MODULES),
        orchestration_version=orchestration,
    )


def deployed_identity(settings: Settings | None = None) -> PipelineIdentity:
    """The identity of the research pipeline this process is running."""
    settings = settings or get_settings()
    return _identity_for(settings.primary_model, settings.fallback_model, _behaviour(settings))


def deployed_pipeline_hash(settings: Settings | None = None) -> str:
    return deployed_identity(settings).pipeline_hash


def is_content_digest(value: str) -> bool:
    if not value.startswith(PREFIX):
        return False
    hex_part = value[len(PREFIX):]
    return len(hex_part) == 64 and all(c in "0123456789abcdef" for c in hex_part)
