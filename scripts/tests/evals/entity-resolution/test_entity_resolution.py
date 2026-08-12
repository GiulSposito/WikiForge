"""Deterministic entity resolution eval tests."""
from __future__ import annotations
import json
from pathlib import Path

FIXTURE_DIR = Path(__file__).parent / "fixtures"

def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))

def slug_from_name(name: str) -> str:
    """Simple slug generator matching WikiForge conventions."""
    import re
    import unicodedata
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_str = nfkd.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_str.lower()).strip("-")
    return slug

def resolve_action(mention: dict, aliases_yml: dict, wiki_entities: list[str]) -> tuple[str, str | None]:
    """Deterministic resolution logic mirroring normalizer.py behavior."""
    name = mention["name"]
    slug_candidate = slug_from_name(name)
    # Check exact slug match (unambiguous — one slug, one entity)
    if slug_candidate in wiki_entities and slug_candidate not in aliases_yml:
        return "existing", slug_candidate
    # Collect ALL matching slugs first to detect ambiguity before committing
    matching_slugs = [
        entity_slug for entity_slug, aliases in aliases_yml.items()
        if name in aliases or slug_candidate == entity_slug
        or name.lower() in [a.lower() for a in aliases]
    ]
    if len(matching_slugs) > 1:
        return "defer", None
    if len(matching_slugs) == 1:
        entity_slug = matching_slugs[0]
        if entity_slug in wiki_entities:
            return "existing", entity_slug
    # No alias match and no exact slug match → new entity
    return "new", slug_from_name(name)

def test_case_01_exact_match():
    fix = load_fixture("case-01.json")
    action, slug = resolve_action(fix["mention"], fix["aliases_yml"], fix["wiki_entities"])
    assert action == fix["expected_action"]
    assert slug == fix["expected_slug"]

def test_case_02_alias_match():
    fix = load_fixture("case-02.json")
    action, slug = resolve_action(fix["mention"], fix["aliases_yml"], fix["wiki_entities"])
    assert action == fix["expected_action"]
    assert slug == fix["expected_slug"]

def test_case_03_new_entity():
    fix = load_fixture("case-03.json")
    action, slug = resolve_action(fix["mention"], fix["aliases_yml"], fix["wiki_entities"])
    assert action == fix["expected_action"]
    assert slug == fix["expected_slug"]

def test_case_04_defer_ambiguous():
    fix = load_fixture("case-04.json")
    action, slug = resolve_action(fix["mention"], fix["aliases_yml"], fix["wiki_entities"])
    assert action == fix["expected_action"]

def test_case_05_person_slug():
    fix = load_fixture("case-05.json")
    action, slug = resolve_action(fix["mention"], fix["aliases_yml"], fix["wiki_entities"])
    assert action == fix["expected_action"]
    assert slug == fix["expected_slug"]
