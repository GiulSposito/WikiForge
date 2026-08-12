# Plan v0.2 — Trustworthy Compiler Core

**Objetivo:** garantir que compilar e aplicar um batch seja seguro, reproduzível e
idempotente. Corrige três bugs confirmados por inspeção do código e adiciona dois
reforços arquiteturais de baixo risco.

**Pré-requisito para qualquer funcionalidade nova:** as versões 0.3 e 0.4 não devem
ser iniciadas enquanto este pacote não estiver completo e com testes passando.

---

## Análise crítica das propostas incluídas

### ✅ Item 1 — Bug de atribuição de planos às fontes (Proposta 1.1)

**Severidade: alta. Bug de proveniência real.**

**Onde está o bug:**

`scripts/batch/writer.py` linhas 364–425:
```python
all_plans = [mp for plans in source_to_plans.values() for mp in plans]
# ...
applied_plans = all_plans  # ← todas as fontes recebem todos os planos
source_page = render_source_page(source_key, extraction, resolution_map, applied_plans, ...)
```

`scripts/batch/renderer.py` linhas 77–86:
```python
pages_updated = sorted({
    plan.slug for plan in applied_plans   # ← lista todas as páginas de todos os planos
    if plan.action in ("create", "update")
})
```

Em um batch com fonte A (atualiza concept X) e fonte B (atualiza entity Y), a source
page de A declara ter atualizado Y — o que é factualmente falso.

**Correção:** cada `PageMutationPlan` precisa saber quais source_keys contribuíram
para ele. O writer filtra `applied_plans` por source_key antes de renderizar.

### ✅ Item 2 — Apply reconstrói o plano em vez de carregar o salvo (Proposta 1.2)

**Severidade: média. Viola o invariante "o que foi revisado é o que é aplicado".**

**Onde está o bug:**

`scripts/batch_ingest.py` linha 360:
```python
plan = build_update_plan(state, _VAULT_ROOT)  # ← rebuild! ignora update-plan.json
```

O `cmd_plan` gera e salva `update-plan.json`. O `cmd_apply` chama `build_update_plan()`
novamente sem usar o arquivo salvo. Se um arquivo de curadoria mudar entre `plan` e
`apply`, o usuário revisa um plano mas aplica outro.

**Correção proposta (mais simples que a do documento):** salvar um SHA256 do
`update-plan.json` ao final do `plan`. O `apply` carrega o JSON salvo e verifica seu
hash antes de usar. Não recria. Se o arquivo mudou, aborta e pede que `plan` seja
reexecutado.

Não é necessário criar o "operation bundle" completo com `staging/operations/<op-id>/`.
A estrutura atual `staging/<batch>/update-plan.json` + `update-plan.sha256` é suficiente.

### ✅ Item 3 — Writer não é idempotente (Proposta 4, simplificada)

**Severidade: alta. Apply duas vezes cria seções duplicadas.**

**Onde está o bug:**

`scripts/batch/writer.py` linhas 124–128:
```python
if plan.claims_to_add:
    claims_block = f"\n\n## {L['key_claims']}\n\n"
    # ...
    new_content += claims_block  # ← sempre anexa nova seção
```

Rodar `apply` duas vezes sobre a mesma página existente cria dois blocos
`## Key Claims`, dois blocos `## Contradictions`, etc.

**Correção: regiões gerenciadas**

Adicionar marcadores ao redor das seções geradas pelo compilador:
```markdown
<!-- wikiforge:begin claims -->
- Claim A ([[source-1]])
<!-- wikiforge:end claims -->
```

O writer detecta a região e substitui seu conteúdo em vez de anexar. Conteúdo
fora das regiões (editado pelo humano) é preservado intacto.

**Invariante verificável:** aplicar o mesmo plano duas vezes → diff vazio.

### ✅ Item 4 — Apply atômico no nível do batch (Proposta 1.3, escopo reduzido)

**Severidade: média. Falha no meio do apply deixa wiki em estado inconsistente.**

A proposta original sugere vault lock + journal + rollback + comandos de recovery
(`transaction inspect`, `transaction recover`, `transaction rollback`). Esse escopo
é muito amplo para esta versão.

**O que implementar agora (valor imediato, baixo risco):**

Fase 1 — Render e validar tudo antes de escrever qualquer coisa:
1. Renderizar todos os arquivos para `.md.tmp`
2. Validar frontmatter em todos os temporários
3. Só então fazer `tmp.replace(target)` para cada arquivo
4. Se qualquer validação falhar → limpar todos os `.md.tmp` e abortar
5. `sources.yml`, `log.md` e `rebuild_index` só são chamados após todos os renames

Rollback: Git permanece o mecanismo. O `apply` não faz commit — o usuário sempre
pode rodar `git checkout wiki/` se necessário.

O "vault lock" e o "journal de transações" ficam para 0.3 (proveniência), onde fazem
mais sentido junto ao ledger de claims.

### ✅ Item 5 — CI básico + licença (Proposta 12, parcial)

**Sem bloquear 0.3, mas deve ser feito nesta versão.**

Prioridade nesta versão:
- Arquivo `LICENSE` (MIT recomendado — mantém compatibilidade com o projeto de referência)
- `.github/workflows/ci.yml` com `pytest` no Ubuntu + macOS
- `mypy` ou `pyright` sobre `scripts/batch/` (strict sobre os módulos críticos)

Deixar para depois (não block 0.3):
- Windows smoke test
- CONTRIBUTING.md
- SECURITY.md
- Release workflow

---

## Escopo exato desta versão

### Dentro do escopo

| # | Item | Tipo |
|---|------|------|
| 1 | Filtrar `applied_plans` por source_key no writer | Bug fix |
| 2 | Adicionar `source_keys` a `PageMutationPlan` | Bug fix — model + curate + writer |
| 3 | Apply carrega `update-plan.json` salvo, verifica SHA256 | Bug fix |
| 4 | Writer com regiões gerenciadas (idempotência) | Bug fix |
| 5 | Apply atômico: render-all → validate-all → rename-all | Enhancement |
| 6 | LICENSE + CI (pytest Ubuntu + macOS) + mypy parcial | Infrastructure |

### Fora do escopo desta versão

- Vault lock e journal transacional (→ 0.3)
- Source adapters (PDF, HTML) (→ 0.3)
- Claim ledger (→ 0.3)
- Semantic evals (→ 0.4)
- Engine/vault separation (→ 0.4)

---

## Implementação detalhada

### 1. Adicionar `source_keys` ao `PageMutationPlan`

**Arquivo:** `scripts/batch/models.py`

```python
class PageMutationPlan(BaseModel):
    ...
    source_keys: list[str] = Field(default_factory=list)
    # source_keys: quais sources (source_key) contribuíram claims para este plano
```

**Arquivo:** `scripts/batch/curator.py`

Quando o curador monta o prompt e gera o plano, ele conhece o `EvidenceGroup` que
contém os source_keys que contribuíram claims. Após receber o `PageMutationPlan` do
modelo, setar:
```python
plan.source_keys = list({claim.source_slug for claim in evidence_group.evidence})
```

**Arquivo:** `scripts/batch/writer.py`

Substituir:
```python
applied_plans = all_plans
```
por:
```python
applied_plans = [
    mp for mp in all_plans
    if source_key in (mp.source_keys or []) or any(
        ca.source_slug == source_key for ca in mp.claims_to_add
    )
]
```

**Teste:** `scripts/tests/batch/test_writer.py`
- Batch com fonte A → concept X e fonte B → entity Y
- Source page de A: `pages_updated` contém X, não Y
- Source page de B: `pages_updated` contém Y, não X

---

### 2. Apply carrega plano salvo + verifica SHA256

**Arquivo:** `scripts/batch/planner.py`

Ao final de `build_update_plan`, calcular e salvar o hash:
```python
plan_bytes = plan_path.read_bytes()
sha256 = hashlib.sha256(plan_bytes).hexdigest()
sha256_path = state.batch_dir / "update-plan.sha256"
sha256_path.write_text(sha256, encoding="utf-8")
return plan, sha256
```

Adicionar função:
```python
def load_saved_plan(batch_dir: Path) -> tuple[UpdatePlan, str]:
    """Load update-plan.json and return (plan, sha256)."""
    plan_path = batch_dir / "update-plan.json"
    sha256_path = batch_dir / "update-plan.sha256"
    if not plan_path.exists():
        raise FileNotFoundError("No update-plan.json found. Run 'plan' first.")
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    plan = UpdatePlan(**data)
    saved_sha = sha256_path.read_text().strip() if sha256_path.exists() else ""
    current_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    return plan, saved_sha, current_sha
```

**Arquivo:** `scripts/batch_ingest.py`, `cmd_apply`:

Substituir:
```python
plan = build_update_plan(state, _VAULT_ROOT)
```
por:
```python
plan, saved_sha, current_sha = load_saved_plan(batch_dir)
if saved_sha and saved_sha != current_sha:
    print("Error: update-plan.json changed since 'plan' was run. Re-run 'plan' first.",
          file=sys.stderr)
    return 1
print(f"Loaded plan: {plan.batch_id} (sha256: {current_sha[:12]}...)")
```

**Novo flag para `apply`:** `--plan-sha256 <sha256>` (opcional). Se fornecido, verifica
que o plan carregado tem exatamente esse hash. Permite ao usuário fixar o hash
visualmente após revisar.

**Teste:** `scripts/tests/batch/test_planner.py`
- `plan` salva hash corretamente
- `apply` com plano inalterado: OK
- `apply` com plano modificado: aborta com mensagem clara

---

### 3. Writer com regiões gerenciadas

**Arquivo:** `scripts/batch/writer.py`

Constantes de marcadores:
```python
_REGION_BEGIN = "<!-- wikiforge:begin {region} -->"
_REGION_END   = "<!-- wikiforge:end {region} -->"

_MANAGED_REGIONS = ["claims", "conflicts", "open-questions"]
```

Funções de manipulação:
```python
def _replace_region(content: str, region: str, new_body: str) -> str:
    """Replace managed region content, or append new region if absent."""
    begin = f"<!-- wikiforge:begin {region} -->"
    end = f"<!-- wikiforge:end {region} -->"
    if begin in content and end in content:
        before = content[:content.index(begin)]
        after = content[content.index(end) + len(end):]
        if new_body.strip():
            return before + begin + "\n" + new_body + end + after
        else:
            return before.rstrip() + after  # remove empty region
    elif new_body.strip():
        return content.rstrip() + f"\n\n{begin}\n{new_body}{end}\n"
    return content

def _build_claims_body(plan: PageMutationPlan, L: dict) -> str:
    if not plan.claims_to_add:
        return ""
    lines = []
    for ca in plan.claims_to_add:
        lines.append(f"- {ca.text} ([[{ca.source_slug}]], claim `{ca.source_claim_id}`)")
    return "\n".join(lines) + "\n"
```

Substituir as seções de append em `apply_mutation_to_existing_page` por chamadas a
`_replace_region`.

**Invariante testável:**
```python
content1 = apply_mutation_to_existing_page(existing, plan, today)
content2 = apply_mutation_to_existing_page(content1, plan, today)
assert content1 == content2
```

**Compatibilidade retroativa:** páginas existentes sem marcadores continuam funcionando.
A função detecta se o marcador existe; se não existe, comporta-se como antes mas
adiciona os marcadores ao escrever. Assim, após o primeiro apply, a página fica gerenciada.

---

### 4. Apply atômico

**Arquivo:** `scripts/batch/writer.py`, função `apply_update_plan`

Fase de renderização e validação antes de qualquer rename:

```python
def apply_update_plan(plan, state, cfg, vault_root):
    today = date.today().isoformat()
    temps: list[tuple[Path, Path]] = []  # (tmp_path, target_path)
    errors: list[str] = []

    # --- PHASE 1: Render all to temp files ---
    for fe in plan.files:
        if fe.get("_status") == "needs-replan":
            continue
        content = _render_file(fe, state, cfg, vault_root, today)
        if content is None:
            continue
        target = vault_root / fe["path"]
        tmp = target.with_suffix(".md.tmp")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(content, encoding="utf-8")
        temps.append((tmp, target))

    # --- PHASE 2: Validate all temps ---
    for tmp, target in temps:
        err = _validate_temp(tmp)
        if err:
            errors.append(f"{target}: {err}")

    if errors:
        _cleanup_temps(temps)
        raise ValueError(f"Apply aborted — {len(errors)} validation error(s):\n" + "\n".join(errors))

    # --- PHASE 3: Atomic renames ---
    for tmp, target in temps:
        tmp.replace(target)

    # --- PHASE 4: Manifests, log, index (only after all wiki files are written) ---
    _update_sources_yml(...)
    _append_log_entry(...)
    subprocess.run([sys.executable, str(rebuild_script)], ...)
```

Função de validação mínima:
```python
def _validate_temp(path: Path) -> str | None:
    """Returns error string if invalid, None if ok."""
    content = path.read_text(encoding="utf-8")
    if not content.startswith("---"):
        return "missing frontmatter"
    try:
        parts = content.split("---", 2)
        yaml.safe_load(parts[1])
    except Exception as e:
        return f"invalid frontmatter YAML: {e}"
    return None
```

**Teste:** `scripts/tests/batch/test_writer.py`
- Injetar falha de validação em um arquivo do meio
- Verificar que nenhum arquivo wiki foi modificado
- Verificar que todos os `.md.tmp` foram removidos

---

### 5. CI + Licença

**Arquivo:** `LICENSE` (root)
MIT License, autor: Giuliano Sposito, 2026.

**Arquivo:** `.github/workflows/ci.yml`
```yaml
name: CI
on: [push, pull_request]
jobs:
  test:
    strategy:
      matrix:
        os: [ubuntu-latest, macos-latest]
        python-version: ["3.11", "3.12"]
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}
      - run: pip install -e ".[dev]"
      - run: pytest scripts/tests/ -v
      - run: mypy scripts/batch/ --ignore-missing-imports --no-strict-optional
```

Não adicionar `.env` ao CI — testes existentes usam arquivos locais (fixtures).
Testes que precisam da Anthropic API devem ser marcados `@pytest.mark.integration`
e pulados por default no CI (`-m "not integration"`).

---

## Testes obrigatórios para "done"

| Teste | Arquivo | Verifica |
|-------|---------|---------|
| Atribuição correta | `test_writer.py` | Source A não lista pages de B |
| Plan SHA256 | `test_planner.py` | Hash salvo = hash lido |
| Apply rejeita plano modificado | `test_writer.py` | Mensagem clara de erro |
| Idempotência | `test_writer.py` | `apply(apply(existing)) == apply(existing)` |
| Regiões gerenciadas | `test_writer.py` | Marcadores presentes após 1º apply |
| Apply atômico — falha parcial | `test_writer.py` | Nenhum arquivo wiki escrito |
| Apply atômico — sucesso | `test_writer.py` | Todos os arquivos escritos atomicamente |
| CI verde | GitHub Actions | `pytest` passa no Ubuntu e macOS |

---

## Critério de "done" da versão 0.2

- [ ] Todos os 7 testes acima passam
- [ ] CI configurado e verde em Ubuntu + macOS + Python 3.11 e 3.12
- [ ] `git diff --stat` após `apply` com mesmo batch duas vezes: vazio
- [ ] Source pages de um batch com 2 fontes distintas referem apenas as páginas que cada uma influenciou
- [ ] `LICENSE` presente
- [ ] `mypy scripts/batch/writer.py scripts/batch/planner.py` sem erros críticos

---

## O que NÃO fazer nesta versão

- Não adicionar `wikiforge transaction recover` — é engineering overhead sem necessidade imediata
- Não criar `staging/operations/<op-id>/` — `update-plan.json` + `update-plan.sha256` é suficiente
- Não implementar regiões gerenciadas para a `create_new_page` — só páginas que vão receber updates futuros precisam de marcadores (páginas novas ficam corretas na primeira escrita)
- Não modificar o schema do `manifests/sources.yml` — isso pertence à versão 0.3
