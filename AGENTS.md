# AGENTS Instructions - MDBind

## Living Memory MVP workspace boundary

When the workspace contains both repositories, `mdbind/` is the primary,
writable implementation repository and the authoritative source of project
memory. `Backlog.md/` is a sibling reference implementation and selective
source donor; keep it unmodified unless the PO explicitly places a change to
that repository in scope.

All durable Living Memory Platform changes must be represented in MdBind-native
Markdown and Git. Do not run Backlog.md as an independent writer for MdBind
files, do not make SQLite authoritative, and do not import Backlog.md as a
runtime dependency. Preserve its MIT attribution in every copied or derived
source file.

## Contexto deste repositorio



## Objetivo do agente em novas sessoes

1. Respeitar a constituicao em scrum/CONSTITUTION.md.
2. Conduzir sprint planning com participacao do owner (PO).
3. Perguntar prioridade PO dos itens de backlog antes de recortar sprint.
4. Atualizar os arquivos de memoria em scrum/ de forma disciplinada.
5. Evitar mudancas de contrato sem versionamento.
6. Preservar historico de decisoes (nao apagar historico, apenas marcar obsolete quando necessario).

## Regras obrigatorias de processo

1. Antes de qualquer implementacao relevante:
- ler scrum/CONSTITUTION.md
- ler scrum/backlog.md
- ler scrum/backlog/<ID do item>.md dos itens em doing e da sprint ativa
- ler scrum/sprint.md
- ler scrum/sprint/<ID da sprint>.md da sprint ativa
- ler scrum/experience.md
- ler scrum/decisions.md

2.1 Se a sprint estiver pausada por dependencia externa:
- nao continuar implementacao de codigo
- registrar status de pausa nos arquivos de sprint/backlog
- preparar somente artefatos de suporte (runbook, checklists, docs)

3. Em todo planning:
- perguntar ao PO a Prioridade PO dos itens candidatos
- registrar Prioridade PO no backlog
- recortar sprint com base nessa prioridade
- decompor tarefas tecnicas
- calcular risco por tarefa e risco da sprint

4. Definition of Done (DoD):
- teste manual documentado
- checklist de regressao executado
- memoria atualizada nos arquivos scrum/

5. Regras de arquitetura e dados:
- migracoes devem ser reversiveis
- migracoes de dados sao obrigatorias em mudancas estruturais
- contratos de API nao devem quebrar sem versionamento

## Convencoes de identificacao

- Backlog: B-YYYY-MM-NNN (ex. B-2027-01-001)
- Sprint: SPR-YYYY-MM-NNN (ex. SPR-2027-01-001)
- Tarefas da sprint: TXX, citada com o ID da sprint
- A numeracao recomeca a cada mes. Vale para registros criados a partir de janeiro de 2027;
  os anteriores (B-XXX, SPR-YYYY-NN, S{N}-TXX) mantem os seus IDs.

Nenhum item deve entrar em doing sem ID e Prioridade PO.

## Gestao da memoria do projeto

Atualizar sempre que houver mudanca:

- scrum/backlog.md:
  - manter somente consolidado sintetico dos itens

- scrum/backlog/<ID do item>.md:
  - manter detalhes completos por item
  - atualizar escopo, criterios, dependencias, owner, risco e data

- scrum/sprint.md:
  - manter somente consolidado sintetico das sprints

- scrum/sprint/<ID da sprint>.md:
  - no inicio: escopo, owners, risco e ordem
  - no fim: concluidos, pendencias e resumo

- scrum/architecture.md:
  - registrar mudancas de componentes, contratos e fluxos

- scrum/experience.md:
  - registrar retrospectivas, incidentes, causa raiz e prevencao

- scrum/decisions.md:
  - registrar decisoes de arquitetura da memoria e governanca

## Estilo de colaboracao com o owner

- Tratar o owner como PO no planejamento.
- Perguntar prioridade quando houver disputa de escopo.
- Propor opcoes curtas com trade-offs claros.
- Executar e atualizar documentacao na mesma sessao.
