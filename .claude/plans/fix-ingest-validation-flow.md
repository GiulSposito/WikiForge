# Plan: Fix Ingest Validation Flow

## Problem

The user reported two categories of issues:

1. **README.md shows validation as a manual post-ingest step** — after `/wiki-ingest`, the README tells the user to manually run `python scripts/validate_frontmatter.py` and `python scripts/validate_links.py`. But the wiki-ingest SKILL.md already has a mandatory **Step 10** that runs `python3 scripts/wiki_lint.py` automatically. The README is misleading.

2. **Wrong validation invocation in batch-ingest contexts** — in README.md (bulk workflow) and in wiki-ingest-batch SKILL.md (Step 8), validation uses individual Python scripts or suggests `/wiki-lint` as optional. Inside Claude Code the correct invocation is `/wiki-lint`. After a batch ingest it should run automatically, not be a suggestion.

3. **Git operations presented as mandatory** — `git diff`, `git add`, `git commit` are shown as required steps, but git versioning is optional.

## Findings

| Location | Finding |
|----------|---------|
| `wiki-ingest` SKILL.md Step 10 | ✅ Already runs `python3 scripts/wiki_lint.py` — validation is built in |
| `wiki-ingest` SKILL.md Step 11 | ✅ Correctly says to run `/wiki-lint` after 3+ sources |
| `wiki-ingest-batch` SKILL.md Step 8 | ❌ Runs 3 individual scripts, then *suggests* `/wiki-lint` — should invoke the wiki-lint protocol directly |
| README.md `/wiki-ingest` section (lines 147–155) | ❌ Shows manual validation scripts as required post-ingest steps |
| README.md "Typical Workflow: single source" (lines 325–332) | ❌ Step 4 "Review" repeats manual validation scripts |
| README.md "Typical Workflow: bulk" (line 350–353) | ❌ Uses `python scripts/wiki_lint.py` — should say `/wiki-lint` for Claude Code context |
| README.md "Validation Scripts" section | ⚠️ Lists Python scripts only — no mention that `/wiki-lint` is preferred inside Claude Code |

## Changes

### 1. `README.md` — `/wiki-ingest` section (lines 147–155)

**Remove** the manual validation scripts block. Replace with a note that validation is automatic and git is optional.

**Before:**
```
**After ingesting, always review before committing:**

git diff --stat
python scripts/validate_frontmatter.py
python scripts/validate_links.py
git add wiki/ manifests/
git commit -m "Ingest: <source title>"
```

**After:**
```
**After ingesting (git versioning — optional):**

git diff --stat
git add wiki/ manifests/
git commit -m "Ingest: <source title>"

> Validation (frontmatter, links, orphans) runs automatically as the final step of `/wiki-ingest`.
> For a full semantic health check run `/wiki-lint`.
```

---

### 2. `README.md` — "Typical Workflow: Ingesting a single source" (lines 325–332)

**Remove** Step 4 "Review" (validation scripts). **Rename** Step 5 "Commit" as optional.

**Before:**
```
# 4. Review
git diff --stat
python scripts/validate_frontmatter.py
python scripts/validate_links.py

# 5. Commit
git add wiki/ manifests/
git commit -m "Ingest: Paper Title"
```

**After:**
```
# 4. Commit (optional — only if tracking the wiki with git)
git diff --stat
git add wiki/ manifests/
git commit -m "Ingest: Paper Title"
```

---

### 3. `README.md` — "Typical Workflow: Ingesting a directory in bulk" (lines 350–353)

**Replace** the single "Validate and commit" step with two separate steps: health check (using `/wiki-lint` for Claude Code / `python scripts/wiki_lint.py` for CLI-only) and optional commit.

**Before:**
```
# 3. Validate and commit
python scripts/wiki_lint.py
git add wiki/ manifests/
git commit -m "Batch ingest: weekly meetings"
```

**After:**
```
# 3. Health check
# Option A (Claude Code): /wiki-lint runs automatically at the end of /wiki-ingest-batch
# Option B (CLI only — after wikiforge apply):
python scripts/wiki_lint.py

# 4. Commit (optional — only if tracking the wiki with git)
git add wiki/ manifests/
git commit -m "Batch ingest: weekly meetings"
```

---

### 4. `README.md` — "Validation Scripts" section

Add a note at the top clarifying that `/wiki-lint` is preferred inside Claude Code.

**Add before existing content:**
```
> Inside Claude Code, use `/wiki-lint` — it runs all scripts below plus semantic checks and saves
> a full report to `outputs/reports/`. The scripts below are for direct CLI use or CI pipelines.
```

---

### 5. `.claude/skills/wiki-ingest-batch/SKILL.md` — Step 8

**Replace** the 3 individual script calls + "Consider running /wiki-lint" suggestion with a direct instruction to execute the full wiki-lint protocol. Validation after batch ingest should be mandatory, not optional.

**Before:**
```
After apply, run post-apply validation:

python3 scripts/validate_frontmatter.py
python3 scripts/validate_links.py
python3 scripts/find_orphans.py

Present any errors to the user.

Then suggest:
Consider running /wiki-lint for a full semantic health check.
```

**After:**
```
After apply, run a full wiki health check by following the wiki-lint protocol
(`.claude/skills/wiki-lint/SKILL.md`). Do NOT suggest it — execute it as a mandatory
step of the batch ingest flow. This means:

- Running `python3 scripts/wiki_lint.py` for deterministic checks (frontmatter, links, orphans)
- Performing all semantic checks (near-duplicates, index gaps, promotion candidates, etc.)
- Saving the full report to `outputs/reports/wiki-lint-YYYY-MM-DD.md`

Present all findings to the user before closing the session.
```

## Files to change

1. `README.md` — 4 edits
2. `.claude/skills/wiki-ingest-batch/SKILL.md` — 1 edit (Step 8)

No changes needed to `wiki-ingest/SKILL.md` (already correct).
