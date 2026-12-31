# Como esta memória funciona

```yaml
section: manual
title: Como esta memória funciona
status: active
template: smd-engineering
```

Este manual tem o que o MdBind precisa para funcionar. As regras do projeto estão em `CONSTITUTION.md`
e nas leis que ele lista, em `laws/`. Se este manual divergir delas, valem elas.

## Arquivos

```yaml
section: manual.files
title: Arquivos
status: active
```

- [@ref: ADR.md](ADR.md#adr-index): o índice das decisões de arquitetura, um arquivo para cada uma em `adr/`.
- [@ref: ROADMAP.md](ROADMAP.md#engineering-roadmap): os marcos.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-engineering.instructions): instruções para agentes de IA.
- [@ref: mdb.md](mdb.md#template.smd-engineering.mdb): os comandos do `mdb`.

As propostas (RFCs) ficam em `rfcs/`.

## Registros

```yaml
section: manual.records
title: Registros
status: active
```

- Uma decisão (ADR) é um arquivo em `adr/`, com um vínculo no `ADR.md`. Status: `proposed`, `approved`, `replaced`, `obsolete`.
- Uma proposta (RFC) é um arquivo em `rfcs/`, com um vínculo no marco ou na decisão a que pertence. Status: `proposed`,
  `approved`, `refused`, `obsolete`.
- Um marco é uma seção do `ROADMAP.md`. Status: `todo`, `doing`, `blocked`, `done`, `obsolete`.
- Os campos de todo registro: `status`, `owner`, `created` e `last_updated`. Os formatos dos IDs estão nas leis.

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
