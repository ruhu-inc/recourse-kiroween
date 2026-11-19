"""Permission-filtered cross-session memory retrieval and separated context assembly (R11, R09.3).

Retrieval enforces two permission gates (Requirement 21.1, 21.2):
1. Before search: SQL WHERE clause restricts owner, permitted memory classes,
   matter partition, counterpart scope, ``state = 'active'``, applicable date
   and review expiry. Post-generation redaction is never used for isolation.
2. Before serving: every ranked candidate is re-verified against current owner,
   partition, active state, retention state and date bounds.

Ranking fuses three signals via Reciprocal Rank Fusion (Requirement 21.4):
- Cosine similarity over revision-matched ``memory_embeddings`` (pgvector/JSON);
- BM25 keyword scoring over the permission-filtered candidate set;
- Entity match on controlled keys and normalised entity tokens.
For current-state questions (same matter + key), the most recent confirmed
instance wins.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import ChatMessage
from app.memory.store import (
    CLIENT_VISIBLE_CLASSES,
    get_cross_session_preference_enabled,
)
from app.models.inquiry import Inquiry
from app.models.memory import AgentMemoryItem, MemoryEmbedding
from app.services import inquiry_service

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_RRF_K = 60.0
_BM25_K1 = 1.5
_BM25_B = 0.75


@dataclass(frozen=True)
class RetrievalScope:
    """Explicit permission & partition scope derived at run start (Requirement 21.1)."""

    principal_user_id: str
    purpose: str
    permitted_classes: tuple[str, ...] = ("matter", "profile")
    matter_id: str | None = None
    task_id: str | None = None
    counterpart_agent_id: str | None = None
    query_text: str = ""
    query_embedding: tuple[float, ...] | list[float] | None = None
    entities: tuple[str, ...] = ()
    allowed_sensitivities: tuple[str, ...] = ("ordinary", "sensitive")
    limit: int = 20
    now: datetime | None = None


@dataclass(frozen=True)
class RetrievedMemory:
    item: AgentMemoryItem
    score: float
    cosine_score: float
    bm25_score: float
    entity_score: float


@dataclass(frozen=True)
class SeparatedContext:
    """Four-group labelled context keeping origins strictly apart (Requirement 15.7)."""

    history: list[ChatMessage]
    user_assertions: list[dict[str, Any]] = field(default_factory=list)
    peer_claims: list[dict[str, Any]] = field(default_factory=list)
    legal_sources: list[dict[str, Any]] = field(default_factory=list)
    agent_suggestions: list[dict[str, Any]] = field(default_factory=list)


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _item_text(item: AgentMemoryItem) -> str:
    parts = [item.key or "", item.value or ""]
    if item.payload:
        try:
            data = json.loads(item.payload)
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, str):
                        parts.append(f"{k} {v}")
        except (TypeError, ValueError):
            pass
    return " ".join(p for p in parts if p)


def _cosine_similarity(a: list[float] | tuple[float, ...], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _bm25_scores(query_tokens: list[str], docs: list[list[str]]) -> list[float]:
    if not query_tokens or not docs:
        return [0.0] * len(docs)
    n_docs = len(docs)
    avg_len = sum(len(d) for d in docs) / max(n_docs, 1)
    df: Counter[str] = Counter()
    for doc in docs:
        for tok in set(doc):
            df[tok] += 1

    scores: list[float] = []
    for doc in docs:
        tf = Counter(doc)
        dl = len(doc)
        score = 0.0
        for q in query_tokens:
            freq = tf.get(q, 0)
            if freq == 0:
                continue
            n_q = df.get(q, 0)
            idf = math.log((n_docs - n_q + 0.5) / (n_q + 0.5) + 1.0)
            denom = freq + _BM25_K1 * (1.0 - _BM25_B + _BM25_B * (dl / max(avg_len, 1.0)))
            score += idf * (freq * (_BM25_K1 + 1.0)) / denom
        scores.append(score)
    return scores


def _entity_score(item: AgentMemoryItem, entities: tuple[str, ...]) -> float:
    if not entities:
        return 0.0
    haystack = _item_text(item).lower()
    key_norm = (item.key or "").strip().lower()
    hits = 0.0
    for ent in entities:
        norm = ent.strip().lower()
        if not norm:
            continue
        if key_norm == norm:
            hits += 2.0
        elif norm in haystack:
            hits += 1.0
    return hits


def _effective_classes(
    scope: RetrievalScope, *, profile_enabled: bool,
) -> tuple[str, ...]:
    allowed: list[str] = []
    for cls in scope.permitted_classes:
        if cls == "professional_knowledge":
            # Professional knowledge is never retrieved for a client principal/matter.
            if scope.purpose == "professional_agent_runtime" and scope.matter_id is None:
                allowed.append(cls)
            continue
        if cls not in CLIENT_VISIBLE_CLASSES:
            continue
        if cls == "profile" and not profile_enabled:
            continue
        if cls == "matter" and scope.matter_id is None:
            # Never search across unrelated matters without an explicit matter scope.
            continue
        allowed.append(cls)
    return tuple(dict.fromkeys(allowed))


def _passes_serve_check(
    item: AgentMemoryItem,
    scope: RetrievalScope,
    effective_classes: tuple[str, ...],
    now: datetime,
) -> bool:
    if item.owner_user_id != scope.principal_user_id:
        return False
    if item.memory_class not in effective_classes:
        return False
    if item.state != "active" or item.retention_state == "erased":
        return False
    if item.sensitivity not in scope.allowed_sensitivities:
        return False
    if item.applicable_date is not None and item.applicable_date > now:
        return False
    if item.review_by is not None and item.review_by <= now:
        return False
    if item.memory_class == "matter" and item.inquiry_id != scope.matter_id:
        return False
    if (scope.counterpart_agent_id is not None
            and item.attributed_to_agent_id not in (None, scope.counterpart_agent_id)):
        return False
    return True


async def retrieve_memories(
    session: AsyncSession,
    scope: RetrievalScope,
) -> list[RetrievedMemory]:
    """Permission-filtered, three-signal fused memory retrieval (Requirement 21)."""
    now = scope.now or datetime.now(UTC)
    profile_enabled = await get_cross_session_preference_enabled(
        session, user_id=scope.principal_user_id,
    )
    effective = _effective_classes(scope, profile_enabled=profile_enabled)
    if not effective:
        return []

    # Respect matter-level exclusion from long-term semantic memory for vector hits.
    matter_ltm_excluded = False
    if scope.matter_id is not None:
        matter = await session.get(Inquiry, scope.matter_id, populate_existing=True)
        if matter is None or matter.owner_user_id != scope.principal_user_id:
            return []
        matter_ltm_excluded = bool(matter.exclude_from_long_term_memory)

    # Gate 1 (BEFORE search): permission & partition filter in SQL.
    class_filters: list[Any] = []
    for cls in effective:
        if cls == "matter":
            class_filters.append(
                (AgentMemoryItem.memory_class == "matter")
                & (AgentMemoryItem.inquiry_id == scope.matter_id)
            )
        elif cls == "profile":
            class_filters.append(
                (AgentMemoryItem.memory_class == "profile")
                & (AgentMemoryItem.inquiry_id.is_(None))
            )
        elif cls == "source":
            if scope.matter_id is not None:
                class_filters.append(
                    (AgentMemoryItem.memory_class == "source")
                    & (AgentMemoryItem.inquiry_id == scope.matter_id)
                )
            else:
                class_filters.append(AgentMemoryItem.memory_class == "source")
        elif cls == "task":
            if scope.matter_id is not None:
                class_filters.append(
                    (AgentMemoryItem.memory_class == "task")
                    & (AgentMemoryItem.inquiry_id == scope.matter_id)
                )
            else:
                class_filters.append(AgentMemoryItem.memory_class == "task")
        else:
            class_filters.append(AgentMemoryItem.memory_class == cls)

    stmt = (
        select(AgentMemoryItem)
        .where(
            AgentMemoryItem.owner_user_id == scope.principal_user_id,
            or_(*class_filters),
            AgentMemoryItem.state == "active",
            AgentMemoryItem.retention_state != "erased",
            AgentMemoryItem.sensitivity.in_(scope.allowed_sensitivities),
            or_(
                AgentMemoryItem.applicable_date.is_(None),
                AgentMemoryItem.applicable_date <= now,
            ),
            or_(
                AgentMemoryItem.review_by.is_(None),
                AgentMemoryItem.review_by > now,
            ),
        )
        .order_by(AgentMemoryItem.created_at.desc(), AgentMemoryItem.revision.desc())
    )
    if scope.counterpart_agent_id is not None:
        stmt = stmt.where(
            or_(
                AgentMemoryItem.attributed_to_agent_id.is_(None),
                AgentMemoryItem.attributed_to_agent_id == scope.counterpart_agent_id,
            )
        )
    candidates = list((await session.execute(stmt)).scalars().all())
    if not candidates:
        return []

    # Load revision-matched embeddings (stale revisions are ignored).
    emb_by_item: dict[str, list[float]] = {}
    if scope.query_embedding and not matter_ltm_excluded:
        embs = (await session.execute(
            select(MemoryEmbedding).where(
                MemoryEmbedding.item_id.in_([c.id for c in candidates])
            )
        )).scalars().all()
        rev_map = {c.id: c.revision for c in candidates}
        for e in embs:
            if e.item_revision == rev_map.get(e.item_id):
                try:
                    vec = json.loads(e.vector_json)
                    if isinstance(vec, list):
                        emb_by_item[e.item_id] = [float(x) for x in vec]
                except (TypeError, ValueError):
                    pass

    # Compute three signals.
    q_tokens = _tokenize(scope.query_text)
    docs = [_tokenize(_item_text(c)) for c in candidates]
    bm25 = _bm25_scores(q_tokens, docs)
    cos = [
        _cosine_similarity(scope.query_embedding, emb_by_item[c.id])
        if scope.query_embedding and c.id in emb_by_item
        else 0.0
        for c in candidates
    ]
    ent = [_entity_score(c, scope.entities) for c in candidates]

    def _ranks(values: list[float]) -> dict[int, int]:
        order = sorted(
            [i for i, v in enumerate(values) if v > 0.0],
            key=lambda i: values[i],
            reverse=True,
        )
        return {idx: rank + 1 for rank, idx in enumerate(order)}

    r_cos = _ranks(cos)
    r_bm25 = _ranks(bm25)
    r_ent = _ranks(ent)

    scored: list[RetrievedMemory] = []
    for i, item in enumerate(candidates):
        rrf = 0.0
        if i in r_cos:
            rrf += 1.0 / (_RRF_K + r_cos[i])
        if i in r_bm25:
            rrf += 1.0 / (_RRF_K + r_bm25[i])
        if i in r_ent:
            rrf += 1.0 / (_RRF_K + r_ent[i])
        scored.append(RetrievedMemory(
            item=item,
            score=rrf,
            cosine_score=cos[i],
            bm25_score=bm25[i],
            entity_score=ent[i],
        ))

    # For current-state questions (same matter + key), newest confirmed wins.
    newest_by_key: dict[tuple[str, str | None, str], RetrievedMemory] = {}
    unkeyed: list[RetrievedMemory] = []
    for entry in scored:
        it = entry.item
        if it.key:
            bucket = (it.memory_class, it.inquiry_id, it.key)
            prev = newest_by_key.get(bucket)
            if prev is None or (it.created_at, it.revision) > (
                prev.item.created_at, prev.item.revision,
            ):
                newest_by_key[bucket] = entry
        else:
            unkeyed.append(entry)

    merged = [*newest_by_key.values(), *unkeyed]
    merged.sort(
        key=lambda m: (m.score, m.item.created_at, m.item.revision),
        reverse=True,
    )

    # Gate 2 (BEFORE serving): re-check permission and state on every item.
    served: list[RetrievedMemory] = []
    for entry in merged:
        if _passes_serve_check(entry.item, scope, effective, now):
            served.append(entry)
            if len(served) >= scope.limit:
                break
    return served


async def assemble_separated_context(
    session: AsyncSession,
    *,
    inquiry_id: str,
    owner_user_id: str,
    before_seq: int | None = None,
) -> SeparatedContext:
    """Assemble bounded context with strict origin separation (Requirement 15.7).

    Keeps four labelled groups apart so a model never treats a peer claim,
    legal source hint, or agent suggestion as a confirmed user assertion.
    """
    await inquiry_service._load_owned(session, inquiry_id, owner_user_id)
    history = await inquiry_service.conversation_context(
        session, inquiry_id=inquiry_id, owner_user_id=owner_user_id, before_seq=before_seq,
    )
    items = (await session.execute(
        select(AgentMemoryItem).where(
            AgentMemoryItem.owner_user_id == owner_user_id,
            AgentMemoryItem.inquiry_id == inquiry_id,
            AgentMemoryItem.state.in_(("active", "candidate")),
            AgentMemoryItem.retention_state != "erased",
        ).order_by(AgentMemoryItem.created_at, AgentMemoryItem.id)
    )).scalars().all()

    user_assertions: list[dict[str, Any]] = []
    peer_claims: list[dict[str, Any]] = []
    legal_sources: list[dict[str, Any]] = []
    agent_suggestions: list[dict[str, Any]] = []

    for item in items:
        if item.memory_class == "source" and item.state == "active":
            meta = json.loads(item.payload or "{}")
            legal_sources.append({
                "id": item.id,
                "source_identity": meta.get("source_identity", item.key),
                "source_version": meta.get("source_version"),
                "currentness_state": meta.get("currentness_state"),
                "quotation_allowed": bool(meta.get("quotation_allowed", False)),
                "excerpt": item.value,
                "requires_fresh_check": True,
            })
        elif item.origin == "peer_claim":
            peer_claims.append({
                "id": item.id,
                "key": item.key,
                "value": item.value,
                "attributed_to_agent_id": item.attributed_to_agent_id,
                "confirmation_state": item.confirmation_state,
                "source_quote": item.source_quote,
            })
        elif item.state == "active" and item.confirmation_state == "confirmed":
            user_assertions.append({
                "id": item.id,
                "key": item.key,
                "value": item.value,
                "origin": item.origin,
                "revision": item.revision,
            })
        elif item.state == "candidate":
            agent_suggestions.append({
                "id": item.id,
                "key": item.key,
                "value": item.value,
                "origin": item.origin,
                "source_quote": item.source_quote,
            })

    return SeparatedContext(
        history=history,
        user_assertions=user_assertions,
        peer_claims=peer_claims,
        legal_sources=legal_sources,
        agent_suggestions=agent_suggestions,
    )
