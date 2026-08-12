# Plan v0.3 — Provenance and Recompilation

**Objetivo:** saber exatamente de onde veio cada afirmação, o que mudou quando uma
fonte é atualizada, e ampliar os tipos de fonte suportados com rastreabilidade de
locator mantida.

**Pré-requisito:** versão 0.2 concluída e com CI verde.

---

## Análise crítica das propostas incluídas

### ✅ Item 1 — Identidade estável da fonte: `source_id` + `revision_id` (Proposta 3)

**Justificativa: válida e necessária para recompilação.**

O modelo atual usa `source_key = slug + sha256[:8]`. Quando o arquivo muda, surge
um novo `source_key`. Isso quebra a continuidade: você não consegue dizer "esta é a
versão 2 do mesmo documento".

**O que isso permite que hoje não é possível:**
- Detectar claims adicionadas e removidas entre revisões
- Propagar `status: needs-review` para páginas dependentes quando uma fonte muda
- Exibir "este conhecimento vem da revisão sha256:abc da fonte weekly-review"

**Modelo proposto:**
```yaml
# Em manifests/sources.yml
- source_id: weekly-architecture-review        # estável, derivado do path
  revision_id: sha256:abc123...                # hash completo do conteúdo atual
  previous_revision_id: sha256:987def...       # hash da versão anterior (se houver)
  canonical_location: raw/transcripts/architecture-review.md
  observed_at: 2026-08-10
  slug: weekly-architecture-review-abc123      # chave de ingestão (preserva compatibilidade)
  title: Architecture Weekly Review
  type: transcript
  ingested: 2026-08-10
```

**Compatibilidade retroativa:** entradas existentes sem `source_id` continuam válidas.
O scanner usa `source_id` quando disponível; cai de volta ao comportamento atual caso
ausente.

### ✅ Item 2 — Persistir artefatos de extração fora do staging (Proposta 2, simplificada)

**Justificativa: a proposta original de um ledger YAML por claim é prematura; o
insight central — que staging/ é gitignored e portanto os dados de proveniência são
perdidos — é correto.**

O que se perde hoje após um batch:
- Qual claim específico gerou cada afirmação numa wiki page
- Qual `PageMutationPlan` foi aplicado em qual versão
- Histórico de extração para recompilação incremental

**O que implementar agora:** persistir os JSONs de extração e curadoria em
`manifests/provenance/` (versionado no git).

```
manifests/provenance/
  extractions/
    <source_key>.json      ← SourceExtraction completo (cópia do staging/extraction/)
  mutations/
    <batch_id>/
      <slug>.json          ← PageMutationPlan aplicado
  batches/
    <batch_id>.yml         ← resumo: sources, concepts, entities, conflicts, timestamp
```

**Não é o ledger completo com claim_id por linha + verbatim_hash.** Isso fica para 0.4
quando o `explain` command for implementado. O que fazemos aqui é preservar os artefatos
que o compilador já produz — só que fora do staging gitignored.

**Tamanho esperado por batch de 100 fontes:** ~5–20 MB de JSONs. Razoável para git.
Para volumes muito grandes (>1000 fontes), adicionar uma opção `provenance: compact`
que só armazena `batch_id + source_key + sha256` em vez do JSON completo.

### ✅ Item 3 — Interface de source adapters (Proposta 5, escopo reduzido)

**Justificativa: o scanner atual só aceita `.md`, `.txt`, `.vtt`, `.srt`. O repositório
prevê artigos, papers, PDFs, slides. Existe `scripts/convert_to_md.py` mas não está
integrado ao batch pipeline.**

**A proposta de uma interface `SourceAdapter` com `probe/capture/prepare` é
arquiteturalmente correta. O que muda nesta versão:**

1. Formalizar a interface (classe base)
2. Implementar o adapter para arquivos que já têm conversão: PDF + HTML (via `convert_to_md.py`)
3. Integrar ao scanner batch (detecta extensão → chama adapter → produz `.md` temporário)

**O que NÃO entra nesta versão:**
- PPTX, DOCX (formatos que `convert_to_md.py` já trata ficam como bônus se funcionar)
- Áudio, vídeo, imagens, OCR
- Repositórios de código

**Invariante crítico:** nenhum adapter modifica `raw/`. O arquivo temporário produzido
fica em `staging/<batch>/prepared/<source_key>.md`, não em `raw/`.

**Locators devem ser mantidos:** PDF → locator por página. HTML → locator por parágrafo/âncora.
Um adapter que não consegue produzir locators para claims críticas deve marcar
`confidence: low` automaticamente.

### ✅ Item 4 — Políticas de privacidade e egress (Proposta 9)

**Justificativa: o CLAUDE.md já instrui confirmar escopo para fontes confidenciais.
Transformar orientação ao agente em enforcement no código é o passo certo.**

**O que implementar:**

Frontmatter opcional em arquivos `raw/` (ou num arquivo de política separado):
```yaml
# raw/transcripts/.sensitivity.yml  (aplica a todos os arquivos na pasta)
sensitivity: confidential
processing_policy:
  allowed_providers: []        # vazio = nenhum provider externo
  require_confirmation: true
```

Ou por arquivo:
```yaml
# raw/transcripts/partner-meeting.md, frontmatter YAML
sensitivity: internal
processing_policy:
  allowed_providers: [anthropic]
  allowed_regions: [us]
  redact_before_send: false
```

**Comportamento no scanner:**
1. Detectar `sensitivity` do arquivo (ou da pasta via `.sensitivity.yml`)
2. Se `allowed_providers: []` e provider configurado é `anthropic` → bloquear submit + mensagem clara
3. Se `require_confirmation: true` → mostrar lista de dados que sairão do ambiente e pedir confirmação explícita antes de submit
4. Registrar no manifest do batch: `egress_approved: true, egress_approved_at: 2026-08-10T...`

**O que NÃO entra:**
- Redação automática de PII (escopo grande, risco de qualidade)
- `allowed_regions` enforcement (não há API para verificar região no Anthropic SDK)
- Múltiplos providers locais (LLM local) como alternativa — fica para quando houver demanda

---

## Escopo exato desta versão

| # | Item | Tipo |
|---|------|------|
| 1 | `source_id` + `revision_id` em sources.yml e scanner | Enhancement — models + scanner + state |
| 2 | Persistir extrações e mutation plans em `manifests/provenance/` | Enhancement — writer + state |
| 3 | Interface `SourceAdapter` + adapters para PDF e HTML | Enhancement — novo módulo |
| 4 | Scanner detecta e usa adapters antes de submit | Enhancement — scanner + batch_ingest |
| 5 | Políticas de privacidade/egress no scanner e submit | Enhancement — scanner + submit |

---

## Implementação detalhada

### 1. Source identity no scanner e sources.yml

**Arquivo:** `scripts/batch/scanner.py`

```python
def make_source_id(path: Path, vault_root: Path) -> str:
    """Stable identifier for the logical source document.
    Derived from vault-relative path, not content hash.
    """
    rel = path.relative_to(vault_root)
    # raw/transcripts/architecture-review.md → architecture-review
    stem = path.stem
    parent_slug = re.sub(r"[^a-z0-9]+", "-", path.parent.name.lower()).strip("-")
    return f"{parent_slug}-{slugify(stem)}" if parent_slug != "raw" else slugify(stem)

@dataclass
class ScanResult:
    path: Path
    source_key: str       # slug + hash[:8] — dedup key (unchanged)
    source_id: str        # NEW: stable logical identifier
    custom_id: str
    sha256: str
    status: str
    duplicate_of: str | None = None
    previous_revision_sha256: str | None = None  # NEW: sha256 of previous known version
```

**Arquivo:** `scripts/batch/state.py`, `BatchItem`:
```python
@dataclass
class BatchItem:
    ...
    source_id: str = ""                      # NEW
    previous_revision_sha256: str | None = None  # NEW
```

**Arquivo:** `scripts/batch/writer.py`, `_update_sources_yml`:
Adicionar `source_id`, `revision_id` (= sha256 completo), `previous_revision_id` nas
entradas novas do sources.yml. Manter retrocompatibilidade: campos ausentes em entradas
antigas são ignorados.

### 2. Persistência de artefatos de proveniência

**Arquivo:** `scripts/batch/writer.py`, `apply_update_plan`

Após aplicar com sucesso (fase 4 do apply atômico), copiar:
```python
def _persist_provenance(state: BatchState, plan: UpdatePlan, vault_root: Path) -> None:
    prov_root = vault_root / "manifests" / "provenance"
    
    # Copy extraction JSONs
    extr_dir = prov_root / "extractions"
    extr_dir.mkdir(parents=True, exist_ok=True)
    for item in state.items:
        if item.status == "applied":
            src = state.batch_dir / "extraction" / f"{item.source_key}.json"
            if src.exists():
                (extr_dir / f"{item.source_key}.json").write_bytes(src.read_bytes())
    
    # Copy mutation plans
    mutations_dir = prov_root / "mutations" / state.batch_id
    mutations_dir.mkdir(parents=True, exist_ok=True)
    curation_dir = state.batch_dir / "curation"
    if curation_dir.exists():
        for f in curation_dir.glob("*.json"):
            (mutations_dir / f.name).write_bytes(f.read_bytes())
    
    # Write batch summary
    batches_dir = prov_root / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "batch_id": state.batch_id,
        "applied_at": date.today().isoformat(),
        "sources": plan.sources,
        "concepts": plan.concepts,
        "entities": plan.entities,
        "conflicts": plan.conflicts,
        "models": {
            "extraction": state.extraction_model,
            "curation": state.curation_model,
        },
    }
    (batches_dir / f"{state.batch_id}.yml").write_text(
        yaml.dump(summary, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
```

**`.gitignore`**: `staging/` continua gitignored. `manifests/provenance/` é versionado.

**Nota sobre tamanho:** adicionar uma opção ao `batch-ingest.yml`:
```yaml
provenance:
  mode: full       # full | compact | none
```
- `full` (default): salva JSONs completos
- `compact`: só registra `{source_key, sha256, batch_id}` — sem JSON completo
- `none`: desabilita (para quem não quer o overhead no git)

### 3. Interface de source adapters

**Arquivo:** `scripts/batch/adapters.py` (novo)

```python
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from abc import ABC, abstractmethod

@dataclass
class PreparedSource:
    source_key: str
    media_type: str              # "text/markdown", "application/pdf", etc.
    content_path: Path           # path to prepared .md in staging/prepared/
    original_path: Path
    locator_type: str            # "line", "page", "timestamp", "none"
    sensitivity: str = "unknown" # from .sensitivity.yml or frontmatter

class SourceAdapter(ABC):
    @abstractmethod
    def probe(self, path: Path) -> bool:
        """Return True if this adapter can handle the given file."""
        ...
    
    @abstractmethod
    def prepare(self, path: Path, staging_dir: Path) -> PreparedSource:
        """Convert source to a prepared .md file in staging_dir/prepared/.
        MUST NOT modify path (raw/ is immutable).
        """
        ...

class MarkdownAdapter(SourceAdapter):
    """Pass-through for .md, .txt, .vtt, .srt — already supported."""
    EXTENSIONS = {".md", ".txt", ".vtt", ".srt"}
    def probe(self, path: Path) -> bool:
        return path.suffix.lower() in self.EXTENSIONS
    def prepare(self, path: Path, staging_dir: Path) -> PreparedSource:
        return PreparedSource(
            source_key="",  # filled by scanner
            media_type="text/markdown",
            content_path=path,  # no conversion needed
            original_path=path,
            locator_type="line" if path.suffix in (".md", ".txt") else "timestamp",
        )

class RichDocumentAdapter(SourceAdapter):
    """Uses scripts/convert_to_md.py for PDF, HTML, DOCX, etc."""
    EXTENSIONS = {".pdf", ".html", ".htm", ".docx", ".odt", ".rtf", ".epub",
                  ".rst", ".org", ".tex"}
    def probe(self, path: Path) -> bool:
        return path.suffix.lower() in self.EXTENSIONS
    def prepare(self, path: Path, staging_dir: Path) -> PreparedSource:
        prepared_dir = staging_dir / "prepared"
        prepared_dir.mkdir(exist_ok=True)
        # Call convert_to_md.py, output to staging/prepared/ (not raw/)
        out_path = prepared_dir / (path.stem + ".md")
        import subprocess, sys
        subprocess.run(
            [sys.executable, "scripts/convert_to_md.py", str(path),
             "--output", str(out_path), "-v"],
            check=True,
        )
        locator = "page" if path.suffix.lower() == ".pdf" else "paragraph"
        return PreparedSource(
            source_key="",
            media_type=f"application/{path.suffix.lstrip('.')}",
            content_path=out_path,
            original_path=path,
            locator_type=locator,
        )

_ADAPTERS: list[SourceAdapter] = [MarkdownAdapter(), RichDocumentAdapter()]

def find_adapter(path: Path) -> SourceAdapter | None:
    for adapter in _ADAPTERS:
        if adapter.probe(path):
            return adapter
    return None
```

**Arquivo:** `scripts/batch/scanner.py`

```python
from .adapters import find_adapter, TRANSCRIPT_EXTENSIONS

# Replace hardcoded extension check:
SUPPORTED_EXTENSIONS = {".md", ".txt", ".vtt", ".srt",
                         ".pdf", ".html", ".htm", ".docx"}

def scan_directory(directory, reingest_changed=False, batch_dir=None):
    ...
    files = sorted(
        p for p in directory.rglob("*")
        if p.is_file() and find_adapter(p) is not None
    )
    ...
    # When preparing transcript for submission, use adapter:
    # (batch_dir is needed for staging/prepared/ output)
```

**Nota:** a preparação (conversão) acontece no `submit`, não no `scan`. O scan apenas
identifica os arquivos suportados. O extractor chama `adapter.prepare()` quando monta
o request.

### 4. Políticas de privacidade e egress

**Arquivo:** `scripts/batch/sensitivity.py` (novo)

```python
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:
    raise ImportError("pyyaml required")

@dataclass
class ProcessingPolicy:
    sensitivity: str = "unknown"          # unknown | public | internal | confidential | restricted
    allowed_providers: list[str] = field(default_factory=lambda: ["anthropic"])
    require_confirmation: bool = False
    redact_pii: bool = False

def load_policy(path: Path, vault_root: Path) -> ProcessingPolicy:
    """Load policy for a given file. Checks file frontmatter, then .sensitivity.yml in parent dirs."""
    # 1. Check file frontmatter (for .md files)
    if path.suffix == ".md":
        try:
            text = path.read_text(encoding="utf-8")
            if text.startswith("---"):
                parts = text.split("---", 2)
                fm = yaml.safe_load(parts[1]) or {}
                if "sensitivity" in fm or "processing_policy" in fm:
                    pp = fm.get("processing_policy", {})
                    return ProcessingPolicy(
                        sensitivity=fm.get("sensitivity", "unknown"),
                        allowed_providers=pp.get("allowed_providers", ["anthropic"]),
                        require_confirmation=pp.get("require_confirmation", False),
                        redact_pii=pp.get("redact_pii", False),
                    )
        except Exception:
            pass
    
    # 2. Walk up from file's directory looking for .sensitivity.yml
    current = path.parent
    while current != vault_root.parent:
        sens_file = current / ".sensitivity.yml"
        if sens_file.exists():
            try:
                data = yaml.safe_load(sens_file.read_text()) or {}
                pp = data.get("processing_policy", {})
                return ProcessingPolicy(
                    sensitivity=data.get("sensitivity", "unknown"),
                    allowed_providers=pp.get("allowed_providers", ["anthropic"]),
                    require_confirmation=pp.get("require_confirmation", False),
                )
            except Exception:
                pass
        if current == vault_root:
            break
        current = current.parent
    
    return ProcessingPolicy()  # default: unknown sensitivity, anthropic allowed

def check_policy(policy: ProcessingPolicy, provider: str) -> tuple[bool, str]:
    """Return (allowed, reason). If not allowed, reason explains why."""
    if policy.allowed_providers and provider not in policy.allowed_providers:
        return False, (
            f"Sensitivity '{policy.sensitivity}': provider '{provider}' not in "
            f"allowed_providers {policy.allowed_providers}"
        )
    return True, ""
```

**Arquivo:** `scripts/batch_ingest.py`, `cmd_submit`:

Antes de submeter cada item, verificar política:
```python
for item in items_to_submit:
    path = vault_root / item.files[0]
    policy = load_policy(path, vault_root)
    ok, reason = check_policy(policy, cfg.provider)
    if not ok:
        print(f"BLOCKED [{item.source_key}]: {reason}")
        state.update_status(item.source_key, "blocked-by-policy")
        continue
    if policy.require_confirmation:
        # Show what data will leave the environment
        print(f"\nSensitivity: {policy.sensitivity}")
        print(f"File: {path.relative_to(vault_root)}")
        print(f"Provider: {cfg.provider}")
        answer = input("Send this file to the external API? [y/N]: ")
        if answer.lower() != "y":
            state.update_status(item.source_key, "blocked-by-policy")
            continue
```

**Novo ItemStatus:** `blocked-by-policy` — arquivo não será processado externamente.

---

## Testes obrigatórios para "done"

| Teste | Arquivo | Verifica |
|-------|---------|---------|
| source_id é estável entre revisões | `test_scanner.py` | Mesmo path, hash diferente → mesmo source_id |
| revision_id muda com conteúdo | `test_scanner.py` | Hash diferente → revision_id diferente |
| Proveniência persistida após apply | `test_writer.py` | `manifests/provenance/extractions/` contém JSON |
| Adapter PDF detectado | `test_adapters.py` | `find_adapter(Path("x.pdf"))` retorna RichDocumentAdapter |
| Adapter rejeita extensões desconhecidas | `test_adapters.py` | `find_adapter(Path("x.csv"))` retorna None |
| Política bloqueia provider proibido | `test_sensitivity.py` | `check_policy(policy_no_anthropic, "anthropic")` → False |
| Arquivo sem política usa default | `test_sensitivity.py` | Default permite anthropic |
| Fonte bloqueada não é submetida | `test_submit.py` | Status permanece `scanned`, não `submitted` |

---

## Critério de "done" da versão 0.3

- [ ] `sources.yml` gerado com `source_id` e `revision_id` em novos batches
- [ ] `manifests/provenance/` contém artefatos após apply
- [ ] PDF na pasta `raw/` é descoberto pelo scanner e processado
- [ ] Arquivo com `sensitivity: confidential` e `allowed_providers: []` bloqueia submit com mensagem clara
- [ ] Todos os testes da seção acima passam
- [ ] CI continua verde

---

## O que NÃO fazer nesta versão

- Não implementar ledger por claim com `verbatim_hash` e `prompt_hash` — isso é 0.4
- Não implementar `wikiforge explain <page>` — depende do ledger completo
- Não implementar recompilação automática quando fonte muda — detectar a mudança é suficiente; propagar requires o ledger
- Não implementar redação automática de PII — risco alto de degradar qualidade da extração
- Não implementar adapters para áudio, vídeo, imagens ou OCR — não há locators confiáveis ainda
- Não fazer `manifests/provenance/` obrigatório — modo `compact` e `none` devem existir para repositórios grandes
