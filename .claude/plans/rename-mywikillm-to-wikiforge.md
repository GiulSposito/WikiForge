# Plan: Rename mywikillm → WikiForge

## Scope

All operational references to `mywikillm` / `myWikiLLM` are replaced by `wikiforge` / `WikiForge`.
Archive docs (`docs/archive/`) are left untouched — they are historical records with GitHub
URLs referencing the old repository name and should not be rewritten.

---

## Files to Change

### Group A — Operational Python/Config (4 touches)

| File | Change |
|------|--------|
| `pyproject.toml` | `name = "mywikillm"` → `name = "wikiforge"` + entry point `mywikillm` → `wikiforge` |
| `scripts/batch_ingest.py` | Description string `"myWikiLLM vault"` → `"WikiForge vault"` |
| `scripts/batch/litellm_sync.py` | Pip hint `pip install 'mywikillm[litellm]'` → `pip install 'wikiforge[litellm]'` |
| `.mywikillm.yml` | **Rename** (git mv) to `.wikiforge.yml` — no code reads it yet so no further changes needed |

### Group B — Active Planning Docs (targeted string replacements)

| File | Change |
|------|--------|
| `docs/plan-v0.4-quality-scale.md` | All `mywikillm` CLI references → `wikiforge` |
| `docs/plan-v0.2-trustworthy-core.md` | 1 occurrence: `mywikillm transaction recover` → `wikiforge transaction recover` |
| `docs/plan-v0.3-provenance.md` | 1 occurrence: `mywikillm explain` → `wikiforge explain` |
| `docs/evolution_proposals.md` | All `mywikillm` CLI commands + `myWikiLLM` prose references → `wikiforge` / `WikiForge` |

### Group C — README.md (full overhaul)

Full rewrite with:
- WikiForge name and identity throughout
- Cleaner intro paragraph (one-liner + what problem it solves)
- **Installation section** covering:
  - `git clone` + `pip install -e .` (dev/personal use)
  - `pip install wikiforge` (once published — marked as coming soon)
  - `.env` setup
  - Obsidian vault setup
  - Verify install: `wikiforge --help`
- **`wikiforge` CLI section** (new): full list of subcommands with examples
  - `wikiforge scan / submit / collect / normalize / resolve / curate / classify / plan / apply / resume / run / explain / models`
  - Common shortcuts: `wikiforge run raw/transcripts/`, `wikiforge explain wiki/concepts/oauth.md`
- Keep all existing slash command docs (they are good and accurate)
- Keep validation scripts section
- Keep wikilink conventions and page type tables

### Group D — CLAUDE.md title (1 line)

Change `# CLAUDE.md — LLM Wiki Vault` → `# CLAUDE.md — WikiForge`
(only the H1 title; the rest of CLAUDE.md stays as-is)

---

## What Is NOT Changed

- `docs/archive/` — historical; GitHub URLs reference `GiulSposito/myWikiLLM` (actual repo name)
- `.claude/plans/` — ephemeral session docs
- `<!-- wikiforge:begin ... -->` HTML comments in writer.py — already correct
- Test files that use `WikiForge` already — already correct
- `wiki/` and `raw/` content — not in scope

---

## CLI Command Mapping (for README)

After `pip install -e .` the binary `wikiforge` is available as an alias for
`python3 scripts/batch_ingest.py`. Full subcommand list:

```
wikiforge scan      <directory>             # discover + fingerprint sources
wikiforge submit    <staging/batch>         # send to extraction (Anthropic Batch or LiteLLM)
wikiforge status    <staging/batch>         # check async batch status
wikiforge collect   <staging/batch>         # retrieve async results
wikiforge normalize <staging/batch>         # normalize, dedup, alias lookup
wikiforge resolve   <staging/batch>         # map mentions → canonical slugs
wikiforge curate    <staging/batch>         # produce per-page mutation plans
wikiforge classify  <staging/batch>         # identify decisions + questions (v0.4)
wikiforge plan      <staging/batch>         # dry-run: show update plan
wikiforge apply     <staging/batch> --plan-confirmed
wikiforge resume    <staging/batch>         # auto-detect next step
wikiforge run       <directory>             # end-to-end: scan → plan
wikiforge explain   <wiki/page.md>          # trace provenance of a page
wikiforge models                            # check/verify model configuration
```
