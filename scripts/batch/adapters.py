"""
Source adapters for the WikiForge batch ingest pipeline.

Implements the SourceAdapter interface (v0.3) that allows the batch scanner
to discover and prepare files beyond the original .md/.txt/.vtt/.srt set.

Each adapter is responsible for:
  - probing whether it can handle a given file extension
  - producing a PreparedSource that points to a ready-to-read .md file

CRITICAL INVARIANT: No adapter may modify raw/. Prepared files are written
exclusively to staging_dir/prepared/, which lives in the ephemeral staging
directory and is gitignored.
"""

from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------------------
# PreparedSource — result of adapter.prepare()
# ---------------------------------------------------------------------------


@dataclass
class PreparedSource:
    """
    Describes a source file that has been prepared for batch extraction.

    Fields
    ------
    source_key : str
        Filled in by the scanner after preparation (slug + sha256[:8]).
        Adapters leave this as an empty string.
    media_type : str
        MIME type of the *original* file, e.g. "text/markdown" or
        "application/pdf".
    content_path : Path
        Path to the file the extractor should read.  For MarkdownAdapter
        this is the original path (no copy made).  For RichDocumentAdapter
        this points to the converted .md inside staging_dir/prepared/.
    original_path : Path
        Canonical path of the original file inside raw/.  Always preserved
        so the scanner can compute source_key / source_id from it.
    locator_type : str
        Granularity of claim locators this source can support:
          "line"      — line numbers (plain text / markdown)
          "timestamp" — HH:MM:SS timestamps (subtitles / transcripts)
          "page"      — PDF page numbers
          "paragraph" — structural paragraph index (HTML, DOCX, etc.)
          "none"      — no reliable locator available
    sensitivity : str
        Sensitivity label, resolved from file frontmatter or a
        .sensitivity.yml file by the scanner.  Adapters set this to
        "unknown"; the scanner overwrites it after calling prepare().
    """

    source_key: str
    media_type: str
    content_path: Path
    original_path: Path
    locator_type: str
    sensitivity: str = "unknown"


# ---------------------------------------------------------------------------
# SourceAdapter — abstract base
# ---------------------------------------------------------------------------


class SourceAdapter(ABC):
    """
    Abstract base class for source adapters.

    Concrete adapters must implement two methods:

    probe(path)
        Return True if this adapter can handle the given file.  Called
        during directory scanning; must be cheap (extension check only).

    prepare(path, staging_dir)
        Convert or pass-through the file and return a PreparedSource.
        MUST NOT modify path or any file inside raw/.
    """

    @abstractmethod
    def probe(self, path: Path) -> bool:
        """Return True if this adapter can handle the given file."""
        ...

    @abstractmethod
    def prepare(self, path: Path, staging_dir: Path) -> PreparedSource:
        """
        Prepare *path* for extraction.

        Parameters
        ----------
        path : Path
            Absolute path to the original source file (inside raw/).
        staging_dir : Path
            Root of the batch staging directory.  Any output files must
            be written under staging_dir/prepared/ — never under raw/.

        Returns
        -------
        PreparedSource
            source_key is left empty (""); the scanner fills it in.
        """
        ...


# ---------------------------------------------------------------------------
# MarkdownAdapter — pass-through for text formats
# ---------------------------------------------------------------------------


class MarkdownAdapter(SourceAdapter):
    """
    Pass-through adapter for files that require no conversion.

    Handles: .md  .txt  .vtt  .srt

    No staging copy is made — content_path points directly to the
    original file.  locator_type is:
      "line"      for .md / .txt
      "timestamp" for .vtt / .srt
    """

    EXTENSIONS: frozenset[str] = frozenset({".md", ".txt", ".vtt", ".srt"})

    def probe(self, path: Path) -> bool:
        return path.suffix.lower() in self.EXTENSIONS

    def prepare(self, path: Path, staging_dir: Path) -> PreparedSource:
        suffix = path.suffix.lower()
        locator_type = "timestamp" if suffix in (".vtt", ".srt") else "line"
        return PreparedSource(
            source_key="",
            media_type="text/markdown",
            content_path=path,          # no conversion — use original directly
            original_path=path,
            locator_type=locator_type,
        )


# ---------------------------------------------------------------------------
# RichDocumentAdapter — converts via scripts/convert_to_md.py
# ---------------------------------------------------------------------------


class RichDocumentAdapter(SourceAdapter):
    """
    Adapter for rich document formats that require conversion to Markdown.

    Handles: .pdf  .html  .htm  .docx  .odt  .rtf  .epub  .rst  .org  .tex

    Calls scripts/convert_to_md.py as a subprocess and writes the result to
    staging_dir/prepared/<stem>.md.  The original file in raw/ is never
    modified.

    locator_type is:
      "page"      for .pdf  (PDF pages are natural locator units)
      "paragraph" for everything else
    """

    EXTENSIONS: frozenset[str] = frozenset(
        {".pdf", ".html", ".htm", ".docx", ".odt", ".rtf", ".epub", ".rst", ".org", ".tex"}
    )

    def probe(self, path: Path) -> bool:
        return path.suffix.lower() in self.EXTENSIONS

    def prepare(self, path: Path, staging_dir: Path) -> PreparedSource:
        # Write output to staging_dir/prepared/ — NEVER into raw/
        prepared_dir = staging_dir / "prepared"
        prepared_dir.mkdir(parents=True, exist_ok=True)

        out_path = prepared_dir / (path.stem + ".md")

        subprocess.run(
            [
                sys.executable,
                "scripts/convert_to_md.py",
                str(path),
                "--output",
                str(out_path),
                "-v",
            ],
            check=True,
        )

        suffix = path.suffix.lower()
        locator_type = "page" if suffix == ".pdf" else "paragraph"
        media_type = f"application/{suffix.lstrip('.')}"

        return PreparedSource(
            source_key="",
            media_type=media_type,
            content_path=out_path,
            original_path=path,
            locator_type=locator_type,
        )


# ---------------------------------------------------------------------------
# Registry and public helpers
# ---------------------------------------------------------------------------

_ADAPTERS: list[SourceAdapter] = [
    MarkdownAdapter(),
    RichDocumentAdapter(),
]

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    ext
    for adapter in _ADAPTERS
    for ext in adapter.EXTENSIONS  # type: ignore[attr-defined]
)


def find_adapter(path: Path) -> SourceAdapter | None:
    """
    Return the first adapter that can handle *path*, or None if unsupported.

    Adapters are checked in order: MarkdownAdapter is tried before
    RichDocumentAdapter so that plain text is never sent through the
    conversion subprocess.

    Parameters
    ----------
    path : Path
        File path to probe (extension check only; file need not exist).

    Returns
    -------
    SourceAdapter or None
    """
    for adapter in _ADAPTERS:
        if adapter.probe(path):
            return adapter
    return None
