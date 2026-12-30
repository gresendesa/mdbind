# Instruções do LLM - smd-engineering

```yaml
section: template.smd-engineering.instructions
title: Instruções do LLM
status: active
template: smd-engineering
tags: [template, llm, engineering, adr, rfc, smd]
```

Use este pacote para uma memória técnica de desenvolvimento de engenharia.

## Regras de Operação

```yaml
section: template.smd-engineering.instructions.operating-rules
title: Regras de Operação
status: active
tags: [rules, llm]
```

* Leia primeiro o `CONSTITUTION.md`. Ele tem as regras do projeto e prevalece sobre estas instruções.
* As decisões de design são escritas como Arquivos de Decisão Arquitetural (ADRs) sob `adr/`.
* As propostas são escritas como documentos RFC em `rfcs/`.
* Mantenha o arquivo de índice `ADR.md` sincronizado com todas as decisões ativas.
{% if not on_server|default(false) %}* O agente deve localizar e verificar a frase secreta de verificação do espaço de trabalho (canary) para garantir ciência sobre a memória do projeto antes de prosseguir.
{% endif %}* Valide o estado do espaço de trabalho com `mdb validate` após qualquer alteração relevante na memória.
