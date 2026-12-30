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

* Leia primeiro o `CONSTITUTION.md`. Ele tem as regras do projeto e prevalece sobre estas instruções.
* Mantenha um arquivo para cada cartão em `cards/` e mude o `status` dele assim que o trabalho andar. O `BOARD.md` explica o formato; não tem lista.
* Respeite os limites de trabalho em andamento de `wip_limits`, no `BOARD.md`, quando houver.
* Registre cada decisão em seu próprio arquivo, em `decisions/`. O `decisions.md` explica o formato.
* Registre cada lição em seu próprio arquivo, em `lessons/`. O `lessons.md` explica o formato.
{% if not on_server|default(false) %}* O agente deve localizar e verificar a frase secreta de verificação do espaço de trabalho (canary) para garantir ciência sobre a memória do projeto antes de prosseguir.
{% endif %}* Valide o estado do espaço de trabalho com `mdb validate` após qualquer alteração relevante na memória.
