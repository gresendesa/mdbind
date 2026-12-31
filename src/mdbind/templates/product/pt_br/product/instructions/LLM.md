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

* Leia primeiro o `CONSTITUTION.md` e depois as leis que ele lista, em `laws/`. Eles têm as regras do projeto e prevalecem sobre estas instruções.
* Os pitches são seções do `PITCHES.md`, e as decisões, do `decisions.md`. As especificações são arquivos em `specs/`, e os ciclos, em `cycles/`.
* O `manual.md` explica os registros e o status de cada um.
{% if not on_server|default(false) %}* O agente deve localizar e verificar a frase secreta de verificação do espaço de trabalho (canary) para garantir ciência sobre a memória do projeto antes de prosseguir.
{% endif %}* Valide o estado do espaço de trabalho com `mdb validate` após qualquer alteração relevante na memória.
