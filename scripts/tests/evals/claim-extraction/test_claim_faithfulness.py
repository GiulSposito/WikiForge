"""Semantic eval: faithfulness of claim extraction. Requires LLM evaluator.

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
def test_faithful_claim_extraction():
    """A faithful extraction is verified as faithful by the evaluator."""
    fix = load_fixture("case-01.json")
    model = os.environ.get("SEMANTIC_MODEL", "claude-4-6-sonnet-20251101")
    verdict = _evaluate_faithfulness(
        fix["transcript_excerpt"],
        fix["extracted_claim"],
        fix["evaluation_criteria"],
        model=model,
    )
    assert verdict == "faithful", f"Expected faithful, got: {verdict}"

@pytest.mark.semantic
def test_unfaithful_claim_extraction():
    """An unfaithful extraction is flagged by the evaluator."""
    fix = load_fixture("case-02.json")
    model = os.environ.get("SEMANTIC_MODEL", "claude-4-6-sonnet-20251101")
    verdict = _evaluate_faithfulness(
        fix["transcript_excerpt"],
        fix["extracted_claim"],
        fix["evaluation_criteria"],
        model=model,
    )
    assert verdict == "unfaithful", f"Expected unfaithful, got: {verdict}"

def _evaluate_faithfulness(excerpt: str, claim: dict, criteria: str, model: str) -> str:
    """Call LLM evaluator to assess claim faithfulness."""
    import anthropic
    client = anthropic.Anthropic()
    prompt = f"""You are a faithfulness evaluator for a knowledge extraction system.

Source excerpt: {excerpt}

Extracted claim: {claim['text']}
Kind: {claim['kind']}

Evaluation criteria: {criteria}

Is this claim FAITHFUL (accurately represents the source without adding/removing information) or UNFAITHFUL?

Respond with exactly one word: faithful or unfaithful."""
    msg = client.messages.create(
        model=model,
        max_tokens=10,
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text.strip().lower()
