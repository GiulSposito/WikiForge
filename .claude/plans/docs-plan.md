# Plan: Codebase Reference Documentation in docs/

## What the codebase is

WikiForge is a **knowledge operating system** built on the Karpathy LLM Wiki pattern.
Raw source documents are compiled by Claude Code into a structured, interlinked,
versioned Markdown knowledge base in `wiki/`. Obsidian is the reading interface;
Git is the audit ledger.

**Two complementary docs already exist and must NOT be duplicated:**
- `CLAUDE.md` — operational constitution (task routing, quality rules, security, invariants)
- `README.md` — user guide (slash commands, workflows, page types, validation scripts)

**What is missing (why this plan exists):**
Claude Code currently has no structured reference for the Python codebase internals
(batch pipeline modules, data flow, extension points, test structure). A future
session adding a new feature or fixing a bug in `scripts/batch/` has to re-read
all source files from scratch.

---

## Files to create

### `docs/index.md`
Master lookup table: what each file in the project does, one line per entry.
Organized by layer (raw, wiki, scripts, manifests, .claude). Purpose: answer
"where is X?" without reading source files.

### `docs/codebase-map.md`
Developer reference for the Python codebase. For each module in `scripts/batch/`:
- File path
- Public functions/classes (with signatures)
- What it consumes and produces
- Which modules it calls

Also covers: `scripts/batch_ingest.py` (CLI subcommands), validation scripts,
test structure.

### `docs/batch-pipeline.md`
Technical data flow reference for the 8-step batch ingest pipeline. For each step:
- Input: what data it reads (files, state attributes)
- Process: what it does
- Output: what files/state it writes
- CLI command to run it
- Error modes

Includes the `ItemStatus` state machine diagram.

### `docs/extension-guide.md`
How to add new features. Covers four extension patterns:
1. Add a new slash command (skill)
2. Add a new subagent
3. Add a new wiki page type (requires taxonomy.yml + page-templates + validators)
4. Add a new batch pipeline step

Each pattern lists: files to create, files to modify, tests to write.

---

## Files NOT to create

- No documentation of skills/agents in prose — they are already self-documented
  in their SKILL.md / agent .md files under `.claude/`
- No duplication of CLAUDE.md content (quality rules, wikilink conventions,
  frontmatter schema) — link to CLAUDE.md instead
- No duplication of README.md content (slash commands, page types, workflows)
- No modification of `docs/archive/` — those are historical planning docs

---

## Scope

4 new files under `docs/`. No changes to `wiki/`, `scripts/`, `.claude/`,
`manifests/`, or any existing file.
