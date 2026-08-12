"""
Egress and privacy policy enforcement for the WikiForge batch ingest pipeline.

Implements sensitivity detection and provider allow-list checks so that files
marked as confidential or restricted are never submitted to disallowed external
APIs.

Policy resolution order (first match wins):
1. YAML frontmatter in the source file itself (.md files only).
2. Nearest .sensitivity.yml file found by walking from the file's directory up
   to vault_root (exclusive of directories above vault_root).
3. Default ProcessingPolicy (sensitivity=unknown, anthropic allowed).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise ImportError("pyyaml is required: pip install pyyaml") from exc


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

VALID_SENSITIVITIES = frozenset(
    {"unknown", "public", "internal", "confidential", "restricted"}
)


@dataclass
class ProcessingPolicy:
    """Policy controlling whether and how a source file may be sent to an LLM provider.

    Attributes:
        sensitivity:        Classification level of the source material.
        allowed_providers:  Non-empty list means *only* those providers are permitted.
                            An empty list means *no* external provider is permitted.
                            Defaults to ``["anthropic"]``.
        require_confirmation: When True the pipeline must obtain explicit user
                              confirmation before submitting the file.
        redact_pii:         When True the pipeline should attempt PII redaction before
                            sending (reserved for future enforcement; not yet applied
                            automatically in v0.3).
    """

    sensitivity: str = "unknown"
    allowed_providers: list[str] = field(default_factory=lambda: ["anthropic"])
    require_confirmation: bool = False
    redact_pii: bool = False


# ---------------------------------------------------------------------------
# Policy loading
# ---------------------------------------------------------------------------


def _parse_frontmatter(text: str) -> dict:
    """Return parsed YAML frontmatter from *text*, or an empty dict on failure."""
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    try:
        parsed = yaml.safe_load(parts[1])
        return parsed if isinstance(parsed, dict) else {}
    except yaml.YAMLError:
        return {}


def _policy_from_dict(sensitivity: str, pp: dict, include_redact_pii: bool = True) -> ProcessingPolicy:
    """Construct a ProcessingPolicy from raw parsed data.

    Args:
        sensitivity:      Value for the sensitivity field.
        pp:               Parsed ``processing_policy`` sub-dict (may be empty).
        include_redact_pii: Whether to read ``redact_pii`` from *pp* (only meaningful
                            for per-file frontmatter; directory-level .sensitivity.yml
                            files intentionally omit this field).
    """
    raw_sensitivity = str(sensitivity).lower().strip()
    if raw_sensitivity not in VALID_SENSITIVITIES:
        raw_sensitivity = "unknown"

    allowed = pp.get("allowed_providers")
    if allowed is None:
        allowed = ["anthropic"]
    elif not isinstance(allowed, list):
        allowed = [str(allowed)]
    else:
        allowed = [str(p) for p in allowed]

    require_confirmation = bool(pp.get("require_confirmation", False))
    redact_pii = bool(pp.get("redact_pii", False)) if include_redact_pii else False

    return ProcessingPolicy(
        sensitivity=raw_sensitivity,
        allowed_providers=allowed,
        require_confirmation=require_confirmation,
        redact_pii=redact_pii,
    )


def load_policy(path: Path, vault_root: Path) -> ProcessingPolicy:
    """Load the processing policy for *path*.

    Resolution order:
    1. YAML frontmatter inside *path* itself (only for ``.md`` files).
       A frontmatter block is recognised when both the ``---`` delimiters are
       present and at least one of ``sensitivity`` or ``processing_policy`` is
       present as a top-level key.
    2. Nearest ``.sensitivity.yml`` found by walking from ``path.parent`` up to
       and including ``vault_root``.  Directories above ``vault_root`` are never
       visited.
    3. Default ``ProcessingPolicy()`` when neither source yields a policy.

    Args:
        path:       Absolute path to the source file to check.
        vault_root: Absolute path to the vault root directory.  The directory
                    walk stops here and never climbs higher.

    Returns:
        A ``ProcessingPolicy`` reflecting the most-specific policy found, or the
        default policy when nothing is found.
    """
    # ------------------------------------------------------------------
    # 1. Frontmatter in the file itself (Markdown only)
    # ------------------------------------------------------------------
    if path.suffix.lower() == ".md" and path.is_file():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""

        fm = _parse_frontmatter(text)
        if fm and ("sensitivity" in fm or "processing_policy" in fm):
            pp = fm.get("processing_policy") or {}
            if not isinstance(pp, dict):
                pp = {}
            return _policy_from_dict(
                sensitivity=fm.get("sensitivity", "unknown"),
                pp=pp,
                include_redact_pii=True,
            )

    # ------------------------------------------------------------------
    # 2. Walk parent directories looking for .sensitivity.yml
    # ------------------------------------------------------------------
    # Resolve both paths so comparison is reliable.
    try:
        vault_root_resolved = vault_root.resolve()
        current = path.parent.resolve()
    except OSError:
        return ProcessingPolicy()

    while True:
        sens_file = current / ".sensitivity.yml"
        if sens_file.is_file():
            try:
                raw = sens_file.read_text(encoding="utf-8")
                data = yaml.safe_load(raw)
                if isinstance(data, dict):
                    pp = data.get("processing_policy") or {}
                    if not isinstance(pp, dict):
                        pp = {}
                    return _policy_from_dict(
                        sensitivity=data.get("sensitivity", "unknown"),
                        pp=pp,
                        include_redact_pii=False,  # directory-level files omit redact_pii
                    )
            except (OSError, yaml.YAMLError):
                pass  # corrupted or unreadable — keep walking

        # Stop after processing vault_root; do not go above it.
        if current == vault_root_resolved:
            break
        parent = current.parent
        if parent == current:
            # Filesystem root reached before vault_root — bail out safely.
            break
        current = parent

    # ------------------------------------------------------------------
    # 3. Nothing found — return default policy
    # ------------------------------------------------------------------
    return ProcessingPolicy()


# ---------------------------------------------------------------------------
# Policy enforcement
# ---------------------------------------------------------------------------


def check_policy(policy: ProcessingPolicy, provider: str) -> tuple[bool, str]:
    """Check whether *provider* is allowed to process material under *policy*.

    Args:
        policy:   The ``ProcessingPolicy`` loaded for the source file.
        provider: Identifier of the LLM provider about to receive the file
                  (e.g. ``"anthropic"``).

    Returns:
        ``(True, "")`` when the provider is allowed.
        ``(False, reason)`` when the provider is blocked, where *reason* is a
        human-readable explanation suitable for a CLI error message.
    """
    if not policy.allowed_providers or provider not in policy.allowed_providers:
        return (
            False,
            (
                f"Sensitivity '{policy.sensitivity}': provider '{provider}' not in "
                f"allowed_providers {policy.allowed_providers}"
            ),
        )
    return True, ""
