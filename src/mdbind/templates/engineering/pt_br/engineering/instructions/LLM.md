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

* Leia primeiro o `CONSTITUTION.md` e depois as leis que ele lista, em `laws/`. Eles têm as regras do projeto e prevalecem sobre estas instruções.
* As decisões de arquitetura (ADRs) são arquivos em `adr/`, e o `ADR.md` é o índice delas. As propostas (RFCs) são arquivos em `rfcs/`.
* Os marcos são seções do `ROADMAP.md`. O `manual.md` explica os registros e o status de cada um.
{% if not on_server|default(false) %}* O agente deve localizar e verificar a frase secreta de verificação do espaço de trabalho (canary) para garantir ciência sobre a memória do projeto antes de prosseguir.
{% endif %}* Valide o estado do espaço de trabalho com `mdb validate` após qualquer alteração relevante na memória.
