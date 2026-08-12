"""Tests for renderer.py and writer.py."""

import json
import shutil
from pathlib import Path

import pytest

from scripts.batch.config import load_config
from scripts.batch.models import (
    Claim,
    ClaimAddition,
    Conflict,
    ConceptMention,
    EntityMention,
    Locator,
    PageMutationPlan,
    SourceExtraction,
)
from scripts.batch.planner import UpdatePlan, build_update_plan
from scripts.batch.renderer import render_source_page
from scripts.batch.state import BatchItem, BatchState
from scripts.batch.writer import (
    apply_mutation_to_existing_page,
    apply_update_plan,
    check_optimistic_locks,
    create_new_page,
)

VAULT_ROOT = Path(__file__).parent.parent.parent
FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# Renderer tests
# ---------------------------------------------------------------------------

def test_render_source_page_contains_title():
    extraction = SourceExtraction(
        schema_version="1",
        title="API Gateway Meeting",
        factual_summary="Meeting about Kong deployment.",
        claims=[Claim(
            text="Kong was selected.",
            kind="decision",
            locator=Locator(timestamp_start="00:01:00"),
        )],
    )
    page = render_source_page("meeting-01-abc", extraction, {}, [])
    assert "# API Gateway Meeting" in page


def test_render_source_page_has_frontmatter():
    extraction = SourceExtraction(
        schema_version="1",
        title="Test",
        factual_summary="Test summary.",
    )
    page = render_source_page("test-src", extraction, {}, [])
    assert page.startswith("---")
    assert "type: source" in page


def test_render_source_page_has_claims():
    extraction = SourceExtraction(
        schema_version="1",
        title="T",
        factual_summary="Summary.",
        claims=[
            Claim(text="Decision A was made.", kind="decision",
                  locator=Locator(timestamp_start="00:01:00")),
            Claim(text="Risk B was identified.", kind="risk",
                  locator=Locator(timestamp_start="00:02:00")),
        ],
    )
    page = render_source_page("test", extraction, {}, [])
    assert "Decision A was made." in page
    assert "Risk B was identified." in page


def test_render_source_page_links_entities():
    extraction = SourceExtraction(
        schema_version="1",
        title="T",
        factual_summary="Summary.",
        entities=[EntityMention(name="Kong", entity_type="product")],
    )
    resolution_map = {
        "kong": {"action": "existing", "target_slug": "kong"}
    }
    page = render_source_page("test", extraction, resolution_map, [])
    assert "[[kong]]" in page


def test_render_source_page_shows_conflicts():
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        conflicts=[Conflict(
            conflict_type="different-data",
            existing_claim="Timeout is 30s.",
            existing_source="meeting-01",
            new_claim="Timeout is 60s.",
            new_source="meeting-05",
            explanation="Two different values stated.",
        )],
    )
    extraction = SourceExtraction(
        schema_version="1",
        title="T",
        factual_summary="Summary.",
    )
    page = render_source_page("test", extraction, {}, [plan], wiki_language="en")
    assert "Contradictions" in page
    assert "different-data" in page


# ---------------------------------------------------------------------------
# Writer: mutation application
# ---------------------------------------------------------------------------

def test_apply_mutation_appends_claims():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# API Gateway\n\nExisting content.\n"
    )
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        claims_to_add=[ClaimAddition(
            text="Kong is the API Gateway.",
            source_slug="meeting-01",
            source_claim_id="meeting-01:c0000",
        )],
    )
    result = apply_mutation_to_existing_page(existing, plan, "2026-08-07")
    assert "Kong is the API Gateway." in result
    assert "meeting-01" in result


def test_apply_mutation_sets_conflict_status():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# API Gateway\n"
    )
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        conflicts=[Conflict(
            conflict_type="different-data",
            existing_claim="30s",
            existing_source="meeting-01",
            new_claim="60s",
            new_source="meeting-05",
            explanation="Conflicting timeout values.",
        )],
    )
    result = apply_mutation_to_existing_page(existing, plan, "2026-08-07", wiki_language="en")
    assert "conflict" in result
    assert "Contradictions" in result


def test_apply_mutation_does_not_delete_existing_content():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# API Gateway\n\n"
        "This is important existing knowledge.\n"
    )
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        claims_to_add=[ClaimAddition(
            text="New fact.",
            source_slug="meeting-02",
            source_claim_id="meeting-02:c0000",
        )],
    )
    result = apply_mutation_to_existing_page(existing, plan, "2026-08-07")
    assert "This is important existing knowledge." in result
    assert "New fact." in result


def test_create_new_page_includes_required_fields():
    plan = PageMutationPlan(
        page_type="concept",
        action="create",
        slug="oauth",
        title="OAuth 2.0",
        abstract="OAuth 2.0 is an authorization framework.",
        aliases_to_add=["OAuth", "OAuth2"],
        claims_to_add=[ClaimAddition(
            text="OAuth 2.0 uses authorization codes.",
            source_slug="meeting-02",
            source_claim_id="meeting-02:c0000",
        )],
    )
    page = create_new_page(plan, "2026-08-07")
    assert "type: concept" in page
    assert "status: draft" in page
    assert "OAuth 2.0" in page
    assert "OAuth 2.0 is an authorization framework." in page
    assert "meeting-02" in page


# ---------------------------------------------------------------------------
# Writer: optimistic locking
# ---------------------------------------------------------------------------

def test_optimistic_lock_detects_change(tmp_path):
    f = tmp_path / "wiki" / "concepts" / "api-gateway.md"
    f.parent.mkdir(parents=True)
    f.write_text("original content")

    import hashlib
    h = hashlib.sha256(b"original content").hexdigest()

    plan = UpdatePlan(
        batch_id="test",
        files=[{
            "path": "wiki/concepts/api-gateway.md",
            "action": "update",
            "baseline_sha256": h,
        }],
    )
    # No change -> no stale
    stale = check_optimistic_locks(plan, tmp_path)
    assert stale == []

    # Modify file
    f.write_text("modified content")
    stale = check_optimistic_locks(plan, tmp_path)
    assert "wiki/concepts/api-gateway.md" in stale


def test_optimistic_lock_passes_for_new_files(tmp_path):
    plan = UpdatePlan(
        batch_id="test",
        files=[{
            "path": "wiki/concepts/new-page.md",
            "action": "create",
            "baseline_sha256": "",  # empty = new file
        }],
    )
    stale = check_optimistic_locks(plan, tmp_path)
    assert stale == []


# ---------------------------------------------------------------------------
# Language localization
# ---------------------------------------------------------------------------

def test_render_source_page_pt_labels():
    extraction = SourceExtraction(schema_version="1", title="T", factual_summary="Resumo.")
    page = render_source_page("src", extraction, {}, [], wiki_language="pt")
    assert "Metadados Bibliográficos" in page
    assert "Resumo" in page
    assert "Claims Principais" in page


def test_render_source_page_en_labels():
    extraction = SourceExtraction(schema_version="1", title="T", factual_summary="Summary.")
    page = render_source_page("src", extraction, {}, [], wiki_language="en")
    assert "Bibliographic Metadata" in page
    assert "Summary" in page
    assert "Key Claims" in page


def test_create_new_page_pt_labels():
    plan = PageMutationPlan(
        page_type="concept", action="create", slug="inferencia-causal",
        title="Inferência Causal", definition="Método para determinar relações causais.",
    )
    page = create_new_page(plan, "2026-08-07", wiki_language="pt")
    assert "Definição" in page
    assert "Inferência Causal" in page


def test_create_new_page_en_labels():
    plan = PageMutationPlan(
        page_type="concept", action="create", slug="causal-inference",
        title="Causal Inference", definition="Method to determine causal relationships.",
    )
    page = create_new_page(plan, "2026-08-07", wiki_language="en")
    assert "Definition" in page
    assert "Causal Inference" in page


def test_apply_mutation_pt_labels():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# Inferência Causal\n"
    )
    plan = PageMutationPlan(
        page_type="concept", action="update", slug="inferencia-causal",
        title="Inferência Causal",
        proposed_open_questions=["Como aplicar em dados esparsos?"],
    )
    result = apply_mutation_to_existing_page(existing, plan, "2026-08-07", wiki_language="pt")
    assert "Questões Abertas" in result


# ---------------------------------------------------------------------------
# Writer: idempotency with managed regions
# ---------------------------------------------------------------------------

def test_apply_mutation_idempotent():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# API Gateway\n\nExisting content.\n"
    )
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        claims_to_add=[ClaimAddition(
            text="Kong is the API Gateway.",
            source_slug="meeting-01",
            source_claim_id="meeting-01:c0000",
        )],
    )
    result1 = apply_mutation_to_existing_page(existing, plan, "2026-08-12")
    result2 = apply_mutation_to_existing_page(result1, plan, "2026-08-12")
    assert result1 == result2, "apply_mutation must be idempotent"


def test_apply_mutation_region_markers_present():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# API Gateway\n"
    )
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        claims_to_add=[ClaimAddition(
            text="Kong is the API Gateway.",
            source_slug="meeting-01",
            source_claim_id="meeting-01:c0000",
        )],
    )
    result = apply_mutation_to_existing_page(existing, plan, "2026-08-12")
    assert "<!-- wikiforge:begin claims -->" in result
    assert "<!-- wikiforge:end claims -->" in result


def test_apply_mutation_idempotent_with_conflicts():
    existing = (
        "---\ntype: concept\nstatus: draft\nconfidence: low\n"
        "created: 2026-01-01\nupdated: 2026-01-01\naliases: []\n"
        "abstract: \"\"\nsources: []\ntags: []\n---\n\n# API Gateway\n"
    )
    plan = PageMutationPlan(
        page_type="concept",
        action="update",
        slug="api-gateway",
        title="API Gateway",
        conflicts=[Conflict(
            conflict_type="different-data",
            existing_claim="30s timeout",
            existing_source="meeting-01",
            new_claim="60s timeout",
            new_source="meeting-05",
            explanation="Conflicting timeout values.",
        )],
    )
    result1 = apply_mutation_to_existing_page(existing, plan, "2026-08-12", wiki_language="en")
    result2 = apply_mutation_to_existing_page(result1, plan, "2026-08-12", wiki_language="en")
    assert result1 == result2, "idempotent with conflicts"


# ---------------------------------------------------------------------------
# Writer: atomic apply
# ---------------------------------------------------------------------------

def test_apply_update_plan_atomic_no_partial_writes(tmp_path, monkeypatch):
    """If validation fails, no wiki files should be written."""
    import sys
    monkeypatch.setattr("scripts.batch.state.STAGING_ROOT", tmp_path)
    monkeypatch.setitem(sys.modules, "scripts.batch.config", __import__("scripts.batch.config", fromlist=["load_config"]))

    from scripts.batch.config import load_config
    from scripts.batch.state import BatchState, BatchItem
    from scripts.batch.planner import UpdatePlan
    from scripts.batch.writer import apply_update_plan

    wiki_dir = tmp_path / "wiki" / "concepts"
    wiki_dir.mkdir(parents=True)

    state = BatchState.create("atomic-test")
    cfg = load_config()

    # Build plan with a file that will produce invalid content
    # We inject a pre-written curation dir with a plan whose content will fail validation
    curation_dir = state.batch_dir / "curation"
    curation_dir.mkdir(exist_ok=True)

    # Create a plan whose target does not have frontmatter (to trigger validation error)
    bad_plan = PageMutationPlan(
        page_type="concept",
        action="create",
        slug="bad-concept",
        title="Bad Concept",
        abstract="",
    )
    (curation_dir / "concept_bad-concept.json").write_text(
        bad_plan.model_dump_json(), encoding="utf-8"
    )

    update_plan = UpdatePlan(
        batch_id="atomic-test",
        files=[{
            "path": "wiki/concepts/bad-concept.md",
            "action": "create",
            "baseline_sha256": "",
            "mutation_plan": bad_plan.model_dump(),
        }],
    )

    # Monkeypatch create_new_page to return invalid content (no frontmatter)
    import scripts.batch.writer as writer_mod
    original_create = writer_mod.create_new_page

    def bad_create(plan, today, wiki_language="source"):
        if plan.slug == "bad-concept":
            return "NO FRONTMATTER HERE"
        return original_create(plan, today, wiki_language)

    monkeypatch.setattr(writer_mod, "create_new_page", bad_create)

    target = tmp_path / "wiki" / "concepts" / "bad-concept.md"
    assert not target.exists()

    import pytest
    with pytest.raises(ValueError, match="Apply aborted"):
        apply_update_plan(update_plan, state, cfg, tmp_path)

    # No wiki file written
    assert not target.exists()
    # No tmp file left
    assert not target.with_suffix(".md.tmp").exists()


def test_apply_update_plan_atomic_success(tmp_path, monkeypatch):
    """Successful apply writes all files."""
    monkeypatch.setattr("scripts.batch.state.STAGING_ROOT", tmp_path)

    from scripts.batch.config import load_config
    from scripts.batch.state import BatchState
    from scripts.batch.planner import UpdatePlan
    from scripts.batch.writer import apply_update_plan

    (tmp_path / "wiki" / "concepts").mkdir(parents=True)
    (tmp_path / "wiki" / "sources").mkdir(parents=True)
    (tmp_path / "manifests").mkdir(parents=True)
    (tmp_path / "wiki").mkdir(exist_ok=True)

    state = BatchState.create("atomic-success")
    cfg = load_config()

    good_plan = PageMutationPlan(
        page_type="concept",
        action="create",
        slug="valid-concept",
        title="Valid Concept",
        abstract="A valid concept with proper frontmatter.",
        claims_to_add=[ClaimAddition(
            text="Valid fact.",
            source_slug="src-01",
            source_claim_id="src-01:c0000",
        )],
    )
    curation_dir = state.batch_dir / "curation"
    curation_dir.mkdir(exist_ok=True)
    (curation_dir / "concept_valid-concept.json").write_text(
        good_plan.model_dump_json(), encoding="utf-8"
    )

    update_plan = UpdatePlan(
        batch_id="atomic-success",
        files=[{
            "path": "wiki/concepts/valid-concept.md",
            "action": "create",
            "baseline_sha256": "",
            "mutation_plan": good_plan.model_dump(),
        }],
    )

    apply_update_plan(update_plan, state, cfg, tmp_path)

    target = tmp_path / "wiki" / "concepts" / "valid-concept.md"
    assert target.exists()
    content = target.read_text(encoding="utf-8")
    assert content.startswith("---")
    assert "Valid Concept" in content


# ---------------------------------------------------------------------------
# Writer: source page attribution (source A does not list pages of source B)
# ---------------------------------------------------------------------------

def test_source_page_attribution(tmp_path, monkeypatch):
    """Source page for A only lists pages influenced by A, not by B."""
    from scripts.batch.models import ClaimAddition, PageMutationPlan
    from scripts.batch.renderer import render_source_page
    from scripts.batch.models import SourceExtraction

    plan_a = PageMutationPlan(
        page_type="concept",
        action="create",
        slug="concept-x",
        title="Concept X",
        claims_to_add=[ClaimAddition(
            text="X fact from source A.",
            source_slug="source-a",
            source_claim_id="source-a:c0000",
        )],
        source_keys=["source-a"],
    )

    plan_b = PageMutationPlan(
        page_type="entity",
        action="create",
        slug="entity-y",
        title="Entity Y",
        claims_to_add=[ClaimAddition(
            text="Y fact from source B.",
            source_slug="source-b",
            source_claim_id="source-b:c0000",
        )],
        source_keys=["source-b"],
    )

    extraction_a = SourceExtraction(schema_version="1", title="Source A", factual_summary="A.")

    # source-a should only have concept-x in pages_updated, not entity-y
    applied_plans_for_a = [mp for mp in [plan_a, plan_b] if "source-a" in (mp.source_keys or [])]
    page_a = render_source_page("source-a", extraction_a, {}, applied_plans_for_a, wiki_language="en")
    assert "concept-x" in page_a
    assert "entity-y" not in page_a

    # source-b should only have entity-y in pages_updated, not concept-x
    extraction_b = SourceExtraction(schema_version="1", title="Source B", factual_summary="B.")
    applied_plans_for_b = [mp for mp in [plan_a, plan_b] if "source-b" in (mp.source_keys or [])]
    page_b = render_source_page("source-b", extraction_b, {}, applied_plans_for_b, wiki_language="en")
    assert "entity-y" in page_b
    assert "concept-x" not in page_b


# ---------------------------------------------------------------------------
# Writer: provenance persistence
# ---------------------------------------------------------------------------

def test_persist_provenance_creates_extraction_dir(tmp_path):
    """_persist_provenance creates manifests/provenance/extractions/ with JSON files."""
    from unittest.mock import MagicMock
    from scripts.batch.writer import _persist_provenance

    # Setup fake state
    state = MagicMock()
    state.batch_id = "20260812-test"
    state.extraction_model = "test-model"
    state.curation_model = "test-model"

    # Create a fake applied item
    item = MagicMock()
    item.status = "applied"
    item.source_key = "my-source-abc12345"
    item.sha256 = "abc123"
    state.items = [item]

    # Create staging extraction dir with a JSON
    batch_dir = tmp_path / "staging" / state.batch_id
    batch_dir.mkdir(parents=True)
    extraction_dir = batch_dir / "extraction"
    extraction_dir.mkdir()
    (extraction_dir / "my-source-abc12345.json").write_text('{"title": "Test"}')
    state.batch_dir = batch_dir

    # Setup fake plan
    plan = MagicMock()
    plan.sources = {"create": 1, "update": 0}
    plan.concepts = {"create": 0, "update": 0}
    plan.entities = {"create": 0, "update": 0}
    plan.conflicts = []

    vault = tmp_path / "vault"
    vault.mkdir()

    _persist_provenance(state, plan, vault, mode="full")

    # Check extraction was copied
    prov_extr = vault / "manifests" / "provenance" / "extractions"
    assert prov_extr.exists()
    assert (prov_extr / "my-source-abc12345.json").exists()

    # Check batch summary was written
    batch_summary = vault / "manifests" / "provenance" / "batches" / f"{state.batch_id}.yml"
    assert batch_summary.exists()


def test_persist_provenance_compact_mode(tmp_path):
    """In compact mode, only batch summary is written (no extraction JSONs)."""
    from unittest.mock import MagicMock
    from scripts.batch.writer import _persist_provenance

    state = MagicMock()
    state.batch_id = "20260812-compact"
    state.items = []
    state.batch_dir = tmp_path / "batch"
    state.batch_dir.mkdir()

    plan = MagicMock()
    vault = tmp_path / "vault"
    vault.mkdir()

    _persist_provenance(state, plan, vault, mode="compact")

    # No extractions dir in compact mode
    prov_extr = vault / "manifests" / "provenance" / "extractions"
    assert not prov_extr.exists()

    # But batch summary exists
    batch_summary = vault / "manifests" / "provenance" / "batches" / "20260812-compact.yml"
    assert batch_summary.exists()


def test_persist_provenance_none_mode(tmp_path):
    """In none mode, nothing is written."""
    from unittest.mock import MagicMock
    from scripts.batch.writer import _persist_provenance

    state = MagicMock()
    state.batch_id = "20260812-none"
    plan = MagicMock()
    vault = tmp_path / "vault"
    vault.mkdir()

    _persist_provenance(state, plan, vault, mode="none")

    prov = vault / "manifests" / "provenance"
    assert not prov.exists()
