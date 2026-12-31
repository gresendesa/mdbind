# Como esta memória funciona

```yaml
section: manual
title: Como esta memória funciona
status: active
template: smd-kanban
```

Este manual tem o que o MdBind precisa para funcionar. As regras do projeto estão em `CONSTITUTION.md`
e nas leis que ele lista, em `laws/`. Se este manual divergir delas, valem elas.

## Arquivos

```yaml
section: manual.files
title: Arquivos
status: active
```

- [@ref: BOARD.md](BOARD.md#kanban-board): os cartões, um arquivo para cada um em `cards/`, e as colunas.
- [@ref: decisions.md](decisions.md#kanban-decisions): o formato das decisões, um arquivo para cada uma em `decisions/`.
- [@ref: lessons.md](lessons.md#kanban-lessons): o formato das lições, um arquivo para cada uma em `lessons/`.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-kanban.instructions): instruções para agentes de IA.
- [@ref: mdb.md](mdb.md#template.smd-kanban.mdb): os comandos do `mdb`.

## Para agentes de IA

```yaml
section: manual.agents
title: Para agentes de IA
status: active
```

- Leia e altere esta memória com o `mdb` ou com as ferramentas do Memory Server.
- Toda seção tem um bloco de metadados YAML depois do título. As seções se ligam com `@ref` e
  `@include`. Execute `mdb validate` depois de uma mudança.
- Para citar uma regra, aponte para o artigo: `[@ref: Art. 1º](CONSTITUTION.md#constitution.art-1)`. Em uma lei, a
  seção tem o nome do arquivo dela: `law.<nome>.art-1`.
- O caminho de um vínculo começa na pasta do arquivo em que ele está. Em um arquivo de uma subpasta, a mesma
  regra é `../CONSTITUTION.md#constitution.art-1`.
- Em cada artigo, `change` diz como ele muda: `free` (como qualquer texto), `process` (como a constituição
  define) ou `never` (nunca). Uma lei só muda com a aprovação da pessoa.
