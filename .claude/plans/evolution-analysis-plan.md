# Plano: Análise Crítica e Documentos de Evolução

## O que foi encontrado

### Bugs confirmados por inspeção do código

**Bug 1 — Atribuição de planos às fontes (Proposta 1.1)**
Arquivo: `scripts/batch/writer.py` linha 374 e 425.
```python
all_plans = [mp for plans in source_to_plans.values() for mp in plans]
# ...
applied_plans = all_plans   # ← passado para TODA fonte, não só as dela
source_page = render_source_page(source_key, extraction, resolution_map, applied_plans, ...)
```
O renderer (`renderer.py` linha 77-86) usa `applied_plans` para montar "Pages Updated" e
"Contradictions" de cada source page. Com `all_plans`, fonte A declara ter atualizado
páginas que só fonte B tocou. Bug de proveniência real, não apenas arquitetural.

**Bug 2 — Apply reconstrói o plano (Proposta 1.2)**
`batch_ingest.py` linha 360: `plan = build_update_plan(state, _VAULT_ROOT)`.
O `apply` chama `build_update_plan()` novamente em vez de carregar o
`update-plan.json` que o `plan` gerou e o usuário revisou. Se os arquivos de
curadoria mudarem entre `plan` e `apply`, o plano aplicado difere do revisado.

**Bug 3 — Writer não é idempotente (Proposta 4)**
`writer.py` linhas 124-128: `apply_mutation_to_existing_page` sempre anexa uma nova
seção `## Key Claims` ao final da página. Rodar `apply` duas vezes cria seções
duplicadas. Mesmo problema nos blocos de conflitos e questões abertas.

### Issues de arquitetura válidas confirmadas

- `query-routing.yml` está vazio (`topics: {}`). O skill `/wiki-query` não tem roteamento
  eficiente. Válido completar.
- O batch planner só cria/atualiza concepts e entities. Decisions, questions e patterns
  só existem no fluxo de ingestão unitária. Válido estender.
- Artifacts de staging são gitignored — extração, resolução e curadoria desaparecem após
  o batch. Para recompilação e auditoria, alguma forma de persistência é necessária.

### O que é escopo maior do que o necessário agora

- Proposta 1.3 completa: vault lock + journal + `mywikillm transaction recover` é
  engenharia significativa. O valor imediato é: renderizar todos os temporários →
  validar todos → renomear todos em sequência. Rollback = git.
- Proposta 2 completa: YAML de claim ledger por claim com `verbatim_hash` e
  `prompt_hash` é muito pesado para começar. Basta persistir os JSONs de extração
  fora do staging.
- Proposta 10 (explain): depende de ledger e journal. Não pode ser construída de
  forma independente agora.
- Proposta 11 (separar engine/vault): grande reestruturação. Deve vir por último.

### O que a proposta acerta claramente

- Mantém a identidade do projeto: compilador de conhecimento, não RAG genérico.
- Não sugere vector DB como componente central.
- Não sugere commits automáticos.
- Não sugere suporte a múltiplos agentes imediatamente.
- A taxonomia opinativa é preservada.
- O roadmap está na ordem certa: confiabilidade → proveniência → qualidade/escala.

---

## Documentos a criar

### `docs/plan-v0.2-trustworthy-core.md`
Correções de bugs + apply seguro + CI básico. Prioridade máxima.

Cobre: Bug 1 (atribuição de planos), Bug 2 (apply carrega plano salvo), Bug 3
(writer idempotente com regiões gerenciadas), apply atômico simplificado, CI + licença.

### `docs/plan-v0.3-provenance.md`  
Identidade da fonte + persistência + adaptadores + privacidade.

Cobre: source_id estável (Prop 3), persistência de extração fora de staging (Prop 2
simplificada), interface de source adapters com PDF e HTML (Prop 5), políticas de
privacidade/egress (Prop 9).

### `docs/plan-v0.4-quality-scale.md`
Qualidade semântica + consulta + tipos de página avançados.

Cobre: corpus de semantic evals (Prop 6), query layer com FTS5/SQLite (Prop 7),
passes de compilação para decisions e questions (Prop 8 escopo reduzido), comando
explain (Prop 10, após ledger), separação engine/vault (Prop 11).

---

## Formato dos planos

Cada plano será um guia de implementação acionável para o Claude Code:
- Análise do estado atual do codebase
- Escopo exato (o que entra, o que não entra)
- Arquivos a criar e modificar com funções/assinaturas
- Testes obrigatórios
- Critério de "done" verificável
