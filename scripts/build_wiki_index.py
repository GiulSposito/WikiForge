#!/usr/bin/env python3
"""
build_wiki_index.py — Build SQLite FTS5 search index over compiled wiki pages.

Usage:
  python3 scripts/build_wiki_index.py              # build in current vault
  python3 scripts/build_wiki_index.py /path/vault  # build in specified vault

Output: manifests/wiki-index.db (gitignored, regenerated on each apply)
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

try:
    import yaml
except ImportError as exc:
    raise ImportError("pyyaml is required: pip install pyyaml") from exc

_VAULT_ROOT = Path(__file__).parent.parent


def build_fts_index(vault_root: Path) -> Path:
    """Scan all wiki pages and build SQLite FTS5 index. Returns db path."""
    db_path = vault_root / "manifests" / "wiki-index.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_path)
    try:
        con.execute("DROP TABLE IF EXISTS wiki_pages")
        con.execute("""
            CREATE VIRTUAL TABLE wiki_pages USING fts5(
                slug UNINDEXED,
                type UNINDEXED,
                status UNINDEXED,
                confidence UNINDEXED,
                updated UNINDEXED,
                sources_count UNINDEXED,
                title,
                abstract,
                aliases,
                tags,
                body,
                tokenize = 'porter unicode61'
            )
        """)

        inserted = 0
        wiki_dir = vault_root / "wiki"
        if not wiki_dir.exists():
            con.commit()
            return db_path

        for page in sorted(wiki_dir.rglob("*.md")):
            text = page.read_text(encoding="utf-8")
            if not text.startswith("---"):
                continue
            parts = text.split("---", 2)
            if len(parts) < 3:
                continue
            try:
                fm = yaml.safe_load(parts[1]) or {}
            except Exception:
                continue
            body = parts[2]
            slug = page.stem
            sources = fm.get("sources") or []
            sources_count = str(len(sources)) if isinstance(sources, list) else "0"
            aliases_list = fm.get("aliases") or []
            tags_list = fm.get("tags") or []

            con.execute(
                "INSERT INTO wiki_pages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    slug,
                    str(fm.get("type") or ""),
                    str(fm.get("status") or ""),
                    str(fm.get("confidence") or ""),
                    str(fm.get("updated") or ""),
                    sources_count,
                    str(fm.get("title") or slug),
                    str(fm.get("abstract") or ""),
                    " ".join(str(a) for a in aliases_list),
                    " ".join(str(t) for t in tags_list),
                    body,
                ),
            )
            inserted += 1

        con.commit()
    finally:
        con.close()

    return db_path


def query_fts(db_path: Path, query: str, limit: int = 10) -> list[dict]:
    """Query the FTS5 index with BM25 ranking + quality scoring. Returns ranked results."""
    if not db_path.exists():
        return []

    con = sqlite3.connect(db_path)
    try:
        rows = con.execute(
            """
            SELECT slug, title, type, status, confidence, abstract, sources_count, rank
            FROM wiki_pages
            WHERE wiki_pages MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (query, limit * 3),  # fetch extra to re-rank
        ).fetchall()
    except sqlite3.OperationalError:
        con.close()
        return []
    finally:
        con.close()

    results = []
    for slug, title, page_type, status, confidence, abstract, sources_count_str, bm25_rank in rows:
        try:
            sources_count = int(sources_count_str or "0")
        except ValueError:
            sources_count = 0

        status_factor = 1.0 if status == "active" else 0.7
        confidence_factor = (
            1.2 if confidence == "high"
            else 1.0 if confidence == "medium"
            else 0.8
        )
        sources_factor = min(1.0 + 0.1 * sources_count, 1.5)
        # bm25_rank is negative in SQLite FTS5 (lower = better match); invert for scoring
        base_score = -bm25_rank
        final_score = base_score * status_factor * confidence_factor * sources_factor

        results.append({
            "slug": slug,
            "title": title,
            "type": page_type,
            "status": status,
            "confidence": confidence,
            "abstract": abstract,
            "sources_count": sources_count,
            "score": final_score,
        })

    results.sort(key=lambda r: r["score"], reverse=True)
    return results[:limit]


def main() -> int:
    vault_root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else _VAULT_ROOT
    if not vault_root.exists():
        print(f"Error: vault root does not exist: {vault_root}", file=sys.stderr)
        return 1

    db_path = build_fts_index(vault_root)
    con = sqlite3.connect(db_path)
    count = con.execute("SELECT COUNT(*) FROM wiki_pages").fetchone()[0]
    con.close()
    print(f"FTS5 index built: {db_path}")
    print(f"Indexed {count} wiki pages.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
