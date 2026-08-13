# Codebase Map — Python Modules

Developer reference for the Python codebase. Covers the batch pipeline modules,
validation scripts, and CLI. For the data flow between steps see `docs/batch-pipeline.md`.

---

## scripts/batch_ingest.py — CLI Entry Point

The public command-line interface. Each subcommand maps to one pipeline step.

| Subcommand | Function | Pipeline step |
|-----------|----------|--------------|
| `scan <dir>` | `cmd_scan` | Discover + dedup files; create `BatchState` |
| `submit <batch>` | `cmd_submit` | Extract via Anthropic Batches or LiteLLM sync |
| `status <batch>` | `cmd_status` | Poll Anthropic batch processing status |
| `collect <batch>` | `cmd_collect` | Download async extraction results |
| `normalize <batch>` | `cmd_normalize` | Normalize + dedup mentions |
| `resolve <batch>` | `cmd_resolve` | Map mentions to canonical wiki slugs |
| `curate <batch>` | `cmd_curate` | Run curation batch → `PageMutationPlan`s |
| `plan <batch>` | `cmd_plan` | Dry-run summary (no files written) |
| `apply <batch> --plan-confirmed` | `cmd_apply` | Write to wiki (QA → optimistic lock → writer) |
| `resume <batch>` | `cmd_resume` | Auto-detect and run next pending step |
| `run <dir>` | `cmd_run` | End-to-end: scan → plan (stops before apply) |
| `models` | `cmd_models` | Verify model configuration for LiteLLM proxy |

**Key constant:** `_VAULT_ROOT = Path(__file__).parent.parent` — all paths resolve from here.

---

## scripts/batch/models.py — Pydantic Data Models

Defines the data contracts between pipeline stages. All models use Pydantic v2.

### SourceExtraction (Batch A output — extraction)

```python
class SourceExtraction(BaseModel):
    schema_version: Literal["1"]
    title: str
    authors: list[str]
    source_date: str | None
    participants: list[str]
    factual_summary: str
    claims: list[Claim]
    entities: list[EntityMention]
    concepts: list[ConceptMention]
    open_questions: list[OpenQuestion]
    internal_tensions: list[InternalTension]
```

**Claim.kind** valid values: `fact`, `decision`, `requirement`, `constraint`, `risk`, `plan`, `opinion`, `uncertainty`. Aliases in `_CLAIM_KIND_ALIASES` are normalized on load (e.g. `"recommendation"` → `"plan"`).

**Claim.locator**: `timestamp_start`, `timestamp_end`, `line_start`, `line_end`, `speaker`. Required for critical claims (`decision`, `requirement`, `constraint`, `risk`).

**EntityMention.entity_type** valid values: `company`, `person`, `product`, `tool`, `organization`, `framework`, `place` (validated against `taxonomy.yml` by `normalizer.py`).

### ResolutionDecision (Resolution Batch output)

```python
class ResolutionDecision(BaseModel):
    action: Literal["existing", "new", "defer"]
    target_slug: str | None       # for action="existing"
    canonical_name: str | None
    alias_to_add: str | None
    suggested_slug: str | None    # for action="new"
    confidence: Literal["high", "medium", "low"]
```

- `existing` → mention maps to a known wiki page slug
- `new` → no match; page should be created
- `defer` → ambiguous; skip (never auto-create)

### PageMutationPlan (Batch B output — curation)

```python
class PageMutationPlan(BaseModel):
    page_type: Literal["concept", "entity"]
    action: Literal["create", "update", "defer"]
    slug: str
    title: str
    aliases_to_add: list[str]
    claims_to_add: list[ClaimAddition]
    relations_to_add: list[RelationAddition]
    conflicts: list[Conflict]
    proposed_open_questions: list[str]
    proposed_decisions: list[str]
    abstract: str | None          # create-only
    definition: str | None        # create-only
```

**Append-only constraint:** The LLM may only propose `create`, `ADD`, or `SET conflict`. It cannot propose `delete`, `replace`, or `rename`.

**Conflict.conflict_type** values: `direct`, `partial`, `different-data`, `divergent-interpretation`, `stale`.

### ItemStatus (lifecycle values)

```
scanned → submitted → extracted → normalized → resolved → curated → applied
          (async)
scanned → submitted → extracted (sync, litellm path — no "submitted" wait)

Error states: skipped_duplicate, changed-source, failed_extraction, needs-review, needs-replan
```

---

## scripts/batch/state.py — Batch State Persistence

Manages `staging/<batch-id>/manifest.yml`.

### BatchState

```python
@dataclass
class BatchState:
    batch_id: str
    batch_dir: Path
    created_at: str
    baseline_git_head: str         # for rollback reference
    extraction_model: str
    resolution_model: str
    curation_model: str
    provider_batches: dict[str, list[str]]  # e.g. {"extraction": ["batch_..."], ...}
    items: list[BatchItem]
```

**Key methods:**
- `BatchState.create(batch_id, ...)` — creates staging dirs + manifest
- `BatchState.load(batch_dir)` — loads from manifest.yml
- `state.save()` — atomic write-then-rename to manifest.yml
- `state.update_status(source_key, status, **kwargs)` — update one item
- `state.items_by_status(*statuses)` — filter items by status

### BatchItem

```python
@dataclass
class BatchItem:
    source_key: str      # e.g. "meeting-001-a821e682"
    custom_id: str       # e.g. "src_meeting-001-a821e682" (Anthropic custom_id)
    files: list[str]     # vault-relative paths
    sha256: str
    status: str
    duplicate_of: str | None
    provider_batch_id: str | None
    retry_count: int
    error: str | None
```

**`make_batch_id(directory)`** — `YYYYMMDD-<dir-slug>` e.g. `20260812-transcripts`.

---

## scripts/batch/scanner.py — File Discovery and Dedup

Entry point: `scan_directory(directory, reingest_changed=False) -> list[ScanResult]`

**Dedup rules (applied against `manifests/sources.yml`):**

| Rule | Condition | Result |
|------|-----------|--------|
| 1 | Same path + same hash | `skipped_duplicate` |
| 2 | Different path + same hash | `skipped_duplicate` (content duplicate) |
| 3 | Same path + different hash | `changed-source` (requires `--reingest-changed`) |

**Key helpers:**
- `sha256_file(path)` → 64-char hex string
- `slugify(text)` → lowercase-hyphen, max 60 chars
- `make_source_key(path, sha256)` → `<slug>-<8-char-hash>` e.g. `meeting-001-a821e682`
- `make_custom_id(source_key)` → `src_<key>` truncated to 64 chars (Anthropic constraint)
- `prepare_transcript(path)` → raw text; injects `L000001` line prefixes for files without timestamps
- `inject_line_numbers(text)` → prefixes each line with `L<6-digit>` (temporary, not written to `raw/`)

**Supported extensions:** `.md`, `.txt`, `.vtt`, `.srt`

---

## scripts/batch/config.py — Configuration Loading

```python
@dataclass
class BatchIngestConfig:
    provider: str                    # "anthropic" or "litellm"
    language: str                    # locale code (e.g. "pt-BR"), or "source"
    models_configured: bool
    models: ModelConfig              # extraction, resolution, curation, curation_new
    model_resolution: ModelResolution
    tokens: TokenConfig
    cache: CacheConfig
    provider_batch: ProviderBatchConfig
    chunking: ChunkingConfig
    resolution: ResolutionConfig
    quality: QualityConfig
    apply: ApplyConfig
```

**Entry point:** `load_config() -> BatchIngestConfig` — reads `manifests/batch-ingest.yml`. `language` is loaded separately via `load_vault_language()`, which reads `.wikiforge.yml` at the vault root (default `pt-BR`) — the single source of truth shared with the interactive skills.

**`resolve_model_names(cfg)`** — when `models_configured` is False and a LiteLLM proxy is in use, queries `/v1/models` and picks models by keyword. Call this before any step that submits to the LLM.

---

## scripts/batch/extractor.py — Build Extraction Requests

**Entry point:** `build_extraction_requests(items, cfg, vault_root) -> list[dict]`

- Reads `.claude/agents/source-reader.md`, strips YAML frontmatter, uses rules as system prompt
- Appends batch-specific extraction instructions (no wiki context, focus on reusable knowledge)
- Calls `prepare_transcript(path)` for each item
- Builds Anthropic batch request with `output_config.format = json_schema` (SourceExtraction schema)
- Applies prompt caching (`cache_control: {type: ephemeral, ttl: 1h}`) on the static system block

---

## scripts/batch/anthropic_batch.py — Anthropic Message Batches API

**Key functions:**
- `submit_extraction_batch(requests, state, cfg)` → submits and stores provider batch IDs in `state`
- `check_batch_status(batch_id)` → returns status dict with `processing_status` and `request_counts`
- `collect_extraction_results(state, vault_root)` → streams results, saves each to `staging/<batch>/extraction/<source_key>.json`, returns `(collected_count, failed_count)`

Provider limits enforced in code: max 5000 requests per provider batch, max 200 MB payload. Large logical batches are automatically split into multiple provider batches.

---

## scripts/batch/litellm_sync.py — LiteLLM Synchronous Fallback

**Entry point:** `run_extraction_sync(items, state, cfg, vault_root) -> (collected, failed)`

Used when `provider: litellm` in config. Runs N sequential calls instead of one async batch. Uses LiteLLM's `completion()` with structured output. Results saved to same `staging/extraction/` location.

---

## scripts/batch/normalizer.py — Normalize and Deduplicate

**Entry point:** `normalize_batch(state, vault_root) -> int` (returns count of normalized items)

For each extracted item:
1. Unicode NFC normalization on all text fields
2. Trim whitespace
3. Entity type validation (drops unknown types against `taxonomy.yml`)
4. Exact dedup of entity/concept mentions within the source
5. Alias lookup against `manifests/aliases.yml` — resolves known aliases to canonical names
6. Writes normalized JSON to `staging/<batch>/normalized/<source_key>.json`
7. Updates item status to `normalized`

---

## scripts/batch/resolver.py — Map Mentions to Wiki Slugs

**Entry point:** `resolve_batch(state, cfg, vault_root) -> (resolved, deferred)`

Builds an in-memory lookup index from:
- `wiki/concepts/*.md` frontmatter (title + aliases)
- `wiki/entities/*.md` frontmatter (title + aliases)
- `manifests/aliases.yml`

**Three resolution classes:**
1. **Exact** — normalized name matches known slug/alias directly → automatic
2. **Fuzzy** — above `fuzzy_auto_threshold` (default 0.85) → automatic
3. **Ambiguous** — multiple candidates → sent to Resolution Batch (Sonnet), one call per ambiguous mention

Resolution results saved to `staging/<batch>/resolution/<source_key>.json` as `dict[mention_key, ResolutionDecision]`.

---

## scripts/batch/grouper.py — Group Evidence by Target Page

**Entry point:** `group_evidence(state, vault_root) -> list[EvidenceGroup]`

Reads all resolution files. For each resolved mention (`action="existing"` or `action="new"`), collects the associated claims from the normalized extraction. Groups by `(page_type, target_slug)`.

Output: list of `EvidenceGroup` objects, each containing:
- `target_slug`, `page_type` (`concept` or `entity`)
- `existing_page_content` (read from `wiki/` if it exists, else `None`)
- `evidence`: list of claims with source attribution

---

## scripts/batch/curator.py — Curation Batch

**Entry point:** `run_curation_batch(groups, state, cfg, vault_root) -> list[PageMutationPlan]`

For each `EvidenceGroup`:
- If page exists: sends `[existing page content] + [evidence bundle] + curator rules` to Sonnet
- If page is new: sends `[evidence bundle] + [page template] + curator rules` to Sonnet
- Uses `curation` model for existing pages; `curation_new` model for new pages
- Structured output: `PageMutationPlan` schema
- Saves each plan to `staging/<batch>/curation/<slug>.json`

One Sonnet call per target page (not per source), which is the key cost/quality optimization.

---

## scripts/batch/planner.py — Build UpdatePlan (Dry Run)

**Entry point:** `build_update_plan(state, vault_root) -> UpdatePlan`

Reads all `PageMutationPlan` JSONs from `staging/curation/` and merges into a single `UpdatePlan`:
- Counts creates/updates/defers per category
- Collects all conflict slugs
- Collects all decision proposals
- Identifies promotion candidates (concept/entity pages with `status: draft` and 2+ sources)
- Computes baseline SHA256 for each target file (for optimistic locking)
- Saves to `staging/<batch>/update-plan.json`

**`print_plan_summary(plan)`** — human-readable dry-run output (no files written).

---

## scripts/batch/qa.py — Pre-Apply Quality Checks

**Entry point:** `run_qa_checks(plan, state, vault_root) -> (ok: bool, report: str)`

Checks enforced before `apply`:
- All extraction JSONs are valid `SourceExtraction`
- No unknown entity types
- Critical claim locator rate ≥ threshold (default 1.0 for `decision`, `requirement`, `constraint`, `risk`)
- Overall claim locator rate ≥ `minimum_claim_locator_rate` (default 0.95)
- No duplicate target slugs in mutation plans
- No unresolved provider errors (unless `allow_unresolved_provider_errors: true`)
- Statistical sampling report (10% sample, min 20, max 100)

---

## scripts/batch/writer.py — Single Writer

**The only module allowed to modify `wiki/` and `manifests/sources.yml`.**

**Entry point:** `apply_update_plan(plan, state, cfg, vault_root)`

Protocol:
1. Optimistic lock check — aborts files modified since `plan` was built
2. For each concept/entity file: `apply_mutation_to_existing_page()` or `create_new_page()`
3. For each source file: `render_source_page()` (deterministic, no LLM)
4. Atomic write: temp file → rename
5. `_update_sources_yml()` — rewrites `manifests/sources.yml` in one transaction
6. `_append_log_entry()` — appends one batch log entry to `wiki/log.md`
7. Calls `rebuild_index.py` subprocess

**Key functions:**
- `apply_mutation_to_existing_page(content, plan, today, language)` — append-only mutations to existing page
- `create_new_page(plan, today, language)` — generate full new page Markdown
- `check_optimistic_locks(plan, vault_root)` — returns paths with hash mismatch

---

## scripts/batch/renderer.py — Source Page Renderer

**Entry point:** `render_source_page(source_key, extraction, resolution_map, all_plans, created_at, language)`

Deterministically generates `wiki/sources/<source_key>.md` from:
- `SourceExtraction` (title, authors, date, claims, entities, concepts, quotes, questions)
- `resolution_map` — mention → `ResolutionDecision` (for wikilinks)
- `all_plans` — which pages were updated/created (for "Pages Updated" section)

No LLM call. All output is derived from structured data.

Supports multilingual labels via `_LABELS` dict (`"en"` / `"pt"` keys), selected by `locale_family(language)` — any `pt-*` locale maps to `"pt"`, everything else falls back to `"en"`. `language` comes from the vault-wide `.wikiforge.yml` config (default `pt-BR`).

---

## Validation Scripts

All scripts are deterministic (no LLM). They read `wiki/` and report without modifying.

| Script | Entry point | Output |
|--------|-------------|--------|
| `scripts/wiki_lint.py` | `main()` | Runs all 3 checks in parallel; prints combined report |
| `scripts/validate_frontmatter.py` | `main()` | Lists pages with missing/invalid frontmatter fields |
| `scripts/validate_links.py` | `main()` | Lists broken `[[wikilinks]]` |
| `scripts/find_orphans.py` | `main()` | Lists pages with no inbound links |
| `scripts/rebuild_index.py` | `main()` | Rewrites `wiki/index.md` from frontmatter scans |
| `scripts/convert_to_md.py` | `main()` | Converts rich documents to Markdown (idempotent) |

---

## Test Fixtures

Located at `scripts/tests/batch/fixtures/`. 10 synthetic transcripts that cover all
key scenarios:

| Fixture | Scenario |
|---------|---------|
| `meeting-01-api-gateway.md` | Timestamped transcript mentioning API Gateway |
| `meeting-02-oauth.md` | OAuth mentions |
| `meeting-03-rag.md` | Uses "RAG" (alias for retrieval-augmented-generation) |
| `meeting-04-oauth-company-x.md` | Company entity + OAuth |
| `meeting-05-api-timeout-conflict.md` | Introduces a conflict (30s vs. 60s timeout) |
| `meeting-06-new-entity.md` | Introduces a brand-new entity |
| `meeting-07-rag-alias.md` | Uses "Retrieval Augmented Generation" (alias test, no timestamps) |
| `meeting-08-api-oauth.md` | Both API Gateway and OAuth |
| `meeting-09-company-x-roadmap.md` | Company X roadmap details |
| `meeting-10-rag-duplicate.md` | Duplicate of meeting-03 (content identical → dedup test) |

Expected golden outcomes from the full fixture set:
- 9 sources ingested, 1 skipped
- 1 RAG page (not 2)
- API Gateway updated once (not 3×)
- `api-gateway` conflict flagged
- New entity created
