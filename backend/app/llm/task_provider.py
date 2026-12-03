"""Task-bound model calls with independent, durable budget accounting."""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.llm.base import (
    ChatMessage,
    CompletionPlan,
    ModelBudgetBusy,
    ModelBudgetUnavailable,
    ModelPrivacyUnavailable,
    ModelProvider,
    ModelResult,
    ModelRole,
)
from app.llm.failure import no_execution_code, transient
from app.models.durable import ProcessingJob
from app.services import model_budget

T = TypeVar("T", bound=BaseModel)


class TaskModelProvider:
    def __init__(
        self, provider: ModelProvider, *, sessions: async_sessionmaker[AsyncSession],
        task_id: str, job_id: str, lease_token: int,
        next_call_sequence: int = 0,
        private_builder: bool = False,
        private_translation: bool = False,
        private_conversation: bool = False,
        private_document: bool = False,
    ) -> None:
        self._provider = provider
        # A private chat reply has its own, larger output cap and may be kept
        # when the model stops at that cap (finish_reason "length"). Structured
        # calls on the same provider still need a normal finish.
        self._private_conversation = private_conversation
        self._sessions = sessions
        self._task_id = task_id
        self._job_id = job_id
        self._lease_token = lease_token
        self._private_builder = private_builder
        self._private_translation = private_translation
        # Reading the owner's own documents (app/documents/work.py): an answer
        # with its quotes needs the chat reply's output cap, with a normal finish.
        self._private_document = private_document
        if type(next_call_sequence) is not int or next_call_sequence < 0:
            raise ValueError("invalid model continuation sequence")
        self._sequence = next_call_sequence

    @property
    def next_call_sequence(self) -> int:
        """Application-owned position, saved only by a guarded stage commit."""
        return self._sequence

    def model_for(self, role: ModelRole) -> str:
        return self._provider.model_for(role)

    async def plan_completion(
        self, messages: list[ChatMessage], *, role: ModelRole, max_tokens: int,
    ) -> CompletionPlan:
        return await self._provider.plan_completion(messages, role=role, max_tokens=max_tokens)

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ModelResult:
        return await self._complete(
            messages, role=role, temperature=temperature, max_tokens=max_tokens,
            reply=self._private_conversation,
        )

    async def _complete(
        self,
        messages: list[ChatMessage],
        *,
        role: ModelRole,
        temperature: float,
        max_tokens: int | None,
        reply: bool,
    ) -> ModelResult:
        settings = get_settings()
        output_cap = (
            settings.builder_max_output_tokens
            if self._private_builder
            else settings.translation_max_output_tokens
            if self._private_translation
            else settings.chat_reply_max_output_tokens
            if reply or self._private_document
            else settings.task_max_output_tokens
        )
        if max_tokens is not None:
            if max_tokens <= 0:
                raise ModelBudgetUnavailable("model output allowance must be positive")
            output_cap = min(max_tokens, output_cap)
        call_key = str(self._sequence)
        self._sequence += 1
        input_hash = hashlib.sha256(json.dumps({
            "model": self.model_for(role), "role": role.value, "temperature": temperature,
            "max_tokens": output_cap,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }, sort_keys=True).encode()).hexdigest()
        async with self._sessions() as session:
            if self._private_builder:
                job = await session.get(ProcessingJob, self._job_id)
                if (job is None or job.kind != "professional_builder"
                        or job.builder_generation_id is None):
                    raise ModelBudgetUnavailable("builder response limit needs its private job")
            if self._private_translation:
                job = await session.get(ProcessingJob, self._job_id)
                if job is None or job.kind != "translation" or job.translation_id is None:
                    raise ModelBudgetUnavailable(
                        "translation response limit needs its translation job")
            if self._private_document:
                job = await session.get(ProcessingJob, self._job_id)
                if job is None or job.kind != "document_work" or job.document_work_id is None:
                    raise ModelBudgetUnavailable(
                        "document response limit needs its document work job")
            cached = await model_budget.cached_result(
                session, task_id=self._task_id, job_id=self._job_id, lease_token=self._lease_token,
                call_key=call_key, input_hash=input_hash,
            )
            await session.commit()
        if cached is not None:
            return self._complete_result(cached, keep_cut_short=reply)
        try:
            plan = await self.plan_completion(messages, role=role, max_tokens=output_cap)
        except (ModelBudgetUnavailable, ModelBudgetBusy, ModelPrivacyUnavailable):
            raise
        except Exception as exc:
            if transient(exc):
                # Counting runs no inference and holds no reservation yet, so a
                # throttled or unreachable counter is a wait, not a failed job.
                raise ModelBudgetBusy(
                    "provider token counting is temporarily unavailable", retryable=True,
                ) from exc
            raise ModelBudgetUnavailable("provider token counting failed") from exc
        async with self._sessions() as session:
            reservation = await model_budget.reserve(
                session, task_id=self._task_id, job_id=self._job_id, lease_token=self._lease_token,
                call_key=call_key, input_hash=input_hash, plan=plan,
            )
        try:
            result = await self._provider.complete(
                messages, role=role, temperature=temperature,
                max_tokens=reservation.plan.max_output_tokens,
            )
        except BaseException as exc:
            # A definitive pre-execution rejection releases the reservation so the
            # job can retry. Otherwise the reservation already exists if the
            # process dies here, and even a cancelled await is not proof that the
            # remote provider did no work.
            code = no_execution_code(exc) if isinstance(exc, Exception) else None
            if code is not None:
                await asyncio.shield(self._release(reservation.id, code))
            else:
                await asyncio.shield(self._uncertain(reservation.id))
            raise
        try:
            await asyncio.shield(self._settle(reservation.id, result))
        except BaseException:
            # The provider answered and was paid. If recording that fails or is
            # cancelled, keep the hold visible for repair instead of leaving a
            # plain "reserved" receipt that the next attempt cannot classify.
            await asyncio.shield(self._uncertain(reservation.id))
            raise
        return self._complete_result(result, keep_cut_short=reply)

    async def _settle(self, receipt_id: str, result: ModelResult) -> None:
        async with self._sessions() as session:
            await model_budget.settle(session, receipt_id, result)

    @staticmethod
    def _complete_result(result: ModelResult, *, keep_cut_short: bool = False) -> ModelResult:
        if keep_cut_short and result.finish_reason == "length" and result.text.strip():
            return result
        if result.finish_reason != "stop":
            raise ModelBudgetUnavailable("model did not finish normally; usage and draft retained")
        return result

    async def _release(self, receipt_id: str, error_code: str) -> None:
        try:
            async with self._sessions() as session:
                await model_budget.release_unexecuted(session, receipt_id, error_code=error_code)
        except Exception:
            # Releasing quota must never be guessed: keep the whole reservation.
            await self._uncertain(receipt_id)

    async def _uncertain(self, receipt_id: str) -> None:
        async with self._sessions() as session:
            await model_budget.uncertain(session, receipt_id, error_code="provider_outcome_unknown")

    async def complete_structured(
        self, messages: list[ChatMessage], schema: type[T], *, role: ModelRole = ModelRole.PRIMARY,
        temperature: float = 0.0,
    ) -> T:
        # Count the schema as ordinary prompt text. The provider counter cannot
        # reliably count every provider's response_format framing, so this path
        # uses schema instructions plus deterministic validation. Each retry is
        # a separately reserved call to the same configured model.
        current = [ChatMessage(role="system", content=(
            "Return only a JSON value matching this JSON Schema:\n"
            + json.dumps(schema.model_json_schema(), sort_keys=True)
        )), *messages]
        for attempt in range(3):
            result = await self._complete(
                current, role=role, temperature=temperature, max_tokens=None, reply=False,
            )
            try:
                return schema.model_validate_json(result.text)
            except ValidationError as exc:
                if attempt == 2:
                    raise
                errors = json.dumps(exc.errors(include_input=False, include_url=False), default=str)
                current = [*current, ChatMessage(role="assistant", content=result.text),
                           ChatMessage(role="user", content=(
                               "Correct these validation errors and return only JSON:\n"
                               + errors))]
        raise AssertionError("structured retry bound was not enforced")
