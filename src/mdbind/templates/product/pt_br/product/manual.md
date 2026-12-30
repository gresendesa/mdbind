# Como esta memória funciona

```yaml
section: manual
title: Como esta memória funciona
status: active
template: smd-product
```

Este manual tem o que o MdBind precisa para funcionar. As regras do projeto estão em `CONSTITUTION.md`.
Se houver divergência entre os dois, vale a constituição.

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

## Para agentes de IA

```yaml
section: manual.agents
title: Para agentes de IA
status: active
```

- Leia e altere esta memória com o `mdb` ou com as ferramentas do Memory Server.
- Toda seção tem um bloco de metadados YAML depois do título. As seções se ligam com `@ref` e
  `@include`. Execute `mdb validate` depois de uma mudança.
- Para citar uma regra, aponte para o artigo: `[@ref: Art. 1º](CONSTITUTION.md#constitution.art-1)`.
- O caminho de um vínculo começa na pasta do arquivo em que ele está. Em um arquivo de uma subpasta, a mesma
  regra é `../CONSTITUTION.md#constitution.art-1`.
- Em cada artigo, `change` diz como ele muda: `free` (como qualquer texto), `process` (como a constituição
  define) ou `never` (nunca).
