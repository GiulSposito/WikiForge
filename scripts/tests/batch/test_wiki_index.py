"""Tests for scripts/build_wiki_index.py — FTS5 index builder."""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest


def _make_wiki_page(directory: Path, slug: str, fm: dict, body: str = "") -> Path:
    """Write a minimal wiki page with frontmatter."""
    import yaml
    path = directory / f"{slug}.md"
    content = "---\n" + yaml.dump(fm, allow_unicode=True) + "---\n" + body
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture()
def fake_vault(tmp_path: Path) -> Path:
    """Create a minimal vault structure for testing."""
    (tmp_path / "wiki" / "concepts").mkdir(parents=True)
    (tmp_path / "wiki" / "entities").mkdir(parents=True)
    (tmp_path / "manifests").mkdir(parents=True)
    return tmp_path


def test_build_fts_index_creates_db(fake_vault: Path) -> None:
    from scripts.build_wiki_index import build_fts_index

    _make_wiki_page(
        fake_vault / "wiki" / "concepts",
        "oauth",
        {
            "type": "concept",
            "status": "active",
            "confidence": "high",
            "title": "OAuth 2.0",
            "abstract": "An authorization framework for delegated access.",
            "sources": ["meeting-001", "meeting-002"],
            "aliases": ["OAuth", "OAuth2"],
            "tags": ["concept/security"],
            "updated": "2026-08-01",
        },
        "\n## Definition\nOAuth 2.0 is used for external APIs.\n",
    )

    db_path = build_fts_index(fake_vault)
    assert db_path.exists()

    con = sqlite3.connect(db_path)
    count = con.execute("SELECT COUNT(*) FROM wiki_pages").fetchone()[0]
    con.close()
    assert count == 1


def test_fts_index_queryable(fake_vault: Path) -> None:
    from scripts.build_wiki_index import build_fts_index, query_fts

    _make_wiki_page(
        fake_vault / "wiki" / "concepts",
        "oauth",
        {
            "type": "concept",
            "status": "active",
            "confidence": "high",
            "title": "OAuth 2.0",
            "abstract": "An authorization framework.",
            "sources": ["meeting-001"],
            "aliases": [],
            "tags": [],
            "updated": "2026-08-01",
        },
        "\n## Definition\nAuthorization framework for APIs.\n",
    )
    _make_wiki_page(
        fake_vault / "wiki" / "entities",
        "kong-gateway",
        {
            "type": "entity",
            "status": "draft",
            "confidence": "medium",
            "title": "Kong Gateway",
            "abstract": "API Gateway product.",
            "sources": ["meeting-001"],
            "aliases": ["Kong"],
            "tags": [],
            "updated": "2026-08-01",
        },
    )

    build_fts_index(fake_vault)
    results = query_fts(fake_vault / "manifests" / "wiki-index.db", "authorization framework")
    assert len(results) >= 1
    slugs = [r["slug"] for r in results]
    assert "oauth" in slugs


def test_ranking_favors_active_high_confidence(fake_vault: Path) -> None:
    from scripts.build_wiki_index import build_fts_index, query_fts

    _make_wiki_page(
        fake_vault / "wiki" / "concepts",
        "concept-active",
        {
            "type": "concept",
            "status": "active",
            "confidence": "high",
            "title": "Authentication Protocol",
            "abstract": "Active high-confidence page about authentication.",
            "sources": ["src-a", "src-b", "src-c"],
            "aliases": [],
            "tags": [],
            "updated": "2026-08-01",
        },
        "\nAuthentication is critical for security.\n",
    )
    _make_wiki_page(
        fake_vault / "wiki" / "concepts",
        "concept-draft",
        {
            "type": "concept",
            "status": "draft",
            "confidence": "low",
            "title": "Authentication Draft",
            "abstract": "Draft page about authentication.",
            "sources": [],
            "aliases": [],
            "tags": [],
            "updated": "2026-08-01",
        },
        "\nAuthentication is critical for security.\n",
    )

    build_fts_index(fake_vault)
    results = query_fts(fake_vault / "manifests" / "wiki-index.db", "authentication")
    assert len(results) >= 2
    slugs = [r["slug"] for r in results]
    # active+high+3sources should outrank draft+low+0sources
    assert slugs.index("concept-active") < slugs.index("concept-draft")


def test_empty_vault_produces_empty_index(fake_vault: Path) -> None:
    from scripts.build_wiki_index import build_fts_index, query_fts

    db_path = build_fts_index(fake_vault)
    results = query_fts(db_path, "anything")
    assert results == []


def test_pages_without_frontmatter_skipped(fake_vault: Path) -> None:
    from scripts.build_wiki_index import build_fts_index

    (fake_vault / "wiki" / "concepts" / "no-frontmatter.md").write_text(
        "Just body text, no frontmatter.", encoding="utf-8"
    )
    db_path = build_fts_index(fake_vault)
    con = sqlite3.connect(db_path)
    count = con.execute("SELECT COUNT(*) FROM wiki_pages").fetchone()[0]
    con.close()
    assert count == 0
