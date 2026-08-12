"""Tests for batch/adapters.py — WikiForge v0.3 document-adapter layer."""

import sys
from pathlib import Path

import pytest

# Ensure the vault root is on sys.path so `scripts.*` imports resolve whether
# pytest is invoked from any working directory.
_VAULT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_VAULT_ROOT) not in sys.path:
    sys.path.insert(0, str(_VAULT_ROOT))

from scripts.batch.adapters import (  # noqa: E402
    find_adapter,
    MarkdownAdapter,
    RichDocumentAdapter,
    SUPPORTED_EXTENSIONS,
)


# ---------------------------------------------------------------------------
# find_adapter — Markdown-family probes
# ---------------------------------------------------------------------------


def test_markdown_adapter_probes_md_file():
    result = find_adapter(Path("x.md"))
    assert result is not None
    assert isinstance(result, MarkdownAdapter)


def test_markdown_adapter_probes_txt_file():
    result = find_adapter(Path("x.txt"))
    assert result is not None


def test_markdown_adapter_probes_vtt_file():
    result = find_adapter(Path("x.vtt"))
    assert result is not None


# ---------------------------------------------------------------------------
# find_adapter — RichDocument-family probes
# ---------------------------------------------------------------------------


def test_rich_adapter_probes_pdf():
    result = find_adapter(Path("x.pdf"))
    assert result is not None
    assert isinstance(result, RichDocumentAdapter)


def test_rich_adapter_probes_html():
    result = find_adapter(Path("x.html"))
    assert result is not None


def test_rich_adapter_probes_docx():
    result = find_adapter(Path("x.docx"))
    assert result is not None


# ---------------------------------------------------------------------------
# find_adapter — rejection of unknown / unsupported extensions
# ---------------------------------------------------------------------------


def test_adapter_rejects_unknown_extension():
    assert find_adapter(Path("x.csv")) is None


def test_adapter_rejects_csv():
    assert find_adapter(Path("data.csv")) is None


# ---------------------------------------------------------------------------
# MarkdownAdapter.prepare — .md file (line locator, no copy)
# ---------------------------------------------------------------------------


def test_markdown_prepare_returns_same_path(tmp_path):
    adapter = MarkdownAdapter()
    md_file = tmp_path / "test.md"
    md_file.write_text("# hello")
    result = adapter.prepare(md_file, tmp_path)
    assert result.content_path == md_file  # no copy; same file returned
    assert result.locator_type == "line"


# ---------------------------------------------------------------------------
# MarkdownAdapter.prepare — .vtt file (timestamp locator)
# ---------------------------------------------------------------------------


def test_markdown_vtt_locator_type(tmp_path):
    adapter = MarkdownAdapter()
    vtt_file = tmp_path / "test.vtt"
    vtt_file.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello")
    result = adapter.prepare(vtt_file, tmp_path)
    assert result.locator_type == "timestamp"


# ---------------------------------------------------------------------------
# SUPPORTED_EXTENSIONS set membership
# ---------------------------------------------------------------------------


def test_supported_extensions_includes_pdf():
    assert ".pdf" in SUPPORTED_EXTENSIONS


def test_supported_extensions_includes_md():
    assert ".md" in SUPPORTED_EXTENSIONS
