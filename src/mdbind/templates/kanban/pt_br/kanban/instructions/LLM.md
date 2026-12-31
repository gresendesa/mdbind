# Instruções do LLM - smd-kanban

```yaml
section: template.smd-kanban.instructions
title: Instruções do LLM
status: active
template: smd-kanban
tags: [template, llm, kanban, smd]
```

Use este pacote para uma memória contínua baseada em fluxo operada por IA.

## Regras de Operação

```yaml
section: template.smd-kanban.instructions.operating-rules
title: Regras de Operação
status: active
tags: [rules, llm]
```

* Leia primeiro o `CONSTITUTION.md` e depois as leis que ele lista, em `laws/`. Eles têm as regras do projeto e prevalecem sobre estas instruções.
* Cada cartão é um arquivo em `cards/`. O `BOARD.md` explica o formato e tem os limites das colunas em `wip_limits`; não tem lista.
* Cada decisão é um arquivo em `decisions/`. O `decisions.md` explica o formato.
* Cada lição é um arquivo em `lessons/`. O `lessons.md` explica o formato.
{% if not on_server|default(false) %}* O agente deve localizar e verificar a frase secreta de verificação do espaço de trabalho (canary) para garantir ciência sobre a memória do projeto antes de prosseguir.
{% endif %}* Valide o estado do espaço de trabalho com `mdb validate` após qualquer alteração relevante na memória.
