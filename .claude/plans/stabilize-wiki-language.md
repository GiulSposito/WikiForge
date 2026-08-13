# Stabilize wiki generation language

## Problem

Wiki pages (especially `synthesis`/`concept` pages) come out in a mix of
English and Portuguese depending on which command/agent produced them. Root
cause is two independent, uncoordinated mechanisms:

1. **Batch pipeline** (`scripts/batch/*.py`) already has a `wiki_language`
   setting (`source`/`pt`/`en`) in `manifests/batch-ingest.yml`, but it
   defaults to `"source"` — i.e. it mirrors each document's own language, so a
   mixed-language raw corpus produces a mixed-language wiki.
2. **Interactive skills/agents** (`/wiki-ingest`, `/wiki-ref`,
   `/concept-synthesis`, and the `source-reader` / `concept-curator` /
   `entity-curator` / `contradiction-reviewer` subagents) have **no language
   directive at all**. Some skill files are written in English (e.g.
   `concept-synthesis/SKILL.md` is 100% English), others in Portuguese
   (`concept-curator.md`), and the model tends to leak the instruction
   language into the generated page — this is the direct cause of English
   synthesis pages appearing in an otherwise Portuguese vault.

There's also a vestigial `.wikiforge.yml` at the vault root
(`vault_root`, `engine_version`, `wiki_language: source`) — a leftover from
the `.mywikillm.yml` rename that was explicitly noted as "no code reads it
yet." It's the natural home for a real vault-wide setting, so this plan
activates it instead of introducing a second config file.

## Design

**Single source of truth: `.wikiforge.yml`**
- Field renamed `wiki_language` → `language` (never wired up before, so no
  compat concern). Default value: `pt-BR`.
- Accepts any locale-ish code (`pt-BR`, `en-US`, `es-ES`, ...) — prose
  generation (LLM-facing instructions) is generated dynamically from
  whatever code is configured, not limited to a closed pt/en enum.
- `source` remains a supported opt-out value (mirror each document's
  language) but is no longer the default.
- `manifests/batch-ingest.yml` loses its own `wiki_language` key (was a
  duplicate, unrelated to `.wikiforge.yml`) — one field, one file.

**Known limitation (flagging explicitly, not hiding it):** the
Python-rendered section headers (`## Definition` vs `## Definição`, etc. in
`renderer.py`/`writer.py`) are deterministic strings, not LLM output — they
can't be dynamically translated into arbitrary locales. They'll keep
supporting the two existing families (`pt-*` → Portuguese headers, anything
else → English headers), while free-form prose (abstracts, definitions,
claims, synthesis text) follows the configured locale exactly. This only
affects structural headings, not content language.

**Out of scope:** no page frontmatter schema change (language is a
generation-time directive, not stored per-page metadata), and no retroactive
translation of already-ingested pages — this only stabilizes future
generation.

## Files to change

### Group A — Config (2 files)
- `.wikiforge.yml` — add `language: pt-BR` (replacing `wiki_language`), with
  a comment documenting accepted values.
- `manifests/batch-ingest.yml` — remove the `wiki_language` key and its
  comment block.

### Group B — Batch pipeline Python (4 files, mechanical rename + dynamic instructions)
- `scripts/batch/config.py` — add a small loader that reads `.wikiforge.yml`
  and populates `BatchIngestConfig.language` (renamed from `wiki_language`,
  default `"pt-BR"` if the file/field is absent).
- `scripts/batch/extractor.py` — rename `wiki_language` param → `language`;
  replace the closed `_LANGUAGE_INSTRUCTIONS` dict with an instruction
  built from the configured locale code (small locale→friendly-name lookup
  for common codes, fallback to echoing the raw code for anything else).
- `scripts/batch/curator.py` — same rename + dynamic instruction for
  `_CURATION_LANGUAGE_INSTRUCTIONS`.
- `scripts/batch/renderer.py` / `scripts/batch/writer.py` — rename param;
  `_get_labels`/`_get_page_labels` normalize `pt-*` → existing `"pt"` label
  set, everything else → `"en"` label set (see limitation above).

### Group C — Interactive skills (4 files, add explicit Step 0 / Language note)
- `.claude/skills/wiki-ingest/SKILL.md` — new **Step 0: Language** before
  Step 1: read `.wikiforge.yml`'s `language` field (default `pt-BR`), write
  all generated page prose in that language for the rest of the run.
- `.claude/skills/wiki-ref/SKILL.md` — same Step 0 (Step 4 fills multi-
  paragraph summaries — currently no language rule at all).
- `.claude/skills/concept-synthesis/SKILL.md` — same Step 0 (highest-priority
  fix — this file is 100% English today with zero language handling, and is
  the most likely direct source of the English-synthesis-page symptom).
- `.claude/skills/wiki-query/SKILL.md` — one-line note on its persistence
  step: proposed synthesis/question/decision pages follow the same rule.

### Group D — Subagents (4 files, short "## Language" section)
- `.claude/agents/source-reader.md` — worded to defer to a more specific
  instruction if one is appended after it (this file doubles as the literal
  system-prompt base for the batch extractor via
  `extractor.py:_load_source_reader`, which already appends its own dynamic
  language instruction — must not conflict for that path).
- `.claude/agents/concept-curator.md`, `.claude/agents/entity-curator.md`,
  `.claude/agents/contradiction-reviewer.md` — plain language note (these
  are interactive-only, no batch-side duplicate to reconcile with).
- `wiki-linter.md` skipped — confirmed read/report-only, never persists
  prose to a wiki page.

### Group E — Project-level policy (2 files)
- `CLAUDE.md` — new short "## Language" section (near Quality Rules)
  stating the policy and pointing at `.wikiforge.yml`, as a always-loaded
  backstop for the main session.
- `docs/batch-pipeline.md` — update the existing `wiki_language` references
  to the renamed field and new config location (this doc is already being
  touched this session per git status).

## Verification
- `python3 scripts/validate_frontmatter.py && python3 scripts/validate_links.py`
  after touching any page-template-adjacent doc.
- Spot-check: run `/concept-synthesis` on an existing English-drifted concept
  page and confirm the rewrite comes back in `pt-BR`.
- Batch side: `python3 -c "from scripts.batch.config import load_config; c = load_config(); print(c.language)"`
  should print `pt-BR` with no `manifests/batch-ingest.yml` override.
