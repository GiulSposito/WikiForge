"""Tests for the 'explain' subcommand of batch_ingest.py."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
import yaml


def _write_page(path: Path, fm: dict, body: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "---\n" + yaml.dump(fm, allow_unicode=True) + "---\n" + body
    path.write_text(content, encoding="utf-8")


def _write_extraction(provenance_dir: Path, source_key: str, data: dict) -> None:
    extr_dir = provenance_dir / "extractions"
    extr_dir.mkdir(parents=True, exist_ok=True)
    (extr_dir / f"{source_key}.json").write_text(json.dumps(data), encoding="utf-8")


def test_explain_finds_sources_from_provenance(tmp_path: Path) -> None:
    from scripts.batch_ingest import _explain_page

    # Set up a fake vault
    page_path = tmp_path / "wiki" / "concepts" / "oauth.md"
    _write_page(page_path, {
        "type": "concept",
        "status": "active",
        "sources": ["meeting-001", "meeting-002"],
        "title": "OAuth 2.0",
    }, "\n## Claims\nOAuth 2.0 is used for external APIs.\n")

    provenance_dir = tmp_path / "manifests" / "provenance"
    _write_extraction(provenance_dir, "meeting-001", {
        "schema_version": "1",
        "title": "Meeting 001",
        "factual_summary": "OAuth discussion.",
        "participants": ["Alice"],
        "claims": [
            {"text": "OAuth 2.0 will be used.", "kind": "decision",
             "locator": {"timestamp_start": "00:02:00", "speaker": "Alice"},
             "subject_terms": ["oauth"]}
        ],
        "entities": [], "concepts": [], "open_questions": [], "internal_tensions": []
    })

    result = _explain_page(page_path, vault_root=tmp_path)
    assert result["slug"] == "oauth"
    assert result["sources_count"] == 2
    assert len(result["provenance_found"]) == 1
    assert result["provenance_found"][0]["source_key"] == "meeting-001"
    assert len(result["provenance_found"][0]["claims"]) == 1


def test_explain_handles_missing_provenance(tmp_path: Path) -> None:
    from scripts.batch_ingest import _explain_page

    page_path = tmp_path / "wiki" / "concepts" / "kubernetes.md"
    _write_page(page_path, {
        "type": "concept",
        "status": "draft",
        "sources": ["meeting-010"],
        "title": "Kubernetes",
    })

    # No provenance directory
    result = _explain_page(page_path, vault_root=tmp_path)
    assert result["slug"] == "kubernetes"
    assert result["sources_count"] == 1
    assert result["provenance_found"] == []
    assert "no_provenance" in result


def test_explain_filters_by_claim_text(tmp_path: Path) -> None:
    from scripts.batch_ingest import _explain_page

    page_path = tmp_path / "wiki" / "concepts" / "api-gateway.md"
    _write_page(page_path, {
        "type": "concept",
        "status": "active",
        "sources": ["meeting-003"],
        "title": "API Gateway",
    })

    provenance_dir = tmp_path / "manifests" / "provenance"
    _write_extraction(provenance_dir, "meeting-003", {
        "schema_version": "1",
        "title": "Meeting 003",
        "factual_summary": "API Gateway discussion.",
        "participants": ["Bob"],
        "claims": [
            {"text": "Kong will be the API Gateway.", "kind": "decision",
             "locator": {"timestamp_start": "00:01:00", "speaker": "Bob"},
             "subject_terms": ["kong", "api-gateway"]},
            {"text": "Rate limiting will be configured.", "kind": "requirement",
             "locator": {"line_start": 45}, "subject_terms": ["rate-limiting"]},
        ],
        "entities": [], "concepts": [], "open_questions": [], "internal_tensions": []
    })

    result = _explain_page(page_path, vault_root=tmp_path, claim_filter="Kong")
    assert result["provenance_found"][0]["claims"][0]["text"] == "Kong will be the API Gateway."
    # Second claim should not appear
    for c in result["provenance_found"][0]["claims"]:
        assert "Rate limiting" not in c["text"]
