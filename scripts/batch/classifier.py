"""
Batch classifier: identify high-value claims (decisions, questions) from extraction output.

Runs after curate, before plan. Uses extraction model (Haiku) for cost efficiency.
Results go into staging/<batch>/classify/ and are referenced in update-plan.json
as decision_proposals_detail and question_proposals.

Does NOT write to wiki/. Results require explicit user confirmation.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .models import Claim, Locator, SourceExtraction
from .state import BatchState

_HIGH_VALUE_KINDS = {"decision", "requirement", "risk", "uncertainty"}
_DECISION_KINDS = {"decision", "requirement"}
_QUESTION_KINDS = {"uncertainty", "risk"}


class HighValueClaim(BaseModel):
    claim_id: str  # format: "<source_key>:c<index>"
    source_key: str
    kind: Literal["decision", "requirement", "risk", "question"]
    text: str
    locator: Locator
    participants: list[str] = Field(default_factory=list)
    context_date: str | None = None
    proposed_page_type: Literal["decision", "question"]
    proposed_slug: str
    confidence: Literal["high", "medium", "low"]


class ClassificationResult(BaseModel):
    items: list[HighValueClaim] = Field(default_factory=list)


def _slugify(text: str) -> str:
    """Convert text to a wiki-compatible slug."""
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = nfkd.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_str.lower()).strip("-")
    return slug[:60]  # cap length


def _has_locator(locator: Locator) -> bool:
    """Return True if the locator has at least one usable position."""
    return bool(
        locator.timestamp_start
        or locator.line_start is not None
        or locator.speaker
    )


def _claim_confidence(claim: Claim, extraction: SourceExtraction) -> Literal["high", "medium", "low"]:
    """Estimate confidence for a proposed decision/question page."""
    has_locator = _has_locator(claim.locator)
    has_speaker = bool(claim.locator.speaker)
    has_participants = bool(extraction.participants)
    # High: locator + speaker or multiple participants
    if has_locator and (has_speaker or has_participants):
        return "high"
    # Medium: locator but no speaker
    if has_locator:
        return "medium"
    return "low"


def _propose_slug(kind: str, claim: Claim, source_key: str) -> str:
    """Generate a proposed slug for the new page."""
    prefix = "decision" if kind in _DECISION_KINDS else "question"
    text_slug = _slugify(claim.text)[:40]
    return f"{prefix}-{text_slug}" if text_slug else f"{prefix}-{source_key}"


def _meets_minimum_rules(claim: Claim, extraction: SourceExtraction) -> bool:
    """
    Minimum rules for proposing a decision page:
    - Has a locator (timestamp or line)
    - Has at least one participant OR a temporal context in the extraction
    """
    if not _has_locator(claim.locator):
        return False
    has_participant = bool(claim.locator.speaker or extraction.participants)
    has_date = bool(extraction.source_date)
    return has_participant or has_date


def classify_high_value_claims(
    state: BatchState,
    vault_root: Path,
) -> ClassificationResult:
    """
    Classify high-value claims (decisions, requirements, risks, uncertainties)
    from all extraction outputs in the batch.

    Reads from staging/<batch>/extraction/*.json (post-extraction, pre-normalization).
    Returns a ClassificationResult — does NOT write anything to wiki/.
    """
    extraction_dir = state.batch_dir / "extraction"
    normalized_dir = state.batch_dir / "normalized"
    result_items: list[HighValueClaim] = []

    for item in state.items:
        if item.status in ("skipped_duplicate", "changed-source", "failed_extraction"):
            continue

        # Prefer normalized, fall back to raw extraction
        norm_path = normalized_dir / f"{item.source_key}.json"
        extr_path = extraction_dir / f"{item.source_key}.json"
        json_path = norm_path if norm_path.exists() else (extr_path if extr_path.exists() else None)
        if json_path is None:
            continue

        try:
            extraction = SourceExtraction.model_validate_json(
                json_path.read_text(encoding="utf-8")
            )
        except Exception:
            continue

        for idx, claim in enumerate(extraction.claims):
            if claim.kind not in _HIGH_VALUE_KINDS:
                continue

            if claim.kind in _DECISION_KINDS:
                if not _meets_minimum_rules(claim, extraction):
                    continue
                page_type: Literal["decision", "question"] = "decision"
                normalized_kind: Literal["decision", "requirement", "risk", "question"] = claim.kind  # type: ignore[assignment]
            else:
                # risk/uncertainty → question page
                page_type = "question"
                normalized_kind = "question"  # type: ignore[assignment]

            claim_id = f"{item.source_key}:c{idx:04d}"
            proposed_slug = _propose_slug(claim.kind, claim, item.source_key)
            confidence = _claim_confidence(claim, extraction)

            participants = list(extraction.participants)
            if claim.locator.speaker and claim.locator.speaker not in participants:
                participants.append(claim.locator.speaker)

            result_items.append(
                HighValueClaim(
                    claim_id=claim_id,
                    source_key=item.source_key,
                    kind=normalized_kind,
                    text=claim.text,
                    locator=claim.locator,
                    participants=participants,
                    context_date=extraction.source_date,
                    proposed_page_type=page_type,
                    proposed_slug=proposed_slug,
                    confidence=confidence,
                )
            )

    return ClassificationResult(items=result_items)


def save_classification(result: ClassificationResult, state: BatchState) -> Path:
    """Save classification results to staging/<batch>/classify/result.json."""
    classify_dir = state.batch_dir / "classify"
    classify_dir.mkdir(parents=True, exist_ok=True)
    out_path = classify_dir / "result.json"
    out_path.write_text(
        result.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return out_path


def load_classification(state: BatchState) -> ClassificationResult | None:
    """Load saved classification results, or None if not yet run."""
    out_path = state.batch_dir / "classify" / "result.json"
    if not out_path.exists():
        return None
    try:
        return ClassificationResult.model_validate_json(out_path.read_text(encoding="utf-8"))
    except Exception:
        return None
