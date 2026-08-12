# Plan v0.4 — Knowledge Quality at Scale

**Objetivo:** medir qualidade semântica além da estrutural, tornar consultas eficientes
em wikis grandes, ativar tipos de página avançados no batch pipeline e introduzir
explicabilidade de compilação.

**Pré-requisito:** versões 0.2 e 0.3 concluídas, com `manifests/provenance/` operacional.

---

## Análise crítica das propostas incluídas

### ✅ Item 1 — Corpus de semantic evals (Proposta 6)

**Justificativa: o QA atual é 100% estrutural. Ele não detecta se a extração traiu a
fonte (faithfulness), se entidades distintas foram fundidas, ou se uma contradição
sinalizada é real.**

**O que NÃO fazer:** perseguir um score único de "qualidade". O objetivo é detectar
regressões quando prompts, modelos ou taxonomia mudam.

**Dois níveis:**
1. **Evals determinísticos** (CI): fixtures com golden outputs esperados. Rodam sempre.
2. **Semantic evals** (opcional): usam um modelo avaliador; registram modelo, prompt e custo.

**O que entra nesta versão:**

```
scripts/tests/evals/
  entity-resolution/
    fixtures/                  ← pares (mention, wiki_state, expected_slug)
    test_entity_resolution.py
  claim-extraction/
    fixtures/                  ← pares (transcript_excerpt, expected_claims)
    test_claim_faithfulness.py ← marcado @pytest.mark.semantic
  contradiction-detection/
    fixtures/                  ← pares de claims, expected: conflict | no_conflict
    test_contradiction.py      ← marcado @pytest.mark.semantic
  idempotency/
    test_recompilation.py      ← determinístico: apply(apply(X)) == apply(X)
```

**Dimensões a cobrir nos fixtures:**

| Dimensão | Pergunta | Tipo |
|----------|---------|------|
| Faithfulness | A claim está sustentada pelo trecho citado? | semantic |
| Entity resolution | Entidades iguais foram unificadas? Distintas separadas? | determinístico + semantic |
| Contradiction precision | Conflitos sinalizados são realmente incompatíveis? | semantic |
| Idempotência | Recompilar sem mudanças produz diff vazio? | determinístico |
| Citation completeness | Todas as afirmações têm `([[source-slug]])`? | determinístico |
| Locator accuracy | O locator aponta para o trecho correto? | determinístico |

**Modelo avaliador recomendado:** o mesmo `claude-4-6-sonnet` já usado na curadoria.
O custo de um eval semantic completo deve ser logado e visível.

### ✅ Item 2 — Query layer com busca lexical (Proposta 7)

**Justificativa: `query-routing.yml` está vazio (`topics: {}`). O skill `/wiki-query`
navega o wiki lendo `index.md` — funciona para wikis pequenas mas degrada em escala.**

**O que NÃO fazer:** introduzir vector database como componente central. Isso mudaria
o projeto de "wiki compilada" para "pipeline RAG", contrariando a tese central.

**O que implementar: SQLite FTS5 + BM25 sobre as páginas compiladas**

```
manifests/
  wiki-index.db              ← SQLite FTS5 (gitignored — gerado; pode ser recriado)
```

**Schema:**
```sql
CREATE VIRTUAL TABLE wiki_pages USING fts5(
    slug,
    title,
    type,
    status,
    confidence,
    abstract,
    tags,          -- space-separated
    aliases,       -- space-separated
    body,          -- full page content
    sources_count, -- número de fontes (para ranking)
    updated,       -- data (para freshness)
    tokenize = 'porter unicode61'
);
```

**Arquivo:** `scripts/build_wiki_index.py` (novo)

```python
def build_fts_index(vault_root: Path) -> Path:
    """Scan all wiki pages and build SQLite FTS5 index."""
    db_path = vault_root / "manifests" / "wiki-index.db"
    # ... rebuild from scratch each time
    return db_path
```

Chamar no final do `apply_update_plan` (após rebuild_index), e adicionar ao `wiki_lint.py`.

**Atualização ao skill `/wiki-query`:**

```
Step 0: Carregar wiki-index.db se existir
Step 1a: BM25 sobre title, abstract, aliases, tags → candidatos ranqueados
Step 1b: Expansão via wikilinks (1 hop) se resultado < 3 páginas
Step 2: Ler candidatos em full — igual ao fluxo atual
Step 3: Resposta citada — igual ao fluxo atual
Step 4: Atualizar query-routing.yml com proposta (não automático)
```

**Ranqueamento sugerido:**

```python
score = bm25_score * (
    1.0 if status == "active" else 0.7
) * (
    1.2 if confidence == "high" else 1.0 if confidence == "medium" else 0.8
) * (
    min(1.0 + 0.1 * sources_count, 1.5)  # mais fontes = mais confiável
)
```

### ✅ Item 3 — Passes de compilação para tipos avançados (Proposta 8, escopo reduzido)

**Justificativa: o batch planner atual só produz concepts e entities. Decisions, patterns,
questions aparecem como "proposals" no `/wiki-ingest` unitário mas não no batch.**

**A proposta original de 4 passes completos requer reescrita significativa. O que entra
nesta versão:**

**Pass adicional no batch: decisões e questões**

Após a etapa de curação atual (que produz concepts e entities), adicionar um passo de
classificação de claims:

```python
# scripts/batch/classifier.py (novo)

class HighValueClaim(BaseModel):
    claim_id: str
    source_key: str
    kind: Literal["decision", "requirement", "risk", "question"]
    text: str
    locator: Locator
    participants: list[str]
    context_date: str | None
    proposed_page_type: Literal["decision", "question"]
    proposed_slug: str
    confidence: Literal["high", "medium", "low"]

class ClassificationResult(BaseModel):
    items: list[HighValueClaim]
```

Este classificador roda em batch (Haiku) sobre as claims de kind `decision`, `requirement`,
`risk`, `uncertainty` já extraídas. O resultado vai para o `update-plan.json` como
`decision_proposals` e `question_proposals` — não cria páginas automaticamente.

**O usuário confirma quais propostas aceitar antes do apply.**

**Regras mínimas para uma decisão ser proposta:**
- kind = `decision` na extração
- Tem locator (timestamp ou linha)
- Tem participante ou owner OU contexto temporal
- NÃO depende de uma contradição ativa

**O que NÃO entra:** passes para patterns, comparisons, synthesis. Esses tipos requerem
análise cross-source que aumenta muito o custo e a complexidade. Podem ser `/concept-synthesis`
manual ou automação futura.

### ✅ Item 4 — Comando `explain` (Proposta 10, pós-ledger)

**Justificativa: depende dos artefatos de proveniência do 0.3. Com extrações e mutation
plans persistidos em `manifests/provenance/`, é possível responder perguntas sobre origem.**

**O que implementar:**

```bash
python3 scripts/batch_ingest.py explain wiki/concepts/oauth.md
python3 scripts/batch_ingest.py explain wiki/concepts/oauth.md --claim "O serviço usará OAuth 2.0"
```

Saída:
```
Page: wiki/concepts/oauth.md
Status: active | Confidence: high | Sources: 3

Claims (from provenance):
  [meeting-001:c0017]  "O serviço utilizará autenticação OAuth 2.0."
    Batch: 20260810-transcripts
    Source: meeting-001-abc12345 (meeting-2026-07-14)
    Locator: lines 218-223
    Extraction model: claude-4-5-haiku

  [meeting-023:c0004]  "OAuth foi definido como padrão para APIs externas."
    Batch: 20260810-transcripts
    Source: meeting-023-def56789
    Locator: 00:12:45 – 00:13:01
    Extraction model: claude-4-5-haiku

Pages that depend on oauth (wikilinks to this page):
  - wiki/decisions/authentication-strategy.md
  - wiki/projects/customer-portal.md
```

**Implementação:** ler `manifests/provenance/extractions/*.json`, filtrar por source_key
que aparece em `wiki/concepts/oauth.md` frontmatter `sources:`, cruzar com mutations que
referenciam o slug. Não requer ledger por claim — os JSONs de extração completos já têm
os dados necessários.

### ✅ Item 5 — Separação engine/vault (Proposta 11)

**Justificativa: o documento acerta que isso só deve acontecer depois do núcleo
transacional e do modelo de proveniência. Esta versão começa a preparação.**

**O que entra nesta versão (preparação, não separação completa):**

1. Pacote Python instalável como CLI: `pip install wikiforge` → `wikiforge <command>`
2. Mover os prompts de skills e agents para dentro do pacote Python (lidos como
   `importlib.resources`, não como `Path(__file__).parent`)
3. Arquivo de configuração do vault: `.wikiforge.yml` na raiz do vault com `vault_root`
   e `engine_version`

A separação física em dois repositórios fica para 0.5.

---

## Escopo exato desta versão

| # | Item | Tipo |
|---|------|------|
| 1 | Corpus de evals determinísticos + semantic (fixtures + marcadores) | Quality |
| 2 | SQLite FTS5 index + `build_wiki_index.py` + ranqueamento | Enhancement |
| 3 | Atualização ao skill `/wiki-query` para usar FTS5 quando disponível | Enhancement |
| 4 | `scripts/batch/classifier.py` + decision/question proposals no batch | Enhancement |
| 5 | `batch_ingest.py explain` (usa provenance do 0.3) | Feature |
| 6 | Pacote Python instalável: `wikiforge` CLI + `pip install` | Infrastructure |

---

## Implementação detalhada

### 1. Corpus de evals

**Estrutura de fixture para entity resolution (determinístico):**
```json
// scripts/tests/evals/entity-resolution/fixtures/case-01.json
{
  "mention": {"name": "CI&T", "entity_type": "company"},
  "aliases_yml": {"ci-and-t": ["CI&T", "CI and T", "CiANDT"]},
  "wiki_entities": ["ci-and-t"],
  "expected_action": "existing",
  "expected_slug": "ci-and-t"
}
```

**Estrutura de fixture para faithfulness (semantic):**
```json
// scripts/tests/evals/claim-extraction/fixtures/case-01.json
{
  "transcript_excerpt": "João: Ficou decidido que migraremos o serviço X para Kubernetes até Q3.",
  "extracted_claim": {
    "text": "O serviço X será migrado para Kubernetes.",
    "kind": "decision",
    "locator": {"speaker": "João"}
  },
  "expected_verdict": "faithful",
  "evaluation_criteria": "The claim accurately represents what was said without adding or removing information"
}
```

**`pytest.ini_options` em `pyproject.toml`:**
```toml
[tool.pytest.ini_options]
markers = [
  "semantic: marks tests that call an LLM evaluator (deselect with '-m not semantic')",
  "integration: marks tests requiring external APIs",
]
```

CI default: `pytest -m "not semantic and not integration"`.
Semantic evals: `pytest -m semantic --semantic-model claude-4-6-sonnet-20251101`.

### 2. SQLite FTS5 index

**Arquivo:** `scripts/build_wiki_index.py` (novo, sem LLM)

```python
import sqlite3
from pathlib import Path
import yaml

def build_fts_index(vault_root: Path) -> Path:
    db_path = vault_root / "manifests" / "wiki-index.db"
    con = sqlite3.connect(db_path)
    con.execute("DROP TABLE IF EXISTS wiki_pages")
    con.execute("""
        CREATE VIRTUAL TABLE wiki_pages USING fts5(
            slug UNINDEXED, type UNINDEXED, status UNINDEXED,
            confidence UNINDEXED, updated UNINDEXED, sources_count UNINDEXED,
            title, abstract, aliases, tags, body,
            tokenize = 'porter unicode61'
        )
    """)
    
    for page in (vault_root / "wiki").rglob("*.md"):
        text = page.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue
        parts = text.split("---", 2)
        try:
            fm = yaml.safe_load(parts[1]) or {}
        except Exception:
            continue
        body = parts[2] if len(parts) > 2 else ""
        slug = page.stem
        con.execute("INSERT INTO wiki_pages VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            slug,
            fm.get("type", ""),
            fm.get("status", ""),
            fm.get("confidence", ""),
            fm.get("updated", ""),
            str(len(fm.get("sources") or [])),
            fm.get("title") or slug,
            fm.get("abstract") or "",
            " ".join(str(a) for a in (fm.get("aliases") or [])),
            " ".join(str(t) for t in (fm.get("tags") or [])),
            body,
        ))
    
    con.commit()
    con.close()
    return db_path
```

Adicionar ao `.gitignore`: `manifests/wiki-index.db` (gerado, não versionado).
Adicionar ao `apply_update_plan` no final da fase 4.

### 3. Classifier de decisões e questões no batch

**Arquivo:** `scripts/batch/classifier.py` (novo)

Interface:
```python
def classify_high_value_claims(
    state: BatchState,
    cfg: BatchIngestConfig,
    vault_root: Path,
) -> list[HighValueClaim]:
    """
    Run batch classification over claims of kind decision/requirement/risk/uncertainty.
    Uses extraction model (Haiku) for cost efficiency.
    Returns classification results — does NOT write anything to wiki.
    """
```

**Integração no batch pipeline:**

Novo subcomando CLI: `classify <batch>` — roda após `curate`, antes de `plan`.

No `update-plan.json`, adicionar:
```json
{
  "decision_proposals": [...],    // ← já existia como lista de strings
  "question_proposals": [...],    // ← novo
  "decision_proposals_detail": [ // ← novo: lista de HighValueClaim
    {
      "claim_id": "meeting-001:c0017",
      "text": "Ficou decidido usar OAuth 2.0 para APIs externas",
      "proposed_slug": "decision-oauth-external-apis",
      "participants": ["João", "Maria"],
      "confidence": "high"
    }
  ]
}
```

O `plan` exibe essas propostas no dry-run. O `apply` NÃO cria as páginas de decisão —
apenas as lista para ação manual ou confirmação explícita do usuário.

### 4. Pacote instalável

**`pyproject.toml`** — adicionar entry point:
```toml
[project.scripts]
wikiforge = "scripts.batch_ingest:main"
```

**`scripts/__init__.py`** — já existe.

**Arquivo de configuração do vault:** `.wikiforge.yml` (raiz do vault):
```yaml
vault_root: .
engine_version: "0.4"
wiki_language: source
```

Quando presente, o CLI lê este arquivo para localizar o vault sem precisar estar
na raiz do repositório:
```bash
cd ~/another-directory
wikiforge --vault ~/my-vault plan staging/<batch>
```

---

## Testes obrigatórios para "done"

| Teste | Arquivo | Tipo |
|-------|---------|------|
| FTS5 index criado e consultável | `test_wiki_index.py` | determinístico |
| Ranqueamento favorece `active` + `high` confidence | `test_wiki_index.py` | determinístico |
| Classifier identifica claims de decisão | `test_classifier.py` | determinístico |
| Classifier respeita regras mínimas (locator obrigatório) | `test_classifier.py` | determinístico |
| Entity resolution fixture cases | `evals/entity-resolution/` | determinístico |
| Idempotência de recompilação | `evals/idempotency/` | determinístico |
| Faithfulness cases | `evals/claim-extraction/` | `@pytest.mark.semantic` |
| `explain` page produz saída com fontes | `test_explain.py` | determinístico (usa fixtures) |
| `wikiforge --help` funciona após `pip install -e .` | CI | determinístico |

---

## Critério de "done" da versão 0.4

- [ ] `wikiforge plan` funciona como alias de `python3 scripts/batch_ingest.py plan`
- [ ] `manifests/wiki-index.db` é gerado após cada apply
- [ ] `/wiki-query` usa FTS5 quando db existe, fallback para `index.md` quando não
- [ ] Batch com 5 fontes que contêm decisões: pelo menos 1 `decision_proposal` no plan
- [ ] `wikiforge explain wiki/concepts/oauth.md` retorna saída com claim IDs e batches
- [ ] Corpus de evals com mínimo 10 fixtures determinísticos passando no CI
- [ ] CI inclui `pytest -m "not semantic and not integration"` e continua verde
- [ ] Semantic evals documentados como opcionais e com custo estimado por run

---

## O que NÃO fazer nesta versão

- Não criar vector database como componente obrigatório — FTS5 é suficiente e consistente com a tese do projeto
- Não criar passes para patterns, comparisons e synthesis no batch — custo/complexidade muito alto; manter como fluxo manual via `/concept-synthesis`
- Não separar fisicamente engine e vault em repositórios distintos — apenas preparar o pacote instalável
- Não implementar synthesis e comparisons automáticas — esses tipos requerem julgamento humano; gates explícitos são a proposta correta
- Não escalar semantic evals no CI — custo e latência tornam isso impraticável; o CI só roda evals determinísticos
- Não implementar "retraction propagation" automática (marcar pages como `needs-review` quando uma claim é retratada) — depende de um ledger por claim que ainda não existe nesta versão

---

## Notas sobre a Proposta 11 (separação engine/vault) — apenas preparação aqui

A separação completa (`wikiforge-engine/` + `customer-vault/`) exige:
1. Que todos os prompts e templates sejam lidos via `importlib.resources` (0.4 começa isso)
2. Que as skills `.claude/` possam ser instaladas no vault em vez de estar no engine (requer protocolo de install)
3. Testes de upgrade de schema (batch manifest v1 → v2, sources.yml v1 → v2)

Esses pontos ficam para 0.5. O risco de fazer antes é: uma grande reorganização de diretórios pode quebrar todos os paths hardcoded no codebase sem ganho funcional imediato.
