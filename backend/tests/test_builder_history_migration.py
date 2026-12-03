"""Old builder decisions are rewritten as events (e8b1d4f2c703), and restored on downgrade."""
import importlib.util
from pathlib import Path

_PATH = (Path(__file__).resolve().parent.parent / "app/db/migrations/versions"
         / "e8b1d4f2c703_builder_history_decisions_as_events.py")
_spec = importlib.util.spec_from_file_location("history_migration", _PATH)
assert _spec is not None and _spec.loader is not None
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)


def test_generated_decision_lines_become_events_and_owner_words_are_left_alone():
    cases = {
        "Confirm proposed workflow change.": "You confirmed the workflow change.",
        "Confirm proposed service mode change.": "You confirmed the service enquiries change.",
        "Confirm proposed review_mode change.": "You confirmed the case-specific requests change.",
        "Discard proposed intake change.": "You discarded the intake questions change.",
        "Withdraw requirement: Quote the fee.": "You withdrew: Quote the fee.",
    }
    for old, new in cases.items():
        entry = {"role": "owner", "actor_id": "u1", "text": old, "requirement": {"field": "x"}}
        event = migration._as_event(entry)
        assert event == {**entry, "role": "event", "text": new, "migrated_from": old}
        assert migration._restore(event) == entry
    for untouched in ("Confirm my fee please.", "automatic", "Withdraw requirement: "):
        assert migration._as_event({"role": "owner", "text": untouched}) is None
    builder_line = {"role": "builder", "text": "Confirm proposed workflow change."}
    assert migration._as_event(builder_line) is None
    # Events written by the app itself (no migrated_from) are never "restored".
    own_event = {"role": "event", "text": "You confirmed the purpose change."}
    assert migration._restore(own_event) is None
