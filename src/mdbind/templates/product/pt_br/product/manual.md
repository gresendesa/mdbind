# Como esta memória funciona

```yaml
section: manual
title: Como esta memória funciona
status: active
template: smd-product
```

Este manual tem o que o MdBind precisa para funcionar. As regras do projeto estão em `CONSTITUTION.md`
e nas leis que ele lista, em `laws/`. Se este manual divergir delas, valem elas.

## Arquivos

```yaml
section: manual.files
title: Arquivos
status: active
```

- [@ref: PITCHES.md](PITCHES.md#product-pitches): as propostas de funcionalidades.
- [@ref: decisions.md](decisions.md#product-decisions): as decisões do produto.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-product.instructions): instruções para agentes de IA.
- [@ref: mdb.md](mdb.md#template.smd-product.mdb): os comandos do `mdb`.

As especificações ficam em `specs/`, e o trabalho de cada ciclo, em `cycles/`.

## Registros

```yaml
section: manual.records
title: Registros
status: active
```

- Um pitch é uma seção do `PITCHES.md`. Status: `proposed`, `doing`, `blocked`, `done`, `dropped`.
- Um ciclo é um arquivo em `cycles/`, com um vínculo nos pitches escolhidos para ele. Status: `doing`, `done`, `obsolete`.
- Uma especificação é um arquivo em `specs/`, com um vínculo no pitch dela. Status: `active`, `obsolete`.
- Uma decisão é uma seção do `decisions.md`. Status: `proposed`, `approved`, `replaced`, `obsolete`.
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
