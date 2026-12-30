# The constitution of a project

A template does not bring rules. It says **what must be defined**, and the person gives the rules.
MdBind checks the answers, numbers the articles, and writes `CONSTITUTION.md`.

The five templates of MdBind use this contract, and yours can too.

## The contract of a template

Name the file in `manifest.yaml`, with `constitution: constitution.yaml`, and take `CONSTITUTION.md`
out of `files`.

```yaml
constitution_version: 1
target: scrum/CONSTITUTION.md       # the file to write
manual: mdb.md#manual               # link to the section that explains how the memory works
placeholders:
  - id: done
    required: true                  # false: without an answer, the title does not appear
    title: {en: Of the work, pt_br: Do trabalho}
    description: {en: What must happen before a task is done., pt_br: O que precisa acontecer antes de uma tarefa ser concluída.}
```

Each placeholder becomes a title of the text. `mdb pack` refuses a contract with errors. The rules of
change (`changes`) and the four choices below are in every contract, without being declared.

## The values

```yaml
constituent: Marta                  # who grants the constitution
based_on: Fiscal em Dia             # only when the origin is historical
choices: {origin: historical, purpose: directive, extension: analytic, stability: super_rigid}
articles:
  done:
    - text: "A calculation is done only when:"
      items: [the tests pass, Davi compares it with the previous month]
      paragraphs: [This is also true for corrections.]
  changes:
    - text: Only Marta changes this constitution.
      change: never
```

| Choice | Options |
|--------|---------|
| `origin` | `dogmatic` (made from zero), `historical` (based on the constitution of another project) |
| `purpose` | `guarantee` (limits), `directive` (goals), `balance` (how the work is done today) |
| `extension` | `synthetic` (short), `analytic` (detailed) |
| `stability` | `flexible`, `semi_rigid`, `rigid`, `super_rigid`, `immutable` |

Each article records how it changes, in `change`: `free` (like any text), `process` (as the
constitution says), or `never`. The stability gives the default. `semi_rigid` needs at least one
`free` article, `super_rigid` at least one `never`, and `immutable` needs `immutable_confirmed: true`,
because nothing can be corrected later. Today `change` is only a record: no command enforces it.

A value is always one line of plain text. Markdown marks at the start of the line, links of MdBind,
and template marks are refused.

## `mdb init`

- `--constitution FILE` reads the values from YAML or JSON.
- In a terminal, without the file, `mdb init` asks for each definition and shows how many are left.
- What has no answer stays in the text as "To be defined", with `status: draft`, and a warning lists it.

Another record can cite an article: `[@ref: Art. 3](CONSTITUTION.md#constitution.art-3)`.

## The templates of MdBind

They all need four subjects (the project, the powers of people, the powers of agents, and what is
done), besides the choices and the rules of change. The rhythm of the work, the limits, and other
rules are optional. How the memory works is in `manual.md`, and not in the constitution.

In Kanban, the limits of the board are numbers in `wip_limits`, in `BOARD.md`: give them with
`--var limit_doing=3` and `--var limit_blocked=2`, or change them later. Projects created with an
older template keep their files. A memory whose limits are in its constitution, imported again with
`--template kanban`, needs `wip_limits` in `BOARD.md` for the dashboard to show them.
