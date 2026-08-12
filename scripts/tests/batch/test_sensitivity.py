"""Tests for scripts/batch/sensitivity.py — ProcessingPolicy, load_policy, check_policy."""

from pathlib import Path

import pytest

from scripts.batch.sensitivity import ProcessingPolicy, check_policy, load_policy


# ---------------------------------------------------------------------------
# check_policy — unit tests (no I/O)
# ---------------------------------------------------------------------------


def test_default_policy_allows_anthropic():
    """A zero-argument ProcessingPolicy must pass the default provider."""
    policy = ProcessingPolicy()
    ok, reason = check_policy(policy, "anthropic")
    assert ok is True
    assert reason == ""


def test_policy_blocks_non_allowed_provider():
    """confidential policy with empty allowed_providers rejects any provider."""
    policy = ProcessingPolicy(sensitivity="confidential", allowed_providers=[])
    ok, reason = check_policy(policy, "anthropic")
    assert ok is False
    assert "anthropic" in reason
    assert "confidential" in reason


def test_policy_allows_listed_provider():
    """Provider present in allowed_providers is accepted."""
    policy = ProcessingPolicy(
        sensitivity="internal", allowed_providers=["anthropic", "openai"]
    )
    ok, _ = check_policy(policy, "anthropic")
    assert ok is True


def test_check_policy_empty_allowed_providers_blocks_all():
    """Empty allowed_providers list blocks every provider, regardless of sensitivity."""
    policy = ProcessingPolicy(allowed_providers=[])
    ok, _ = check_policy(policy, "openai")
    assert ok is False


# ---------------------------------------------------------------------------
# load_policy — filesystem tests using tmp_path
# ---------------------------------------------------------------------------


def test_load_policy_default_for_plain_file(tmp_path: Path):
    """Plain file with no frontmatter and no .sensitivity.yml yields safe defaults."""
    f = tmp_path / "plain.md"
    f.write_text("# Hello")
    policy = load_policy(f, tmp_path)
    assert policy.sensitivity == "unknown"
    assert "anthropic" in policy.allowed_providers


def test_load_policy_from_md_frontmatter(tmp_path: Path):
    """YAML frontmatter inside an .md file overrides the default policy."""
    f = tmp_path / "secret.md"
    f.write_text(
        "---\n"
        "sensitivity: confidential\n"
        "processing_policy:\n"
        "  allowed_providers: []\n"
        "  require_confirmation: true\n"
        "---\n"
        "# Secret"
    )
    policy = load_policy(f, tmp_path)
    assert policy.sensitivity == "confidential"
    assert policy.allowed_providers == []
    assert policy.require_confirmation is True


def test_load_policy_from_sensitivity_yml(tmp_path: Path):
    """A .sensitivity.yml in the same directory is used when no frontmatter is present."""
    sens_file = tmp_path / ".sensitivity.yml"
    sens_file.write_text(
        "sensitivity: internal\n"
        "processing_policy:\n"
        "  allowed_providers: [anthropic]\n"
        "  require_confirmation: false\n"
    )
    f = tmp_path / "doc.md"
    f.write_text("# Doc")
    policy = load_policy(f, tmp_path)
    assert policy.sensitivity == "internal"
    assert "anthropic" in policy.allowed_providers


def test_load_policy_sensitivity_yml_in_parent(tmp_path: Path):
    """A .sensitivity.yml in a parent directory applies to files in subdirectories."""
    subdir = tmp_path / "sub"
    subdir.mkdir()
    sens_file = tmp_path / ".sensitivity.yml"
    sens_file.write_text(
        "sensitivity: restricted\n"
        "processing_policy:\n"
        "  allowed_providers: []\n"
    )
    f = subdir / "doc.pdf"
    f.write_bytes(b"fake pdf")
    policy = load_policy(f, tmp_path)
    assert policy.sensitivity == "restricted"
    assert policy.allowed_providers == []
