# Batch Ingest Pipeline — Data Flow Reference

The batch pipeline ingests a directory of source files into the wiki using two
LLM batches (MAP → REDUCE) and a single deterministic writer. No LLM output ever
reaches `wiki/` directly.

---

## Architecture

```
raw/<dir>/
     │  (immutable)
     ▼
1. SCAN          discover + SHA256 dedup → BatchState
     │
     ▼
2. SUBMIT        Haiku extraction batch (MAP: 1 source → 1 SourceExtraction)
     │  (async)
     ▼
3. COLLECT       download results → staging/extraction/<source_key>.json
     │
     ▼
4. NORMALIZE     Unicode, dedup, alias lookup → staging/normalized/<source_key>.json
     │
     ▼
5. RESOLVE       exact + fuzzy + Sonnet batch → staging/resolution/<source_key>.json
     │
     ▼
6. CURATE        group by target → Sonnet curation (REDUCE: N sources → 1 PageMutationPlan)
     │           → staging/curation/<slug>.json
     ▼
7. PLAN          merge all plans → staging/update-plan.json  (dry run, no files written)
     │
     ▼  (user reviews plan, confirms with --plan-confirmed)
     ▼
8. APPLY         QA → optimistic lock → single writer → wiki/ + manifests/sources.yml
     │
     ▼
     wiki/  (updated)
```

---

## Step 1 — Scan

**CLI:** `python3 scripts/batch_ingest.py scan <directory>`

**Module:** `scripts/batch/scanner.py::scan_directory()`

**Input:**
- Directory to scan
- `manifests/sources.yml` (dedup guard)

**Process:**
1. Find all `.md`, `.txt`, `.vtt`, `.srt` files recursively
2. Compute SHA256 per file
3. Apply 3 dedup rules against `sources.yml`:
   - Rule 1: same path + same hash → `skipped_duplicate`
   - Rule 2: different path + same hash → `skipped_duplicate`
   - Rule 3: same path + different hash → `changed-source` (blocked unless `--reingest-changed`)
4. For intra-batch duplicates (same hash seen twice in current scan) → `skipped_duplicate`

**Output:**
- `staging/<batch-id>/manifest.yml` with all items at status `scanned` or `skipped_duplicate`

**Key invariant:** `raw/` is never modified.

---

## Step 2 — Submit (Extraction)

**CLI:** `python3 scripts/batch_ingest.py submit <batch>`

**Modules:** `scripts/batch/extractor.py`, `scripts/batch/anthropic_batch.py` (or `litellm_sync.py`)

**Input:**
- Items at status `scanned` from manifest
- `.claude/agents/source-reader.md` (system prompt base)
- `manifests/taxonomy.yml` (entity types, domains)
- Source files from `raw/`

**Process:**
1. For each `scanned` item: build extraction request
   - System prompt = source-reader rules (stripped of frontmatter) + batch extraction addendum
   - Prompt caching: static block marked `cache_control: {type: ephemeral, ttl: 1h}`
   - Files without timestamps: prepend `L<6-digit>` line numbers (in memory, not written to disk)
   - Structured output: `SourceExtraction` JSON schema
2. Submit as Anthropic Message Batch (up to 5000 req / 200 MB per provider batch)
3. Large logical batches auto-split into multiple provider batches
4. Provider batch IDs stored in manifest `provider_batches.extraction`

**Output:**
- Items updated to status `submitted`
- Provider batch IDs recorded in manifest

**LiteLLM path:** when `provider: litellm`, runs synchronous sequential calls; items go directly to `extracted` status (no separate collect step).

---

## Step 3 — Collect

**CLI:** `python3 scripts/batch_ingest.py collect <batch>` (async path only)

**Module:** `scripts/batch/anthropic_batch.py::collect_extraction_results()`

**Input:**
- Provider batch IDs from manifest
- Anthropic Message Batches API results stream

**Process:**
1. Stream results from API (not all in RAM)
2. For each result, match `custom_id` → `source_key`
3. Validate against `SourceExtraction` schema
4. Save to `staging/<batch>/extraction/<source_key>.json`

**Output:**
- `staging/<batch>/extraction/<source_key>.json` per successful item
- Items updated to `extracted` (success) or `failed_extraction` (error)

**Retry policy:**
- `server_error` / `expired` → include in retry batch (max `max_retries: 2`)
- `invalid_request` → no retry (config/content issue)
- `refusal` → mark `needs-review`
- `max_tokens` → retry once with higher limit

---

## Step 4 — Normalize

**CLI:** `python3 scripts/batch_ingest.py normalize <batch>`

**Module:** `scripts/batch/normalizer.py::normalize_batch()`

**Input:**
- `staging/<batch>/extraction/<source_key>.json` for `extracted` items

**Process (deterministic, no LLM):**
1. Unicode NFC normalization on all text strings
2. Strip whitespace
3. Entity type validation — drop mentions with types not in `taxonomy.yml`
4. Exact deduplication of entity/concept mentions within each source
5. Alias lookup against `manifests/aliases.yml` — resolve known aliases to canonical names
6. Claim `kind` normalization (via `_CLAIM_KIND_ALIASES` in `models.py`)

**Output:**
- `staging/<batch>/normalized/<source_key>.json` (same schema as extraction)
- Items updated to `normalized`

---

## Step 5 — Resolve

**CLI:** `python3 scripts/batch_ingest.py resolve <batch>`

**Module:** `scripts/batch/resolver.py::resolve_batch()`

**Input:**
- `staging/<batch>/normalized/<source_key>.json` for `normalized` items
- `wiki/concepts/*.md` and `wiki/entities/*.md` frontmatter
- `manifests/aliases.yml`

**Process:**
1. Build in-memory lookup: `normalized_name → target_slug` from all wiki pages + aliases
2. For each entity/concept mention in each normalized extraction:
   - **Exact match** → `ResolutionDecision(action="existing", target_slug=..., confidence="high")`
   - **Fuzzy match** above `fuzzy_auto_threshold` (0.85) → auto-resolve
   - **Ambiguous** (multiple candidates or below threshold) → batch to Sonnet
3. Resolution LLM batch: one call per ambiguous mention, very small prompts
   - Input: mention + top candidates with slug/title/aliases/abstract + evidence excerpt
   - Output: `ResolutionDecision` (existing / new / defer)
4. `defer` → never auto-creates a page; mention is skipped in curation

**Output:**
- `staging/<batch>/resolution/<source_key>.json` — dict mapping `mention_key → ResolutionDecision`
- Items updated to `resolved`

---

## Step 6 — Curate

**CLI:** `python3 scripts/batch_ingest.py curate <batch>`

**Modules:** `scripts/batch/grouper.py::group_evidence()`, `scripts/batch/curator.py::run_curation_batch()`

**Input:**
- All normalized extractions + resolution decisions
- Existing wiki pages (`wiki/concepts/*.md`, `wiki/entities/*.md`)

**Process:**
1. **Group (deterministic):** aggregate all claims pointing to the same `(page_type, target_slug)` across all sources in the batch
2. **Curate (LLM):** for each group:
   - Existing page → Sonnet call: existing content + all new evidence → `PageMutationPlan`
   - New page → Sonnet call: evidence bundle + page template → `PageMutationPlan`
   - Model: `curation` (for existing pages, default `claude-4-6-sonnet`) / `curation_new` (for new pages, default `claude-4-6-sonnet`)
   - Structured output: `PageMutationPlan` schema
3. Saves each plan to `staging/<batch>/curation/<slug>.json`

**Key efficiency:** one Sonnet call per target page per batch, regardless of how many sources mention it. A concept mentioned in 47 sources is curated once, not 47 times.

**Output:**
- `staging/<batch>/curation/<slug>.json` per target page
- Items updated to `curated`

---

## Step 7 — Plan (Dry Run)

**CLI:** `python3 scripts/batch_ingest.py plan <batch>`

**Module:** `scripts/batch/planner.py::build_update_plan()`

**Input:**
- All `staging/<batch>/curation/<slug>.json` files
- Current wiki files (for SHA256 baseline — optimistic locking)

**Process (deterministic, no LLM):**
1. Load all `PageMutationPlan` JSONs
2. Tally: concepts (create/update/defer), entities (create/update/defer)
3. Collect all conflict slugs and decision proposals
4. Scan `wiki/concepts/` and `wiki/entities/` for promotion candidates (draft + 2+ sources)
5. Compute SHA256 baseline for each target file
6. Include source page plan entries (one per non-duplicate item)
7. Save to `staging/<batch>/update-plan.json`
8. Print human-readable summary

**Output:**
- `staging/<batch>/update-plan.json`
- Console summary (no files written to `wiki/`)

**The user reviews the plan here.** No wiki modification has occurred yet.

---

## Step 8 — Apply

**CLI:** `python3 scripts/batch_ingest.py apply <batch> --plan-confirmed`

**Modules:** `scripts/batch/qa.py`, `scripts/batch/writer.py`

**Input:**
- `staging/<batch>/update-plan.json`
- `staging/<batch>/curation/*.json`
- `staging/<batch>/normalized/*.json` (for source page rendering)
- `staging/<batch>/resolution/*.json` (for wikilink resolution in source pages)

**Process:**
1. **QA checks** — abort if any critical check fails
2. **Optimistic lock** — abort files modified since plan was built (mark `needs-replan`)
3. **For each concept/entity file:**
   - Load `PageMutationPlan` from `update-plan.json`
   - If file exists: `apply_mutation_to_existing_page()` (append-only)
   - If file is new: `create_new_page()`
   - Write to `.md.tmp` then atomic rename
4. **For each source file:** `render_source_page()` (deterministic, no LLM)
5. **`manifests/sources.yml`:** rewrite in one transaction (not per-item)
6. **`wiki/log.md`:** append single batch log entry
7. **`rebuild_index.py`:** called as subprocess

**Output:**
- Modified/created files in `wiki/sources/`, `wiki/concepts/`, `wiki/entities/`
- Updated `manifests/sources.yml`
- New entry in `wiki/log.md`
- Rebuilt `wiki/index.md`

**Safety:**
- `raw/` is never touched
- No git commit is made automatically
- `require_clean_git: true` (default) — aborts if working tree is dirty before apply

---

## ItemStatus State Machine

```
                   ┌──────────────────────┐
                   │         scanned       │
                   └──────────────────────┘
                            │
               ┌────────────┴─────────────────┐
               ▼ (async)                       ▼ (litellm sync)
        ┌──────────┐                    ┌──────────────┐
        │ submitted│                    │   extracted  │
        └──────────┘                    └──────────────┘
               │                               │
               ▼ (collect)                     │
        ┌──────────┐                           │
        │ extracted│◄──────────────────────────┘
        └──────────┘
               │
               ▼
        ┌──────────┐
        │normalized│
        └──────────┘
               │
               ▼
        ┌──────────┐
        │ resolved │
        └──────────┘
               │
               ▼
        ┌──────────┐
        │  curated │
        └──────────┘
               │
               ▼
        ┌──────────┐
        │  applied │
        └──────────┘

Side exits:
  scanned → skipped_duplicate   (dedup rules 1-3)
  scanned → changed-source      (rule 3, without --reingest-changed)
  submitted/extracted → failed_extraction
  extracted → needs-review      (model refusal)
  applied → needs-replan        (concurrent modification detected at apply time)
```

---

## Resume Semantics

`python3 scripts/batch_ingest.py resume <batch>` inspects item statuses and runs
the next pending step automatically:

1. Any `scanned` items → run `submit`
2. Any `submitted` items + async batches pending → run `collect`
3. Any `extracted` items → run `normalize`
4. Any `normalized` items → run `resolve`
5. Any `resolved` items → run `curate`
6. No `update-plan.json` → run `plan`
7. `update-plan.json` exists → prompt user to review and run `apply --plan-confirmed`

---

## Staging Directory Layout

```
staging/
└── <batch-id>/          e.g. 20260812-transcripts
    ├── manifest.yml           BatchState — source of truth for item statuses
    ├── requests/              built extraction request payloads (pre-submit)
    ├── extraction/
    │   └── <source_key>.json  SourceExtraction (raw from API)
    ├── normalized/
    │   └── <source_key>.json  SourceExtraction (after normalize)
    ├── resolution/
    │   └── <source_key>.json  dict[mention_key → ResolutionDecision]
    ├── grouped/               intermediate evidence groups (optional debug)
    ├── curation/
    │   └── <slug>.json        PageMutationPlan
    ├── update-plan.json       UpdatePlan (dry-run output)
    └── errors/                failed items with error context
```

---

## Configuration Reference (`manifests/batch-ingest.yml`)

Wiki generation language is configured vault-wide, not here — see `language`
in `.wikiforge.yml` (default `pt-BR`). Loaded via
`scripts.batch.config.load_vault_language()` and exposed as
`BatchIngestConfig.language`.

| Key | Default | Effect |
|-----|---------|--------|
| `provider` | `anthropic` | `anthropic` = Anthropic Message Batches (async, 50% discount); `litellm` = synchronous |
| `models_configured` | `true` | If `false`, auto-detect models from proxy catalog |
| `models.extraction` | `anthropic.claude-4-5-haiku` | Model for Batch A (extraction) |
| `models.resolution` | `anthropic.claude-4-6-sonnet` | Model for Resolution Batch |
| `models.curation` | `anthropic.claude-4-6-sonnet` | Model for Batch B, existing pages |
| `models.curation_new` | `anthropic.claude-4-6-sonnet` | Model for Batch B, new pages |
| `chunking.target_tokens` | `100000` | Max tokens per transcript chunk |
| `resolution.fuzzy_auto_threshold` | `0.85` | Below this → goes to LLM for resolution |
| `quality.critical_claim_locator_rate` | `1.0` | Required locator rate for decision/requirement/constraint/risk |
| `quality.minimum_claim_locator_rate` | `0.95` | Minimum overall locator rate |
| `apply.require_clean_git` | `true` | Abort apply if working tree is dirty |
| `apply.optimistic_locking` | `true` | Skip files modified since plan was built |
