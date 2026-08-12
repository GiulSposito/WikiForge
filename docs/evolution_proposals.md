# Direção recomendada

A evolução coerente para o **WikiForge** não é transformá-lo em uma alternativa genérica ao `claude-obsidian`.

O diferencial do projeto é outro: funcionar como um **compilador de conhecimento**, no qual fontes brutas são transformadas em uma wiki estruturada, interligada e versionada — e essa wiki compilada é o artefato principal, não apenas um índice auxiliar para RAG em tempo de consulta. ([GitHub][1])

Portanto, eu importaria do `claude-obsidian` principalmente a camada de:

* confiabilidade transacional;
* recuperação após falhas;
* aprovação vinculada ao conteúdo exato;
* separação entre engine e vault;
* testes operacionais e empacotamento.

E preservaria do `WikiForge`:

* a taxonomia opinativa;
* a compilação em múltiplas etapas;
* a distinção entre fontes, entidades, conceitos, decisões e sínteses;
* a wiki Markdown como produto final;
* a revisão humana antes de promover conhecimento de maior abstração.

Também é importante notar que a versão atual do repositório já incorporou diversas evoluções que apareceriam numa comparação inicial: `raw/` imutável, etapas explícitas de batch, planejamento antes do apply, validações, lint, revisão e regras de qualidade. Não faz sentido reapresentar esses itens como se ainda não existissem. ([GitHub][1])

---

# 1. Corrigir três pontos críticos antes de ampliar funcionalidades

## 1.1 Corrigir a atribuição dos planos às fontes

Há um problema concreto na implementação atual do writer.

O código agrupa planos utilizando o slug da página de destino e depois cria uma lista global `all_plans`. Essa mesma lista é passada para a renderização de cada source page. O renderer, por sua vez, usa esses planos para montar as seções de páginas atualizadas e conflitos. Em um batch com várias fontes, uma source page pode acabar declarando atualizações que foram produzidas por outra fonte. 

### Evolução proposta

Cada `PageMutationPlan` deveria carregar explicitamente:

```yaml
source_refs:
  - source_id: meeting-2026-07-14
    revision_id: sha256:abc123
    claim_ids:
      - claim-017
      - claim-021
```

O writer passaria para cada source page somente os planos que realmente referenciam aquela fonte.

### Teste mínimo

Criar um teste de integração com:

* fonte A criando ou atualizando conceito X;
* fonte B criando ou atualizando entidade Y;
* duas source pages distintas;
* garantia de que A não referencia Y e B não referencia X.

Esse seria o primeiro PR que eu abriria, porque é uma correção de proveniência, não apenas uma melhoria arquitetural.

---

## 1.2 Vincular a aprovação ao plano exato

Atualmente, o comando `plan` gera o planejamento, enquanto o `apply` recebe um booleano `--plan-confirmed`. Entretanto, durante o apply o plano é reconstruído. Isso significa que o usuário pode revisar uma versão e, caso staging, configuração ou curadoria tenham mudado, aplicar uma versão diferente daquela que efetivamente revisou. 

### Evolução proposta

O planejamento deve gerar um **operation bundle imutável**:

```text
staging/operations/<operation-id>/
├── plan.json
├── inputs.json
├── baselines.json
├── diagnostics.json
└── plan.sha256
```

O fluxo passaria a ser:

```bash
wikiforge plan --batch batch-123

wikiforge apply \
  staging/operations/op-456/plan.json \
  --approved-plan-sha256 4f83...
```

O apply não deveria reconstruir o plano. Ele deveria:

1. carregar exatamente o plano salvo;
2. recalcular seu hash;
3. verificar os hashes das entradas e dos arquivos de destino;
4. recusar a operação se qualquer elemento tiver mudado.

O booleano “confirmado” seria substituído por uma aprovação verificável.

---

## 1.3 Transformar o apply em uma transação real

O writer atual usa arquivo temporário e replace atômico para arquivos individuais, o que é positivo. Mas a operação completa envolve vários arquivos da wiki, `sources.yml`, log e reconstrução do índice. Uma falha no meio pode deixar uma parte aplicada e outra não; arquivos com baseline divergente também podem ser pulados sem necessariamente abortar toda a operação. 

O padrão mais valioso a importar do `claude-obsidian` é exatamente o conceito de **uma operação lógica como uma única transação recuperável**, com lock, journal, backups, substituição atômica, rollback e comando de recuperação. ([GitHub][2])

### Protocolo sugerido

1. Adquirir um lock exclusivo do vault.
2. Revalidar todos os baselines.
3. Renderizar todos os arquivos temporários.
4. Validar Markdown, frontmatter, links e invariantes.
5. Criar um journal contendo arquivos anteriores e novos hashes.
6. Aplicar todo o conjunto.
7. Atualizar manifests, índice e log dentro da mesma operação.
8. Em qualquer falha, restaurar o estado anterior.
9. Manter um comando `recover`.

Exemplo:

```bash
wikiforge transaction inspect op-456
wikiforge transaction recover op-456
wikiforge transaction rollback op-456
```

Os testes deveriam incluir falhas injetadas:

* após o primeiro arquivo;
* antes do manifest;
* durante a atualização do índice;
* após uma interrupção abrupta;
* com duas instâncias tentando aplicar simultaneamente.

Essa é provavelmente a evolução com maior impacto sobre a confiança no sistema.

---

# 2. Criar um ledger durável de claims e evidências

O modelo interno já contém claims, identificadores, locators e referências à fonte. Porém, a source page renderizada apresenta apenas uma parte das claims e dos trechos, enquanto o staging não é o artefato versionado principal. Assim, toda a riqueza da extração não fica necessariamente preservada de maneira completa e consultável no resultado durável. 

A evolução seria introduzir uma **representação intermediária persistente**, semelhante ao IR de um compilador.

Por exemplo:

```yaml
claim_id: claim-017
source_id: architecture-review
revision_id: sha256:abc123
kind: decision
text: "O serviço utilizará autenticação OAuth 2.0."
locator:
  page: 12
  line_start: 218
  line_end: 223
verbatim_hash: sha256:def456
status: active
supports:
  - decision/oauth-authentication
contradicts: []
extraction:
  compiler_version: 0.3.0
  schema_version: 2
  provider: anthropic
  model: model-name
  prompt_hash: sha256:789xyz
```

Esse ledger poderia ficar em:

```text
manifests/claims/
manifests/relations/
manifests/source-revisions/
```

ou em arquivos JSONL compactos.

## Por que isso combina com o projeto

A wiki Markdown continuaria sendo o produto legível e editável por humanos. O ledger seria a representação intermediária utilizada pelo compilador para:

* recompilar páginas;
* explicar a origem de cada afirmação;
* detectar remoções;
* comparar revisões;
* avaliar qualidade;
* reconstruir a wiki de forma determinística.

A arquitetura ficaria conceitualmente assim:

```text
Fonte bruta
    ↓
Extração normalizada
    ↓
Claim/evidence ledger
    ↓
Resolução e curadoria
    ↓
Wiki Markdown compilada
```

Isso fortalece, em vez de enfraquecer, a metáfora de compilador.

---

# 3. Separar “fonte lógica” de “revisão da fonte”

No scanner atual, o identificador da fonte combina slug e hash do conteúdo. Quando o conteúdo muda, surge uma nova chave. Isso é útil para deduplicação, mas não representa claramente que duas versões são revisões da mesma fonte lógica. 

### Modelo sugerido

```yaml
source_id: weekly-architecture-review
revision_id: sha256:abc123
previous_revision_id: sha256:987def
canonical_location: raw/transcripts/architecture-review.md
observed_at: 2026-08-10
```

Assim:

* `source_id` identifica o documento lógico;
* `revision_id` identifica um snapshot específico;
* o hash continua garantindo imutabilidade;
* revisões podem ser comparadas;
* mudanças podem ser propagadas.

## O ganho principal: recompilação incremental

Quando uma fonte é alterada, o sistema deveria calcular:

* claims adicionadas;
* claims modificadas;
* claims removidas;
* entidades renomeadas;
* relações invalidadas;
* decisões potencialmente superadas.

Hoje, a tendência do writer é acrescentar conhecimento. Um compilador robusto também precisa ser capaz de **descompilar ou retrair conhecimento**.

Por exemplo:

```yaml
status: retracted
retracted_by_revision: sha256:new-revision
previous_status: active
```

Páginas dependentes poderiam ser automaticamente marcadas:

```yaml
status: needs-review
reason: upstream-claim-retracted
```

Essa funcionalidade seria um diferencial importante em relação a pipelines que apenas acumulam resumos.

---

# 4. Tornar o writer idempotente e estrutural

Na atualização de uma página existente, o writer atual pode acrescentar uma nova seção completa de claims. Em múltiplas execuções, isso cria risco de headings repetidos, conteúdo duplicado e crescimento por append, em vez de recompilação determinística. 

### Evolução proposta

O writer deveria operar sobre uma estrutura Markdown, não apenas sobre strings.

Possíveis operações internas:

```text
upsert_claim
retract_claim
upsert_relation
remove_relation
replace_generated_summary
set_confidence
mark_conflict
resolve_conflict
```

Cada elemento compilado teria uma chave estável.

Uma alternativa simples seria usar regiões gerenciadas:

```markdown
## Key Claims

<!-- wikiforge:begin claims -->
- [claim-017] ...
- [claim-021] ...
<!-- wikiforge:end claims -->
```

O conteúdo fora dessas regiões permaneceria sob controle humano.

### Invariantes

* Aplicar o mesmo plano duas vezes produz diff vazio.
* Alterações manuais fora das regiões gerenciadas são preservadas.
* Claims não são duplicadas.
* Uma claim removida da revisão deixa de aparecer na projeção.
* A ordem é determinística.
* O mesmo conjunto de entradas gera os mesmos bytes de saída.

Essa mudança aproxima o writer de um compilador real, em vez de um agente que edita notas incrementalmente.

---

# 5. Criar uma camada unificada de source adapters

A estrutura do repositório prevê artigos, papers, slides, repositórios, imagens e web clippings. Porém, o scanner batch atual está concentrado em `.md`, `.txt`, `.vtt` e `.srt`. ([GitHub][1])

A evolução não deveria ser “adicionar vários parsers diretamente ao batch”. O ideal seria definir uma interface comum:

```python
class SourceAdapter:
    def probe(self, input_ref) -> bool: ...
    def capture(self, input_ref) -> RawSnapshot: ...
    def prepare(self, snapshot) -> PreparedSource: ...
```

`PreparedSource` teria:

```yaml
source_id: ...
revision_id: ...
media_type: application/pdf
text_blocks: [...]
locators:
  kind: page
metadata: ...
sensitivity: internal
```

## Ordem de implementação recomendada

1. **PDF**, com locator por página.
2. **HTML e web clipping**, armazenando snapshot e URL canônica.
3. **Repositórios de código**, com locator `arquivo + linhas + commit`.
4. **PPTX**, com locator por slide.
5. **DOCX**, com heading, parágrafo e página quando disponível.
6. Imagens e OCR apenas posteriormente.

A prioridade deve ser manter locators confiáveis. Ingerir muitos formatos sem conseguir citar a posição da evidência enfraqueceria a principal proposta do sistema.

---

# 6. Introduzir avaliações semânticas, não apenas estruturais

O QA atual cobre aspectos importantes como schema, tipos de entidade, presença de fonte, locators, slugs duplicados e erros do provedor. A inspeção do código, porém, indica que essas verificações são predominantemente estruturais; elas não medem diretamente se a claim é fiel ao trecho, se duas entidades foram corretamente unificadas ou se uma contradição é real. 

### Criar um corpus de avaliação versionado

```text
tests/evals/
├── entity-resolution/
├── claim-extraction/
├── contradiction-detection/
├── source-revisions/
├── query-grounding/
└── incremental-compilation/
```

### Métricas recomendadas

| Dimensão                | Pergunta                                                          |
| ----------------------- | ----------------------------------------------------------------- |
| Faithfulness            | A claim é sustentada pelo trecho citado?                          |
| Locator accuracy        | O locator aponta para a evidência correta?                        |
| Entity resolution       | Entidades iguais foram unificadas sem fundir entidades distintas? |
| Contradiction precision | As contradições sinalizadas são realmente incompatíveis?          |
| Citation completeness   | Todas as afirmações factuais possuem evidência?                   |
| Retraction propagation  | Claims removidas deixam de aparecer nas páginas dependentes?      |
| Idempotência            | Recompilar sem mudanças produz diff vazio?                        |
| Query grounding         | A resposta contém apenas afirmações sustentadas pela wiki?        |

A suíte poderia ter dois níveis:

* **determinístico**, executado sempre no CI;
* **semantic eval**, opcional, que utiliza um modelo avaliador e registra modelo, prompt e custo.

O objetivo não seria perseguir uma única nota, mas impedir regressões entre versões de prompts, modelos, taxonomia e resolver.

---

# 7. Completar a estratégia de consulta sem abandonar a wiki compilada

O próprio repositório já documenta uma direção baseada em query routing, índice enriquecido e mapas de domínio. O manifest de roteamento ainda aparece essencialmente como estrutura a ser preenchida. ([GitHub][3])

Essa direção deve ser concluída antes de introduzir uma arquitetura complexa de embeddings.

### Pipeline de consulta sugerido

```text
Pergunta
   ↓
Detecção de domínio e tipos de página
   ↓
Busca lexical sobre a wiki compilada
   ↓
Expansão controlada por wikilinks
   ↓
Ranqueamento por confiança, status e evidência
   ↓
Resposta citada
```

Uma implementação pragmática seria:

* gerar automaticamente um índice a partir de frontmatter, aliases, abstracts e links;
* usar SQLite FTS5 ou BM25 local sobre as páginas compiladas;
* expandir um ou dois níveis no grafo;
* considerar `confidence`, `status`, atualidade e número de fontes;
* permitir regras manuais no router como override.

Embeddings poderiam ser um plugin opcional, nunca a fundação obrigatória.

Isso preserva a tese do projeto:

> a IA consulta uma base de conhecimento já compilada, em vez de tentar reconstruir o conhecimento diretamente das fontes a cada pergunta.

---

# 8. Transformar os tipos de página em passes reais do compilador

A taxonomia atual já prevê tipos ricos como:

* project;
* pattern;
* decision;
* synthesis;
* comparison;
* question;
* data dictionary.

Entretanto, o planner batch está concentrado sobretudo em mutações de conceitos e entidades; propostas de decisão aparecem como material para revisão, não como um pipeline completo de promoção e ciclo de vida. 

### Evolução proposta: passes de compilação

#### Pass 1 — Extração fiel

Produz claims, citações, entidades candidatas e locators.

#### Pass 2 — Canonicalização

Resolve entidades, aliases, conceitos e relações.

#### Pass 3 — Conhecimento operacional

Identifica, com regras específicas:

* decisões;
* requisitos;
* riscos;
* compromissos;
* responsáveis;
* datas;
* questões em aberto.

#### Pass 4 — Conhecimento de ordem superior

Produz candidatos a:

* padrões;
* comparações;
* sínteses;
* mapas;
* conclusões transversais.

Cada passe teria limiares diferentes.

### Exemplo de regras

Uma decisão só seria promovida se tivesse:

* frase ou trecho de evidência;
* contexto temporal;
* status `proposed`, `accepted`, `superseded` ou `rejected`;
* participantes ou owner quando disponíveis;
* relação com fonte e revision ID.

Um padrão só seria criado quando:

* aparecer em mais de uma fonte independente;
* tiver evidências claramente listadas;
* não depender de uma contradição ainda não resolvida;
* passar por revisão humana.

Essa evolução aproveita uma capacidade já desenhada na taxonomia, em vez de adicionar uma funcionalidade paralela.

---

# 9. Incorporar políticas de privacidade e egress no código

A configuração padrão utiliza serviços de modelo externos, e as regras operacionais já alertam para confirmar o escopo em fontes confidenciais. Hoje isso aparece principalmente como orientação ao agente; o próximo passo seria transformar a orientação em enforcement. ([GitHub][1])

### Frontmatter ou manifest da fonte

```yaml
sensitivity: confidential
processing_policy:
  allowed_modes:
    - local
  allowed_providers: []
  redact_pii: true
  retain_remote_batch: false
```

Ou:

```yaml
sensitivity: internal
processing_policy:
  allowed_providers:
    - anthropic
  allowed_regions:
    - us
```

### Comportamento esperado

Antes do submit:

1. classificar a fonte;
2. verificar a política;
3. apresentar os dados que sairão do ambiente;
4. aplicar redaction quando exigido;
5. registrar provider, modelo e hashes no egress log;
6. falhar de forma segura caso não exista uma política permitida.

Isso é especialmente coerente com um projeto que pretende processar reuniões, documentos internos, decisões e conhecimento organizacional.

---

# 10. Criar explicabilidade de compilação

Além de perguntar “o que a wiki sabe?”, o usuário deveria conseguir perguntar:

* por que essa afirmação está nesta página?
* qual fonte introduziu essa relação?
* em qual revisão ela apareceu?
* qual modelo e prompt a extraíram?
* por que duas entidades foram unificadas?
* qual operação alterou esta página?
* quais páginas dependem desta claim?

### Comando proposto

```bash
wikiforge explain wiki/concepts/oauth.md
```

Saída:

```text
Claim claim-017
  Introduced by: operation op-456
  Source: weekly-architecture-review
  Revision: sha256:abc123
  Locator: lines 218-223
  Extraction model: ...
  Resolver decision: exact alias match
  Current dependents:
    - wiki/decisions/authentication-strategy.md
    - wiki/projects/customer-portal.md
```

Esse comando seria alimentado pelo ledger de claims, pelo journal transacional e pelo grafo de dependências. É uma evolução muito mais alinhada ao projeto do que simplesmente adicionar outro chatbot.

---

# 11. Separar engine e vault, mas sem perder a experiência simples

Hoje, scripts, configurações, Obsidian, fontes e wiki convivem no mesmo repositório. Isso facilita clonar e começar, mas pode complicar upgrades e a evolução de múltiplos vaults. O `claude-obsidian` evita isso mantendo o produto separado do vault do usuário. ([GitHub][1])

Eu faria essa separação de maneira opcional:

```text
wikiforge-engine/
    pacote Python
    prompts
    schemas
    adapters
    CLI

customer-knowledge-vault/
    raw/
    wiki/
    maps/
    manifests/
    .wikiforge.yml
```

Com comandos:

```bash
wikiforge init ./new-vault
wikiforge adopt ./existing-vault
wikiforge upgrade ./existing-vault
wikiforge doctor ./existing-vault
```

O repositório atual poderia continuar existindo como:

* reference vault;
* demonstração;
* template;
* ambiente de desenvolvimento end-to-end.

Essa separação só deveria acontecer depois do núcleo transacional e do modelo de proveniência. Fazer isso antes pode gerar uma reorganização grande sem resolver os principais riscos.

---

# 12. Elevar a prontidão como projeto open source

Na árvore principal revisada, a engenharia já contém uma suíte de testes e vários módulos bem separados, mas não aparecem no mesmo nível de maturidade pública elementos como licença explícita e uma camada ampla de CI e release comparável ao outro projeto. O `claude-obsidian`, por exemplo, mantém testes e workflows multiplataforma, documentação de contribuição, segurança e licença. ([GitHub][4])

Evoluções úteis:

* licença explícita;
* `CONTRIBUTING.md`;
* `SECURITY.md`;
* CI em Linux, macOS e smoke test em Windows;
* lint e type checking;
* testes com providers simulados;
* testes de falha transacional;
* testes de upgrade de schema;
* build reproduzível do pacote;
* changelog e processo de release.

Isso não altera a proposta funcional, mas torna possível adotá-la com segurança fora do ambiente do autor.

---

# O que eu não importaria do `claude-obsidian`

## Modos genéricos de organização

Não priorizaria PARA, LYT, Zettelkasten e vários estilos intercambiáveis. A taxonomia opinativa é parte do valor do `WikiForge`.

## Compatibilidade imediata com muitos hosts de agentes

Claude Code, Codex, Cursor e outras ferramentas poderiam ser suportados no futuro, mas uma matriz ampla de compatibilidade aumentaria muito a superfície de testes. Primeiro, o compilador deve ser independente do provider internamente.

## Vector database como componente central

Isso mudaria o projeto de “wiki compilada” para “pipeline RAG”. Busca lexical e grafo sobre o Markdown compilado são mais coerentes como base.

## Síntese e commits totalmente automáticos

Extração de baixa abstração pode ser bastante automatizada. Decisões, padrões, conflitos resolvidos e sínteses organizacionais devem continuar tendo gates explícitos.

## Suporte universal a qualquer mídia de imediato

PDF, HTML, repositórios e slides cobrem boa parte dos casos de alto valor. OCR, áudio, vídeo e visão podem entrar depois que locators, transações e proveniência estiverem sólidos.

---

# Roadmap sugerido

## `0.2 — Trustworthy Compiler Core`

Objetivo: garantir que aplicar uma compilação seja seguro e reproduzível.

* corrigir atribuição de planos por fonte;
* criar hash verificável do plano;
* aplicar o plano salvo, sem reconstruí-lo;
* implementar lock, journal, rollback e recovery;
* tornar o writer idempotente;
* incluir testes de falha injetada;
* instituir CI e licença.

## `0.3 — Provenance and Recompilation`

Objetivo: saber exatamente de onde veio o conhecimento e como ele muda.

* ledger completo de claims e evidências;
* `source_id` estável e `revision_id`;
* propagação de claims removidas e superadas;
* grafo de dependências;
* comando `explain`;
* adapters para PDF, HTML e repositórios;
* políticas de privacidade e egress.

## `0.4 — Knowledge Quality at Scale`

Objetivo: melhorar qualidade, consulta e conhecimento de ordem superior.

* corpus de semantic evals;
* métricas de faithfulness, resolução e contradição;
* query router gerado;
* FTS5 ou BM25 sobre a wiki compilada;
* passes para decisions, patterns, questions e synthesis;
* observabilidade de modelos, prompts, tokens, custos e regressões.

---

# Prioridade consolidada

| Ordem | Evolução                        | Impacto                                         |
| ----: | ------------------------------- | ----------------------------------------------- |
|     1 | Corrigir proveniência por fonte | Evita registros factualmente errados            |
|     2 | Aprovação por hash do plano     | Garante que o revisado seja o aplicado          |
|     3 | Transação com rollback/recovery | Evita vault parcialmente atualizado             |
|     4 | Ledger durável de claims        | Cria base para auditoria e recompilação         |
|     5 | Fonte lógica + revisões         | Permite atualizar e retrair conhecimento        |
|     6 | Writer estrutural e idempotente | Evita duplicação e preserva edições humanas     |
|     7 | Semantic evals                  | Mede qualidade real, não só validade estrutural |
|     8 | Adapters com locators           | Amplia fontes sem perder evidência              |
|     9 | Passes de conhecimento superior | Explora a taxonomia diferenciada do repo        |
|    10 | Consulta lexical e por grafo    | Escala sem abandonar o Markdown compilado       |
|    11 | Políticas de egress             | Viabiliza uso com conteúdo sensível             |
|    12 | Separação engine/vault          | Facilita adoção, upgrades e múltiplos vaults    |

## Síntese

A ideia mais valiosa a absorver do `claude-obsidian` não é BM25, suporte a vários agentes ou múltiplos métodos de organização. É o conceito de **operação verificável e recuperável**.

Já o diferencial próprio que o `WikiForge` deveria aprofundar é:

> **um compilador incremental, auditável e consciente de revisões, capaz de explicar como cada evidência bruta se transformou em conhecimento estruturado.**

Essa direção mantém a personalidade do repositório e o distancia tanto de um simples conjunto de prompts quanto de mais uma implementação genérica de RAG.

A avaliação acima é uma revisão estática da branch principal observada em **10 de agosto de 2026**; a suíte de testes não foi executada localmente.

[1]: https://github.com/GiulSposito/myWikiLLM "GitHub - GiulSposito/myWikiLLM: Agentes e skills de engine para uma wiki de conhecimento pessoal mantido por LLM — um vault estruturado onde material bruto (artigos, papers, transcrições, etc.) é transformado em uma base de conhecimento interligada em Markdown, copilada pelo Claude Code com front-end em Obsidian. · GitHub"
[2]: https://github.com/AgriciDaniel/claude-obsidian "GitHub - AgriciDaniel/claude-obsidian: Self-organizing AI second brain for Obsidian + Claude Code. Drop any source and Claude reads, links, and files it into one connected knowledge graph of plain Markdown you own. AI note-taking, personal knowledge management (PKM), and an open-source Notion alternative. Based on Karpathy's LLM Wiki pattern. · GitHub"
[3]: https://github.com/GiulSposito/myWikiLLM/blob/main/docs/query-optimization-strategy.md "myWikiLLM/docs/query-optimization-strategy.md at main · GiulSposito/myWikiLLM · GitHub"
[4]: https://github.com/GiulSposito/myWikiLLM/tree/main/scripts "myWikiLLM/scripts at main · GiulSposito/myWikiLLM · GitHub"
