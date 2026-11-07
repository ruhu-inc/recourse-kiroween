"""Strict progress schema for exact human review decisions, never a release grant."""
from typing import Any

from app.models.durable import ApplicationStepCommit, AuthorityDecision
from app.models.network import HumanReview


def receipt_valid(
    step: ApplicationStepCommit, decision: AuthorityDecision, snapshot: dict[str, Any],
    authority: Any, review: HumanReview | None,
) -> bool:
    if (review is None or step.review_id != review.id or step.task_id != review.task_id
            or step.step_id != "human.review:" + review.id
            or decision.action_type != "human_review_decision"
            or decision.actor_agent_id != review.reviewer_agent_id
            or not isinstance(authority, dict)
            or authority.get("schema") != "human-review-authority-v1"
            or authority.get("review_id") != review.id
            or authority.get("actor_user_id") != review.decided_by_user_id
            or authority.get("actor_agent_id") != review.reviewer_agent_id
            or authority.get("review_state") != snapshot.get("state")
            or authority.get("configuration_id") != review.configuration_id
            or authority.get("configuration_hash") != review.configuration_hash
            or authority.get("prepared_input_hash") != review.input_hash
            or authority.get("content_hash") != review.content_hash
            or authority.get("recipient_agent_id") != review.recipient_agent_id
            or snapshot.get("schema") != "human-review-commit-v1"
            or snapshot.get("review_id") != review.id
            or set(snapshot) != {"schema", "review_id", "state", "sent_message_id", "result_hash"}):
        return False
    approved = snapshot["state"] == "approved"
    effects = ["record_reviewed_reply"] if approved else ["record_review_decision"]
    return (
        snapshot["state"] in ("approved", "rejected", "invalidated")
        and decision.decision == ("allow" if approved else "deny")
        and authority.get("permitted_effects") == effects
        and (isinstance(snapshot["sent_message_id"], str) if approved
             else snapshot["sent_message_id"] is None)
        and snapshot["sent_message_id"] == review.sent_message_id
    )
