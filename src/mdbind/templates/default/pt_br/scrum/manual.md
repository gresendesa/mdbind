# Como esta memória funciona

```yaml
section: manual
title: Como esta memória funciona
status: active
template: smd-default
```

Este manual tem o que o MdBind precisa para funcionar. As regras do projeto estão em `CONSTITUTION.md`
e nas leis que ele lista, em `laws/`. Se este manual divergir delas, valem elas.

## Arquivos

```yaml
section: manual.files
title: Arquivos
status: active
```

- [@ref: backlog.md](backlog.md#backlog): o resumo do backlog; cada item tem seu arquivo em `backlog/`.
- [@ref: sprints.md](sprints.md#sprints): o resumo das sprints; cada sprint tem seu arquivo em `sprints/`.
- [@ref: decisions.md](decisions.md#decisions): o formato das decisões; cada uma tem seu arquivo em `decisions/`.
- [@ref: experience.md](experience.md#experience): o formato das lições; cada uma tem seu arquivo em `experience/`.
- [@ref: architecture.md](architecture.md#architecture): o desenho do sistema.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-default.instructions): instruções para agentes de IA.
- [@ref: mdb.md](mdb.md#template.smd-default.mdb): os comandos do `mdb`.

## IDs

```yaml
section: manual.ids
title: IDs
status: active
```

Os formatos dos IDs, e as regras deles, estão nas leis. O Memory Server fornece o próximo ID.

## Escalas

```yaml
section: manual.scales
title: Escalas
status: active
```

- `po_priority` tem a prioridade de um item, e `risk` o risco, em números.
- O significado dos números, e o risco de uma sprint, estão nas leis.

## Registros

```yaml
section: manual.records
title: Registros
status: active
```

- Status de um item: `todo`, `refined`, `planned`, `doing`, `review`, `blocked`, `done`, `obsolete`.
- Status de uma sprint: `planned`, `doing`, `review`, `blocked`, `done`, `cancelled`, `obsolete`.
- Status de uma decisão: `proposed`, `approved`, `replaced`, `obsolete`.
- Status de uma lição: `open`, `mitigated`, `resolved`, `obsolete`.
- Os campos de todo registro: `status`, `owner`, `created` e `last_updated`.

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
