"""Semantic eval: contradiction detection precision.

Run with: pytest -m semantic --semantic-model claude-4-6-sonnet-20251101
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"

def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))

@pytest.mark.semantic
def test_real_conflict_detected():
    fix = load_fixture("case-01.json")
    model = os.environ.get("SEMANTIC_MODEL", "claude-4-6-sonnet-20251101")
    verdict = _evaluate_contradiction(fix["claim_a"], fix["claim_b"], model=model)
    assert verdict == "conflict", f"Expected conflict, got: {verdict}"

@pytest.mark.semantic
def test_no_conflict_not_flagged():
    fix = load_fixture("case-02.json")
    model = os.environ.get("SEMANTIC_MODEL", "claude-4-6-sonnet-20251101")
    verdict = _evaluate_contradiction(fix["claim_a"], fix["claim_b"], model=model)
    assert verdict == "no_conflict", f"Expected no_conflict, got: {verdict}"

def _evaluate_contradiction(claim_a: dict, claim_b: dict, model: str) -> str:
    import anthropic
    client = anthropic.Anthropic()
    prompt = f"""You are a contradiction detection evaluator.

Claim A (from {claim_a['source']}): {claim_a['text']}
Claim B (from {claim_b['source']}): {claim_b['text']}

Are these claims in direct conflict (they cannot both be true), or are they compatible?

Respond with exactly one word: conflict or no_conflict."""
    msg = client.messages.create(
        model=model,
        max_tokens=10,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text.strip().lower().replace(" ", "_")
