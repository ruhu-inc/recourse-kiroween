"""Translating text in a chat (.kiro/drafts/multilingual, Requirement 11).

Signed-in people only. The API stores the request and wakes a worker; the model
call runs there under the person's task budget. A translation is a cache for an
exact text and target language: asking again returns it without a new call.
"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import TranslationRequest, TranslationView
from app.core.auth import Principal, get_principal, sign_in_required
from app.core.problem import Problem, conflict, not_found
from app.db.session import get_session
from app.models.translation import Translation
from app.services import inquiry_service, languages, task_service, translation_work
from app.workers import dispatch as dispatch_svc

router = APIRouter(prefix="/v1", tags=["translations"])


def _signed_in(principal: Principal) -> None:
    # Guests never reach here (get_principal allows them only the guest
    # endpoints); this keeps the rule if that list ever grows.
    if principal.is_guest:
        raise sign_in_required("account_needed", "Sign in to translate")


async def _view(session: AsyncSession, row: Translation) -> TranslationView:
    state, code = row.state, row.error_code
    if state in ("queued", "running") and await translation_work.active_job(
            session, row.id) is None:
        # Its task was stopped before it finished: the original stays shown.
        state, code = "failed", translation_work.FAILED
    done = state == "done"
    return TranslationView(
        id=row.id, state=state, target_language=row.target_language,
        source_language=row.source_language if done else None,
        text=row.translated_text if done else None,
        same_language=done and row.source_language == row.target_language,
        error_code=code if state == "failed" else None,
    )


@router.post("/translations", response_model=TranslationView)
async def translate(
    body: TranslationRequest,
    response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    dispatcher: dispatch_svc.WorkerDispatcher | None = Depends(dispatch_svc.get_dispatcher),
) -> TranslationView:
    _signed_in(principal)
    target = body.target_language.strip().lower()
    if target not in languages.chat_ready_codes():
        raise Problem(422, "language_not_chat_ready",
                      "Translation into this language isn't available yet",
                      params={"language": target})
    try:
        row, job = await translation_work.enqueue(
            session, inquiry_id=body.matter_id, owner_user_id=principal.user_id,
            source=body.text, target_language=target,
            client_request_id=body.client_request_id,
        )
    except inquiry_service.OwnershipError as exc:
        raise not_found() from exc
    except task_service.TaskStateError as exc:
        raise conflict("translation_conflict", str(exc)) from exc
    view = await _view(session, row)
    if job is not None:
        await dispatch_svc.dispatch_job(session, dispatcher, job.id)
        response.status_code = 202
    return view


@router.get("/translations/{translation_id}", response_model=TranslationView)
async def get_translation(
    translation_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> TranslationView:
    _signed_in(principal)
    row = await session.get(Translation, translation_id)
    if row is None or row.owner_user_id != principal.user_id:
        raise not_found()
    return await _view(session, row)
