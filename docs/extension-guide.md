# Extension Guide

How to add new capabilities to WikiForge. Four extension patterns are covered:

1. [Add a new slash command (skill)](#1-add-a-new-slash-command-skill)
2. [Add a new subagent](#2-add-a-new-subagent)
3. [Add a new wiki page type](#3-add-a-new-wiki-page-type)
4. [Add a new batch pipeline step](#4-add-a-new-batch-pipeline-step)

---

## 1. Add a New Slash Command (Skill)

Skills are slash commands that Claude Code can invoke. Each skill is a Markdown file
that Claude reads and follows as instructions.

### Files to create

```
.claude/skills/<skill-name>/
  SKILL.md        ← required; instructions Claude follows when skill is invoked
  references/     ← optional; supporting reference files the skill can read
```

### Files to modify

| File | Change |
|------|--------|
| `CLAUDE.md` | Add a row to the Task Routing table: `| Description | \`/skill-name\` → \`.claude/skills/skill-name/SKILL.md\` |` |
| `README.md` | Add a `### /skill-name` section with description and examples |

### SKILL.md structure

```markdown
---
name: skill-name
description: One-line description of what this skill does.
---

# Skill Name

## Trigger
When to use this skill.

## Protocol

### Step 1: ...
### Step 2: ...
...

### Final step: Report
Return a structured summary with: files created/updated, issues found, etc.
```

### Rules for skills

- Skills may invoke subagents — use `delegate to \`<agent-name>\` subagent`
- Skills must follow quality rules from `CLAUDE.md` (no silent conflict resolution, no duplicate concepts, etc.)
- If the skill writes wiki files, include the operational checklist from `CLAUDE.md` in the final step
- If the skill touches `manifests/sources.yml`, follow the exact YAML format in `SKILL.md` for `wiki-ingest`

---

## 2. Add a New Subagent

Subagents are specialized roles invoked by skills for focused tasks. They keep the
main context window clean by handling one well-defined job.

### Files to create

```
.claude/agents/<agent-name>.md
```

### Files to modify

| File | Change |
|------|--------|
| `CLAUDE.md` | Add row to the "When to use subagents" table |
| `README.md` | Add row to the Subagents table |
| Calling skill's `SKILL.md` | Add `delegate to \`agent-name\` subagent` in the appropriate step |

### Agent file structure

```markdown
---
name: agent-name
description: One-line description for the "When to use" table.
---

# Agent Name

## Role
What this agent's job is. One or two sentences.

## Rules
- Specific constraints this agent must follow
- Quality rules relevant to its domain
- What it must NOT do

## Output format
What the agent returns (Markdown, JSON, structured text).
```

### When to use subagents vs. inline steps

Use a subagent when:
- The task requires reading many files (protects main context window)
- The task is reused across multiple skills
- The task requires a distinct epistemic perspective (e.g. `contradiction-reviewer` should be unbiased)

Do NOT use a subagent for:
- Simple single-file reads or writes
- Tasks that are only used once and are brief

---

## 3. Add a New Wiki Page Type

A page type defines a new category of knowledge. Adding one requires changes across
the taxonomy, templates, validation, and index.

### Files to modify

| File | Change | Notes |
|------|--------|-------|
| `manifests/taxonomy.yml` | Add entry to `page_types` and `tag_prefixes` lists | Source of truth for validators |
| `.claude/skills/wiki-ingest/references/page-templates.md` | Add a Markdown template for the new type | Follow the existing template format |
| `scripts/validate_frontmatter.py` | Ensure the new type is recognized | Usually automatic if taxonomy.yml is updated |
| `scripts/validate_links.py` | Add the new directory to the scan list if needed | |
| `scripts/rebuild_index.py` | Add the new directory to the index scan | |
| `wiki/index.md` | Add a section for the new type | Or run `rebuild_index.py` |
| `CLAUDE.md` | Add the new type to the layer description and checklist if relevant | |
| `README.md` | Add the new type to the Type Taxonomy table | |

### Required frontmatter fields for new page type

All wiki pages require: `type`, `status`, `confidence`, `created`, `updated`, `aliases`, `abstract`, `sources`, `tags`.

If the new type needs additional required fields, add them to:
- The page template in `page-templates.md`
- The validation logic in `validate_frontmatter.py`

### Create the wiki directory

```bash
mkdir -p wiki/<new-type-plural>/
touch wiki/<new-type-plural>/.gitkeep
```

### Example: adding a `glossary` type

1. `manifests/taxonomy.yml`: add `glossary` to `page_types`, add `wiki/glossary` to `tag_prefixes`
2. `page-templates.md`: add `## Glossary Template` section
3. `scripts/rebuild_index.py`: add `wiki/glossary/` to directory scan
4. `mkdir -p wiki/glossary/`
5. `CLAUDE.md`: update Architecture section and Operational Checklist
6. `README.md`: update Type Taxonomy table

---

## 4. Add a New Batch Pipeline Step

The batch pipeline steps are sequential. Each step reads inputs from `staging/`,
performs work, and writes outputs back to `staging/`. Only the final Apply step
writes to `wiki/`.

### Decision: where to insert the new step

- **Before normalize**: the step needs raw extraction data
- **Between normalize and resolve**: the step enriches normalized data before resolution
- **Between curate and plan**: the step processes mutation plans before they are merged
- **Before apply**: QA-like step that can abort the pipeline

### Files to create

```
scripts/batch/<step-name>.py
scripts/tests/batch/test_<step-name>.py
```

### Files to modify

| File | Change |
|------|--------|
| `scripts/batch_ingest.py` | Add `cmd_<step>` function; add subparser entry; update `cmd_resume()` to include the new step |
| `scripts/batch/models.py` | Add any new Pydantic models for the step's input/output |
| `scripts/batch/state.py` | Add new `ItemStatus` literal values if needed (also update `ItemStatus` type alias in `models.py`) |
| `docs/batch-pipeline.md` | Document the new step |

### Step module template

```python
"""
<step-name>.py — What this step does.

Input:  staging/<batch>/previous-step/*.json
Output: staging/<batch>/this-step/*.json
"""

from __future__ import annotations
from pathlib import Path
from .state import BatchState

def run_step(state: BatchState, vault_root: Path) -> int:
    """Returns count of successfully processed items."""
    items = state.items_by_status("previous-status")
    
    for item in items:
        # read input
        input_path = state.batch_dir / "previous-step" / f"{item.source_key}.json"
        if not input_path.exists():
            continue
        
        # process
        result = ...
        
        # write output
        output_path = state.batch_dir / "this-step" / f"{item.source_key}.json"
        output_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        
        # update status
        state.update_status(item.source_key, "new-status")
    
    return len(items)
```

### Integrating into the CLI

In `batch_ingest.py`:

```python
def cmd_step(args: argparse.Namespace) -> int:
    batch_dir = Path(args.batch).resolve()
    state = _load_state(batch_dir)
    if state is None:
        return 1
    
    from scripts.batch.<step-name> import run_step
    from scripts.batch.progress import pipeline_header
    pipeline_header("<Step Name>")
    count = run_step(state, _VAULT_ROOT)
    print(f"Processed: {count} items")
    state.save()
    return 0
```

Then add to `build_parser()`:

```python
p_step = sub.add_parser("<step>", help="<one-line description>")
p_step.add_argument("batch", help="Path to staging/batch directory")
p_step.set_defaults(func=cmd_step)
```

And update `cmd_resume()` to add the new step in the correct position in the sequence.

### Writing tests for the new step

Use the pattern from existing tests. Key rules:
- Use `scripts/tests/batch/fixtures/` as source material where possible
- Test the happy path AND error paths (missing input file, malformed data)
- Verify status transitions on `BatchItem`
- Verify output files are written to the correct location
- Verify idempotency: running the step twice produces the same result

```python
# scripts/tests/batch/test_<step-name>.py

from pathlib import Path
import pytest
from scripts.batch.state import BatchState, BatchItem, make_batch_id, STAGING_ROOT

FIXTURES = Path(__file__).parent / "fixtures"

@pytest.fixture
def batch_state(tmp_path):
    state = BatchState.create("test-step", ...)
    # ... add items
    return state

def test_step_processes_items(batch_state, tmp_path):
    from scripts.batch.<step-name> import run_step
    count = run_step(batch_state, tmp_path)
    assert count > 0
    # verify output files
    # verify status transitions

def test_step_idempotent(batch_state, tmp_path):
    from scripts.batch.<step-name> import run_step
    run_step(batch_state, tmp_path)
    run_step(batch_state, tmp_path)  # second run should not duplicate
    # verify no duplicate outputs
```

---

## Critical Invariants — Never Violate

These apply to all extensions:

1. **`raw/` is immutable.** No skill, agent, or pipeline step may write to or delete from `raw/`.

2. **Single writer pattern.** Only `scripts/batch/writer.py` may modify `wiki/` and `manifests/sources.yml`. New pipeline steps that produce plans should follow the same pattern: produce a JSON plan, let the writer apply it.

3. **No silent conflict resolution.** When a new claim conflicts with existing knowledge, set `status: conflict`, document both positions, propose a `wiki/questions/` page. Never pick a winner silently.

4. **Every claim must cite its source.** Any content added to concept, entity, or synthesis pages must include `([[source-slug]])`.

5. **No duplicate concept pages.** Always check `manifests/aliases.yml` and `wiki/concepts/` before creating. Add an alias instead.

6. **No auto-commit.** No skill, agent, or pipeline step should run `git commit`. The user always reviews the diff first.

7. **Optimistic locking in writer.** When modifying wiki files that were part of a plan, check SHA256 baseline before writing. Skip files that changed since the plan was built.

8. **All taxonomy values must be in taxonomy.yml.** Scripts validate against this file. Adding undeclared values breaks validation.
