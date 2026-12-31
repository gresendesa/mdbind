# Como esta memória funciona

```yaml
section: manual
title: Como esta memória funciona
status: active
template: smd-minimal
```

Este manual tem o que o MdBind precisa para funcionar. As regras do projeto estão em `CONSTITUTION.md`
e nas leis que ele lista, em `laws/`. Se este manual divergir delas, valem elas.

## Arquivos

```yaml
section: manual.files
title: Arquivos
status: active
```

- [@ref: README.md](README.md#minimal-readme): o projeto em poucas palavras.
- [@ref: todo.md](todo.md#minimal-todo): a lista de tarefas.
- [@ref: CHANGELOG.md](CHANGELOG.md#minimal-changelog): o que mudou, por data.
- [@ref: instructions/LLM.md](instructions/LLM.md#template.smd-minimal.instructions): instruções para agentes de IA.
- [@ref: mdb.md](mdb.md#template.smd-minimal.mdb): os comandos do `mdb`.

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
