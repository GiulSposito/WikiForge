"""Deterministic idempotency evals: apply(apply(X)) == apply(X)."""
from __future__ import annotations
import yaml

def _parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        fm = yaml.safe_load(parts[1]) or {}
    except Exception:
        fm = {}
    return fm, parts[2]

def _serialize_frontmatter(fm: dict) -> str:
    return "---\n" + yaml.dump(fm, allow_unicode=True, sort_keys=False) + "---\n"

def _add_sources_idempotent(existing_sources: list, new_sources: list) -> list:
    """Merge source lists without duplicates."""
    seen = set(existing_sources)
    result = list(existing_sources)
    for s in new_sources:
        if s not in seen:
            result.append(s)
            seen.add(s)
    return result

def test_source_merge_idempotent():
    """Merging same sources twice yields same result."""
    base = ["source-a", "source-b"]
    new = ["source-b", "source-c"]
    first = _add_sources_idempotent(base, new)
    second = _add_sources_idempotent(first, new)
    assert first == second
    assert len(first) == 3

def test_frontmatter_roundtrip():
    """Parsing and re-serializing frontmatter preserves content."""
    original = """---
type: concept
status: active
confidence: high
sources:
- source-a
- source-b
---
Body content here.
"""
    fm, body = _parse_frontmatter(original)
    assert fm["type"] == "concept"
    assert fm["status"] == "active"
    assert len(fm["sources"]) == 2
    # Re-serialize and parse again
    reconstructed = _serialize_frontmatter(fm) + body
    fm2, body2 = _parse_frontmatter(reconstructed)
    assert fm2["type"] == fm["type"]
    assert fm2["status"] == fm["status"]
    assert fm2["sources"] == fm["sources"]
    assert body2.strip() == body.strip()

def test_empty_mutation_produces_no_diff():
    """Applying an empty mutation plan changes nothing in frontmatter."""
    page = """---
type: concept
status: active
confidence: high
sources:
- source-a
tags:
- concept/technology
---
Some body text.
"""
    fm, body = _parse_frontmatter(page)
    # Empty mutation: no new claims, no new aliases, no conflicts
    new_claims = []
    new_aliases = []
    # Apply: nothing changes
    merged_sources = _add_sources_idempotent(fm.get("sources", []), [])
    fm["sources"] = merged_sources
    result = _serialize_frontmatter(fm) + body
    fm_after, body_after = _parse_frontmatter(result)
    assert fm_after["sources"] == fm["sources"]
    assert body_after.strip() == body.strip()

def test_citation_completeness_check():
    """All claims in a page body that reference sources must have ([[source-slug]])."""
    import re
    body_with_citations = """
## Claims
- The system uses OAuth 2.0 for authentication. ([[meeting-001]])
- OAuth was chosen for external APIs. ([[meeting-002]])
"""
    body_missing_citation = """
## Claims
- The system uses OAuth 2.0 for authentication.
- OAuth was chosen for external APIs. ([[meeting-002]])
"""
    citation_pattern = re.compile(r'\(\(\[\[([\w-]+)\]\]\)\)')

    def count_claim_lines_without_citation(body: str) -> int:
        count = 0
        for line in body.splitlines():
            if line.strip().startswith("- ") and "[[" not in line:
                count += 1
        return count

    assert count_claim_lines_without_citation(body_with_citations) == 0
    assert count_claim_lines_without_citation(body_missing_citation) == 1
