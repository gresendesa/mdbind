# Instruções do LLM - smd-product

```yaml
section: template.smd-product.instructions
title: Instruções do LLM
status: active
template: smd-product
tags: [template, llm, product, shape-up, smd]
```

Use este pacote para uma memória de desenvolvimento no estilo Shape Up orientado a produto.

## Regras de Operação

```yaml
section: template.smd-product.instructions.operating-rules
title: Regras de Operação
status: active
tags: [rules, llm]
```

* Leia primeiro o `CONSTITUTION.md`. Ele tem as regras do projeto e prevalece sobre estas instruções.
* As funcionalidades são descritas como pitches no `PITCHES.md` ou como especificações em `specs/`.
* Registre as principais decisões de design no `decisions.md`.
{% if not on_server|default(false) %}* O agente deve localizar e verificar a frase secreta de verificação do espaço de trabalho (canary) para garantir ciência sobre a memória do projeto antes de prosseguir.
{% endif %}* Valide o estado do espaço de trabalho com `mdb validate` após qualquer alteração relevante na memória.
