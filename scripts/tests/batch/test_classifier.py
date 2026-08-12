"""Tests for scripts/batch/classifier.py."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from scripts.batch.models import Claim, Locator, SourceExtraction
from scripts.batch.classifier import (
    ClassificationResult,
    HighValueClaim,
    classify_high_value_claims,
    _has_locator,
    _meets_minimum_rules,
    _slugify,
    save_classification,
    load_classification,
)


def _make_state(tmp_path: Path, items_data: list[dict]) -> "BatchState":
    """Create a minimal BatchState for testing."""
    import json
    from scripts.batch.state import BatchState, BatchItem

    batch_dir = tmp_path / "staging" / "test-batch"
    batch_dir.mkdir(parents=True)
    state = BatchState(
        batch_id="test-batch",
        batch_dir=batch_dir,
        extraction_model="claude-haiku-test",
        resolution_model="claude-sonnet-test",
        curation_model="claude-sonnet-test",
    )
    for d in items_data:
        state.items.append(BatchItem(**d))
    return state


def _write_extraction(batch_dir: Path, source_key: str, extraction: SourceExtraction) -> None:
    extr_dir = batch_dir / "extraction"
    extr_dir.mkdir(parents=True, exist_ok=True)
    (extr_dir / f"{source_key}.json").write_text(
        extraction.model_dump_json(), encoding="utf-8"
    )


def _make_decision_extraction(source_key: str) -> SourceExtraction:
    return SourceExtraction(
        title="Meeting: Architecture Review",
        participants=["Alice", "Bob"],
        source_date="2026-07-14",
        factual_summary="Team decided to use Kubernetes for container orchestration.",
        claims=[
            Claim(
                text="The team will migrate to Kubernetes for orchestration.",
                kind="decision",
                locator=Locator(timestamp_start="00:05:00", speaker="Alice"),
            ),
            Claim(
                text="The system supports REST APIs.",
                kind="fact",
                locator=Locator(line_start=10, line_end=12),
            ),
        ],
    )


def test_classifier_identifies_decision_claims(tmp_path: Path) -> None:
    state = _make_state(tmp_path, [
        {"source_key": "meeting-001", "custom_id": "c1", "files": [], "sha256": "abc", "status": "normalized"}
    ])
    extraction = _make_decision_extraction("meeting-001")
    _write_extraction(state.batch_dir, "meeting-001", extraction)

    result = classify_high_value_claims(state, tmp_path)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.source_key == "meeting-001"
    assert item.kind == "decision"
    assert item.proposed_page_type == "decision"
    assert item.claim_id.startswith("meeting-001:c")


def test_classifier_rejects_claims_without_locator(tmp_path: Path) -> None:
    state = _make_state(tmp_path, [
        {"source_key": "meeting-002", "custom_id": "c2", "files": [], "sha256": "def", "status": "normalized"}
    ])
    extraction = SourceExtraction(
        title="Meeting: No Locators",
        participants=[],
        source_date=None,
        factual_summary="Some decisions were made.",
        claims=[
            Claim(
                text="The team decided to use Postgres.",
                kind="decision",
                locator=Locator(),  # no timestamp, no line, no speaker
            ),
        ],
    )
    _write_extraction(state.batch_dir, "meeting-002", extraction)

    result = classify_high_value_claims(state, tmp_path)
    # Decision with no locator + no participants should be rejected
    assert len(result.items) == 0


def test_classifier_uncertainty_becomes_question(tmp_path: Path) -> None:
    state = _make_state(tmp_path, [
        {"source_key": "meeting-003", "custom_id": "c3", "files": [], "sha256": "ghi", "status": "normalized"}
    ])
    extraction = SourceExtraction(
        title="Meeting: Open Questions",
        participants=["Carlos"],
        source_date="2026-07-15",
        factual_summary="Open question about database choice.",
        claims=[
            Claim(
                text="It's unclear whether we should use MongoDB or Postgres.",
                kind="uncertainty",
                locator=Locator(timestamp_start="00:10:00", speaker="Carlos"),
            ),
        ],
    )
    _write_extraction(state.batch_dir, "meeting-003", extraction)

    result = classify_high_value_claims(state, tmp_path)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.proposed_page_type == "question"
    assert item.kind == "question"


def test_classifier_skips_duplicate_items(tmp_path: Path) -> None:
    state = _make_state(tmp_path, [
        {"source_key": "meeting-004", "custom_id": "c4", "files": [], "sha256": "jkl",
         "status": "skipped_duplicate"}
    ])
    result = classify_high_value_claims(state, tmp_path)
    assert len(result.items) == 0


def test_save_and_load_classification(tmp_path: Path) -> None:
    state = _make_state(tmp_path, [
        {"source_key": "meeting-005", "custom_id": "c5", "files": [], "sha256": "mno", "status": "normalized"}
    ])
    extraction = _make_decision_extraction("meeting-005")
    _write_extraction(state.batch_dir, "meeting-005", extraction)

    result = classify_high_value_claims(state, tmp_path)
    save_classification(result, state)

    loaded = load_classification(state)
    assert loaded is not None
    assert len(loaded.items) == len(result.items)
    assert loaded.items[0].claim_id == result.items[0].claim_id


def test_has_locator_checks_all_fields() -> None:
    assert _has_locator(Locator(timestamp_start="00:05:00")) is True
    assert _has_locator(Locator(line_start=10)) is True
    assert _has_locator(Locator(speaker="Alice")) is True
    assert _has_locator(Locator()) is False


def test_slugify_handles_unicode() -> None:
    slug = _slugify("Será migrado para Kubernetes")
    assert "sera" in slug
    assert "kubernetes" in slug
    assert " " not in slug
