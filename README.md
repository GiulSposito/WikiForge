# WikiForge

A knowledge operating system built on the [Karpathy LLM Wiki pattern](https://karpathy.bearblog.dev/new-blog-post/). Raw source material — transcripts, papers, articles, slides — is compiled by **Claude Code** into a structured, interlinked, versioned Markdown knowledge base. **Obsidian** is the human reading interface. **Git** is the audit ledger.

Instead of retrieval-at-query-time (RAG), knowledge is compiled once per ingestion into wiki pages that accumulate, refine, and cross-reference over time. The wiki itself is the primary artifact.

---

## Prerequisites

- [Claude Code](https://claude.ai/code) — the knowledge compiler (required)
- [Obsidian](https://obsidian.md) — open the vault directory for navigation and reading (optional but recommended)
- Git — version control and audit trail
- Python 3.11+ — for the batch ingest pipeline and validation scripts
- Anthropic API key — set in `.env` (see `.env.example`)

---

## Installation

```bash
git clone <repo-url> wikiforge
cd wikiforge

# Install the WikiForge CLI and all Python dependencies
pip install -e .

# Optional: add LiteLLM proxy support (alternative to Anthropic direct)
# pip install -e ".[litellm]"

# Configure your Anthropic API key
cp .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=sk-ant-...

# Verify the CLI is available
wikiforge --help
```

After installation, open the vault:

- **Obsidian**: File → Open Vault → select the `wikiforge/` directory
- **Claude Code**: run `claude` from the vault root

---

## The `wikiforge` CLI

The `wikiforge` command drives the batch ingestion pipeline — the automated path for processing large collections of sources (meeting transcripts, paper sets, etc.).

> For single-source ingestion, use the Claude Code slash commands instead (see [Slash Commands](#slash-commands) below).

### Batch pipeline subcommands

```
wikiforge scan      <directory>                    # discover + fingerprint sources
wikiforge submit    <staging/batch>                # extract via Anthropic Batch API or LiteLLM
wikiforge status    <staging/batch>                # check async extraction status
wikiforge collect   <staging/batch>                # retrieve async extraction results
wikiforge normalize <staging/batch>                # normalize, dedup, alias resolution
wikiforge resolve   <staging/batch>                # map mentions → canonical wiki slugs
wikiforge curate    <staging/batch>                # produce per-page mutation plans (Sonnet)
wikiforge classify  <staging/batch>                # identify decisions + questions (v0.4)
wikiforge plan      <staging/batch>                # dry-run: show full update plan
wikiforge apply     <staging/batch> --plan-confirmed   # write to wiki/ (irreversible gate)
wikiforge resume    <staging/batch>                # auto-detect and run the next step
wikiforge run       <directory>                    # end-to-end: scan → plan (no apply)
wikiforge explain   <wiki/page.md> [--claim TEXT]  # trace provenance of a page
wikiforge models                                   # check model configuration
```

### Common workflows

**Ingest a directory of transcripts in one command:**

```bash
wikiforge run raw/transcripts/
# reviews output, then confirm apply:
wikiforge apply staging/<batch-id>/ --plan-confirmed
```

**Step through the pipeline manually:**

```bash
wikiforge scan raw/transcripts/
wikiforge submit staging/<batch-id>/
wikiforge status staging/<batch-id>/        # wait for async extraction
wikiforge collect staging/<batch-id>/
wikiforge normalize staging/<batch-id>/
wikiforge resolve staging/<batch-id>/
wikiforge curate staging/<batch-id>/
wikiforge classify staging/<batch-id>/     # find decisions and open questions
wikiforge plan staging/<batch-id>/         # review the plan
wikiforge apply staging/<batch-id>/ --plan-confirmed
```

**Trace where a wiki page's content came from:**

```bash
wikiforge explain wiki/concepts/oauth.md
wikiforge explain wiki/concepts/oauth.md --claim "OAuth 2.0"
```

**Check model configuration (LiteLLM proxy environments):**

```bash
wikiforge models
```

**Resume an interrupted batch:**

```bash
wikiforge resume staging/<batch-id>/
```

---

## Slash Commands

All primary single-source operations are invoked as slash commands inside Claude Code.

### `/wiki-ingest <path-or-url>`

Ingests a single source document into the wiki.

**What it does:**

1. Checks `manifests/sources.yml` — stops if already ingested (unless re-ingest is confirmed)
2. Reads the source via the `source-reader` subagent — extracts metadata, claims, entities, concepts, quotes, contradictions
3. Creates `wiki/sources/<slug>.md` with all sections populated
4. Creates or updates `wiki/entities/<slug>.md` for each named entity found
5. Creates or updates `wiki/concepts/<slug>.md` for each concept found — merges into existing page if a duplicate is detected
6. Creates `wiki/projects/`, `wiki/patterns/`, or `wiki/decisions/` pages when the source describes them
7. Runs the `contradiction-reviewer` subagent — flags conflicts without resolving them
8. Adds `[[wikilinks]]` throughout all touched pages
9. Updates `wiki/index.md` with all new and updated pages
10. Appends a dated entry to `wiki/log.md`
11. Registers the source in `manifests/sources.yml`

**Examples:**

```bash
/wiki-ingest raw/papers/my-paper.pdf
/wiki-ingest raw/transcripts/meeting-notes.md
/wiki-ingest https://example.com/article
```

**After ingesting (git versioning — optional):**

```bash
git diff --stat
git add wiki/ manifests/
git commit -m "Ingest: <source title>"
```

> Validation (frontmatter, links, orphans) runs automatically as the final step of `/wiki-ingest`.
> For a full semantic health check run `/wiki-lint`.

---

### `/wiki-ingest-batch <directory>`

Ingests an entire directory of source documents. Delegates to `wikiforge run` via Claude Code.

**What it does:**

The pipeline runs in sequential steps — only the final `apply` step writes to `wiki/`:

| Step | What happens |
|------|-------------|
| **Scan** | Discovers files, deduplicates against `manifests/sources.yml` |
| **Submit** | Runs LLM extraction on all sources (Anthropic Batch API or LiteLLM) |
| **Collect** | Retrieves async extraction results |
| **Normalize** | Unicode normalization, deduplication, alias lookup |
| **Resolve** | Maps entity/concept mentions to canonical wiki page slugs |
| **Curate** | Groups evidence by target page; one Sonnet call per page |
| **Classify** | Identifies decisions and open questions in extraction output |
| **Plan** | Dry-run: shows what will be created, updated, or flagged |
| **Apply** | Writes source, concept, and entity pages; updates `manifests/`, `wiki/log.md`, `wiki/index.md` |

The user must review the plan and confirm before `apply` runs. No wiki files are written before that gate.

**Configuration** (`manifests/batch-ingest.yml`):

- `provider: anthropic` (default) — Anthropic Message Batches API (50% cost reduction)
- `provider: litellm` — synchronous LiteLLM calls; supports any compatible provider

**Example:**

```bash
/wiki-ingest-batch raw/transcripts/
```

---

### `/wiki-query <question>`

Answers a natural language question from the compiled wiki.

**What it does:**

1. Checks `manifests/query-routing.yml` for cached topic routing
2. If available, uses the SQLite FTS5 index (`manifests/wiki-index.db`) for fast candidate retrieval
3. Falls back to reading `wiki/index.md` if neither is available
4. Reads the most relevant pages in full; follows wikilinks up to two hops
5. Composes a cited answer — every claim attributed to a specific wiki page
6. Rates answer confidence: `high` / `medium` / `low`
7. Flags what the wiki does NOT cover and suggests which raw sources to ingest

**Example:**

```bash
/wiki-query "What is the end-to-end authorization flow?"
/wiki-query "What are the open questions about the audit copilot?"
```

---

### `/wiki-lint`

Runs a full structural health check on the wiki.

**Checks performed:**

| Check | What it flags |
|-------|--------------|
| Dead links | `[[wikilinks]]` pointing to non-existent pages |
| Orphan pages | Pages with zero inbound links |
| Duplicate aliases | Same alias appearing in two different pages |
| Missing frontmatter | Any required field absent |
| Unsourced pages | Concept or entity pages with `sources: []` |
| Unresolved conflicts | Pages with `status: conflict` older than 14 days |
| Index gaps | Pages in `wiki/` not listed in `wiki/index.md` |

**Output:** saves a full report to `outputs/reports/wiki-lint-YYYY-MM-DD.md`.

```bash
/wiki-lint
```

---

### `/concept-synthesis <slug>`

Synthesis pass on a fragmented concept page that has accumulated many sources.

**What it does:**

1. Reads the target concept page and all its source pages
2. Reads all pages that link to it (backlinks)
3. Rewrites the concept page with improved structure — consensus definition, competing views, trade-offs, contradictions
4. Sets `status: active` after synthesis
5. Preserves all source citations

**Example:**

```bash
/concept-synthesis retrieval-augmented-generation
```

---

### `/wiki-review <path-or-topic>`

Supervised ingestion for strategic, sensitive, or high-stakes documents. Every destructive step requires explicit user approval before proceeding.

**Two mandatory gates:**
1. Presents extraction output to the user before writing anything
2. Presents the complete file diff and asks for confirmation before applying

**Example:**

```bash
/wiki-review raw/transcripts/partner-meeting.md
/wiki-review raw/papers/confidential-rfp.pdf
```

---

### `/wiki-map <topic>`

Generates a visual map of a domain or concept cluster. Saves to `maps/` and links from the relevant wiki page.

**Output formats:**

| Format | When chosen |
|--------|------------|
| **Canvas** (`.canvas`) | Knowledge navigation, organic clusters, Obsidian browsing |
| **Mermaid** (`.md`) | Architecture, dependencies, formal flow |
| **Excalidraw** (`.excalidraw.md`) | Visual communication, external audiences |

**Example:**

```bash
/wiki-map authorization-flow
/wiki-map openai-ecosystem
```

---

### `/wiki-reset`

Wipes all ingested content and resets the vault to a blank starting state. **Confirmation required** — shows an exact inventory of files that will be deleted before doing anything.

**What it preserves:** `raw/`, `wiki/overview.md`, `wiki/dashboard.md`, `manifests/taxonomy.yml`, `manifests/batch-ingest.yml`.

```bash
/wiki-reset
```

---

## Typical Workflow

### Ingesting a single source

```bash
# 1. Drop source into raw/
cp paper.pdf raw/papers/

# 2. Open Claude Code from the vault root
claude

# 3. Ingest
/wiki-ingest raw/papers/paper.pdf

# 4. Commit (optional — only if tracking the wiki with git)
git diff --stat
git add wiki/ manifests/
git commit -m "Ingest: Paper Title"
```

### Ingesting a directory in bulk

```bash
# 1. Drop files into raw/
cp meeting-*.md raw/transcripts/

# 2. Option A — via Claude Code
claude
/wiki-ingest-batch raw/transcripts/

# 2. Option B — via CLI directly
wikiforge run raw/transcripts/
# review the plan output, then:
wikiforge apply staging/<batch-id>/ --plan-confirmed

# 3. Health check
# Option A (Claude Code): /wiki-lint runs automatically at the end of /wiki-ingest-batch
# Option B (CLI only — after wikiforge apply):
python scripts/wiki_lint.py

# 4. Commit (optional — only if tracking the wiki with git)
git add wiki/ manifests/
git commit -m "Batch ingest: weekly meetings"
```

### Querying the wiki

```bash
claude
/wiki-query "How does the automation engine decide what to auto-approve?"
```

### Periodic health check

```bash
claude
/wiki-lint

# Review the report
cat outputs/reports/wiki-lint-$(date +%Y-%m-%d).md
```

---

## Directory Structure

```
wikiforge/
  CLAUDE.md                         ← operational constitution — read before every session
  README.md                         ← this file
  .env.example                      ← environment variable template (copy to .env)
  pyproject.toml                    ← Python package (wikiforge CLI entry point)
  .wikiforge.yml                    ← vault configuration (vault_root, engine_version)

  raw/                              ← SOURCE MATERIAL — IMMUTABLE
    articles/                       ← web articles, blog posts
    papers/                         ← academic papers, PDFs
    slides/                         ← presentation decks
    transcripts/                    ← meeting and audio transcripts
    repos/                          ← repository snapshots, data catalogs
    images/                         ← visual source material
    web-clippings/                  ← saved web pages

  wiki/                             ← COMPILED KNOWLEDGE — LLM-maintained
    index.md                        ← navigable index of all pages by type
    log.md                          ← append-only ingestion changelog
    overview.md                     ← vault conventions and domain overview
    dashboard.md                    ← Dataview queries (needs-review, conflicts, recent)
    sources/                        ← one page per ingested source document
    entities/                       ← companies, people, products, tools
    concepts/                       ← definitions, mechanisms, frameworks
    projects/                       ← ongoing or historical projects
    patterns/                       ← recurring solutions to recurring problems
    decisions/                      ← ADRs and recorded design decisions
    synthesis/                      ← interpretive arguments across multiple sources
    comparisons/                    ← structured comparisons between two or more things
    questions/                      ← open questions, unknowns, hypotheses

  maps/                             ← VISUAL REPRESENTATIONS
    canvas/                         ← Obsidian Canvas (.canvas JSON)
    excalidraw/                     ← Excalidraw diagrams
    mermaid/                        ← Mermaid source files

  outputs/                          ← DERIVED ARTIFACTS
    reports/                        ← lint reports, health checks
    briefings/                      ← written briefings for human consumption
    presentations/                  ← slide decks or structured exports

  staging/                          ← BATCH INGEST ARTIFACTS (gitignored)
    <batch-id>/                     ← one subdirectory per batch run
      manifest.yml                  ← BatchState — tracks all items and their status
      extraction/                   ← raw LLM extraction results (SourceExtraction JSON)
      normalized/                   ← normalized extraction results
      resolution/                   ← ResolutionDecision JSON per source
      grouped/                      ← evidence groups per target page
      curation/                     ← PageMutationPlan JSON per page
      classify/                     ← HighValueClaim results (decisions + questions)
      update-plan.json              ← merged UpdatePlan — dry-run output

  scripts/                          ← DETERMINISTIC SCRIPTS (Python, no LLM)
    batch_ingest.py                 ← CLI entry point (also installed as `wikiforge`)
    build_wiki_index.py             ← builds SQLite FTS5 search index
    wiki_lint.py                    ← runs all checks in parallel
    validate_frontmatter.py         ← checks required frontmatter fields
    validate_links.py               ← checks [[wikilinks]] resolve
    find_orphans.py                 ← pages with no inbound links
    rebuild_index.py                ← regenerates wiki/index.md
    convert_to_md.py                ← convert PDF/DOCX to Markdown before ingest
    batch/                          ← pipeline modules
      scanner.py                    ← file discovery, SHA256, dedup
      extractor.py                  ← build extraction requests
      anthropic_batch.py            ← Anthropic Message Batches API
      litellm_sync.py               ← synchronous LiteLLM adapter
      normalizer.py                 ← normalization and alias resolution
      resolver.py                   ← mention → slug resolution
      grouper.py                    ← group evidence by target page
      curator.py                    ← curation batch (Sonnet)
      classifier.py                 ← high-value claim classification (v0.4)
      planner.py                    ← merge mutation plans into UpdatePlan
      writer.py                     ← ONLY module that writes to wiki/
      qa.py                         ← pre-apply QA checks

  manifests/                        ← TAXONOMY AND REGISTRIES
    taxonomy.yml                    ← allowed types, statuses, domains, tag prefixes
    aliases.yml                     ← global aliases for entities and concepts
    sources.yml                     ← registry of all ingested sources (dedup guard)
    batch-ingest.yml                ← batch pipeline config (provider, models, quality)
    query-routing.yml               ← topic-to-page routing for fast queries
    wiki-index.db                   ← SQLite FTS5 search index (gitignored, auto-generated)
    provenance/
      extractions/                  ← extraction JSON per source (kept for explain)
      mutations/                    ← mutation plans per batch (kept for audit)
      batches/                      ← batch summary YAML per apply run

  .claude/
    skills/                         ← slash commands
      wiki-ingest/
      wiki-ingest-batch/
      wiki-query/
      wiki-lint/
      wiki-reset/
      wiki-ref/
      concept-synthesis/
    agents/                         ← specialized subagents
      source-reader.md
      concept-curator.md
      entity-curator.md
      contradiction-reviewer.md
      wiki-linter.md
```

---

## Page Types and Frontmatter

Every page in `wiki/` begins with a YAML frontmatter block. All fields are required.

```yaml
---
type: concept          # see type taxonomy below
status: draft          # draft | active | needs-review | deprecated | conflict
confidence: medium     # low | medium | high
created: 2026-01-15
updated: 2026-07-13
aliases: []            # alternative names — checked before creating new pages
sources: []            # slugs of source pages that support this page
tags: []               # domain and topic tags (see taxonomy.yml)
---
```

### Type Taxonomy

| Type | Directory | Purpose |
|------|-----------|---------|
| `source` | `wiki/sources/` | Bibliographic record of one ingested document |
| `entity` | `wiki/entities/` | A named thing: company, person, product, tool |
| `concept` | `wiki/concepts/` | A definition, mechanism, or framework |
| `project` | `wiki/projects/` | An ongoing or historical project |
| `pattern` | `wiki/patterns/` | A recurring solution to a recurring problem |
| `decision` | `wiki/decisions/` | A recorded design or architectural decision (ADR) |
| `synthesis` | `wiki/synthesis/` | An interpretive argument across multiple sources |
| `comparison` | `wiki/comparisons/` | Structured comparison between two or more things |
| `question` | `wiki/questions/` | An open question, unknown, or hypothesis |

### Status Workflow

| Status | Meaning |
|--------|---------|
| `draft` | Freshly created, not yet reviewed |
| `active` | Reviewed and current (requires 2+ sources) |
| `needs-review` | Outdated or flagged for update |
| `deprecated` | No longer relevant — kept for history |
| `conflict` | Contains an unresolved contradiction |

### Confidence Levels

| Confidence | Meaning |
|-----------|---------|
| `low` | Single source, weak evidence, or high uncertainty |
| `medium` | Multiple sources or moderate evidence |
| `high` | Well-corroborated across independent sources |

---

## Wikilink Conventions

All internal references use Obsidian wikilink syntax:

```markdown
[[slug]]                     # basic link — slug = filename without .md
[[slug|Display Text]]        # link with custom display text
```

Slugs are lowercase, hyphen-separated (kebab-case), no special characters:

```
"Retrieval-Augmented Generation"  →  retrieval-augmented-generation
"OAuth 2.0"                       →  oauth-2-0
```

Never use bare URLs inside wiki pages — always create a `wiki/sources/<slug>.md` and link to it.

---

## Validation Scripts

> Inside Claude Code, use `/wiki-lint` — it runs all scripts below plus semantic checks and saves a full report to `outputs/reports/`. The scripts below are for direct CLI use or CI pipelines.

Run after every ingest and before committing:

```bash
# Run all checks in parallel — recommended
python scripts/wiki_lint.py

# Individual checks:
python scripts/validate_frontmatter.py    # required fields, valid taxonomy values
python scripts/validate_links.py          # [[wikilinks]] resolve to existing pages
python scripts/find_orphans.py            # pages with no inbound links
python scripts/rebuild_index.py           # regenerate wiki/index.md

# Rebuild FTS5 search index manually (also runs automatically after apply):
python scripts/build_wiki_index.py
```

---

## Core Quality Rules

**Never resolve contradictions silently.** When a new source conflicts with existing wiki knowledge, both positions are documented explicitly, the affected page is set to `status: conflict`, and a `wiki/questions/` page is created to track the tension.

**Never create duplicate concept pages.** Before creating a new concept, `manifests/aliases.yml` and existing pages are checked for semantic equivalence. New names become aliases on the existing page.

**Never modify `raw/`.** The `raw/` directory is the immutable audit layer. Files there are never renamed, edited, or deleted by the compiler.

**Every claim must cite its source.** Every factual statement in a concept, entity, or synthesis page includes a `([[source-slug]])` reference. Unsourced claims are a lint error.

**Layer separation is enforced.** Source pages contain faithful extraction only. Concept pages contain definitions and mechanisms. Synthesis pages contain cross-source interpretive arguments.
