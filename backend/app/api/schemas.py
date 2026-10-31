"""API request/response schemas. Distinct from ORM models and LLM output models.

Response schemas distinguish lifecycle states (draft/sent/delivered/...) and never
leak storage keys or other users' data.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class CoverageResponse(BaseModel):
    jurisdictions: list[str]
    topics: list[str]
    languages: list[str]
    note: str


class CreateInquiryRequest(BaseModel):
    jurisdiction: str | None = None
    topic: str | None = None
    conversation_language: str = "en"
    desired_outcome: str | None = None


class FactView(BaseModel):
    id: str
    key: str
    value: str
    origin: str
    confirmation_state: str
    version: int


class InquiryResponse(BaseModel):
    id: str
    jurisdiction: str | None
    topic: str | None
    conversation_language: str
    desired_outcome: str | None
    status: str
    revision: int


class InquirySummaryResponse(BaseModel):
    inquiry: InquiryResponse
    confirmed_facts: list[FactView]
    open_questions: list[FactView] = Field(
        default_factory=list, description="candidate facts awaiting confirmation"
    )


class AddFactRequest(BaseModel):
    key: str
    value: str
    origin: str = "user_assertion"


class CorrectFactRequest(BaseModel):
    new_value: str
