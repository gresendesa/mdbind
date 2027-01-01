# The constitution of a project

A template does not bring rules of the project. It says **what must be defined**, and the person gives the rules.
MdBind checks the answers, numbers the articles, and writes `CONSTITUTION.md`.

The rules of the **method**, such as when a sprint ends, are [complementary laws](#the-laws): the template brings
them written, and the person may change them.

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

## The laws

Name the file in `manifest.yaml`, with `laws: laws.yaml`. It needs a `constitution`, whose text lists the laws in a
title of its own, before the rules of change.

```yaml
laws_version: 1
title: {en: Of the complementary laws, pt_br: Das leis complementares}
article:                            # how the constitution presents the list; the items are the laws
  en: {text: "People and agents follow these laws:", paragraphs: [The constitution prevails.]}
  pt_br: {text: "Pessoas e agentes cumprem estas leis:", paragraphs: [Vale a constituição.]}
laws:
  - id: done                        # the file is laws/done.md, beside the constitution
    title: {en: Of finished work, pt_br: Do trabalho pronto}
    about: {en: When an item is finished., pt_br: Quando um item está pronto.}
    receives: [done]                # optional: answers of an older version that now belong to this law
    language: false                 # optional: true in the one law that has the rule about the official language
    articles:
      - en: {text: "An item is finished only when:", items: [the tests pass, somebody saw it working]}
        pt_br: {text: "Um item só fica pronto quando:", items: [os testes passam, alguém viu funcionando]}
```

`mdb pack` refuses laws with errors: a text that is missing in a language, an article with a different number of items
or paragraphs in each language, a repeated `id`, or a law that is also in `files`. Write each law so that it is
understood alone: only the constitution points to the laws, and other records may cite any article, such as
`[@ref: Art. 1](laws/done.md#law.done.art-1)`.

Every article of a law has `change: process`: it changes only with the approval of the person, also when the
constitution is flexible or immutable. [The server](#changing-it-on-the-server) asks who approved it; in a local folder
the mark is only a record.

When a law gives the format of the IDs, such as `B-YYYY-MM-NNN` (`AAAA` in Portuguese), the layout of the new memory
follows it: with `B-NNN` in the law, the first item is `B-001`. The numbers can change, and the letters before them
cannot. A format that cannot be used, or two formats for one type, are refused.

## The official language

A memory has one official language, chosen when the project is created: English (`en`) or Brazilian Portuguese
(`pt_br`). The files of the template and every later record are written in it. IDs, names of fields, and codes of status
are not translated.

The rule is an article of a law, and its value is in the metadata of the same law, so that programs can read it:

```bash
mdb metadata get laws/memory.md#law.memory language
```

In a template where no law has `language: true`, the field `language` is in the constitution. To change the language
later, change the article and the field together: it is valid from then on, and nothing is translated. The server refuses
a change in which the rule names one of the two languages and the field has the other.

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

To change a law, give all its articles in `laws`; the others enter as they are:

```yaml
laws:
  done:
    - text: "An item is finished only when:"
      items: [the tests pass, Davi saw it working on a phone]
```

An answer that an older version of the template asked for in the constitution, and now belongs to a law (`receives`),
is not lost: its articles go to the end of that law. With `change: free` or `never` it is refused, with the reason.

| Choice | Options |
|--------|---------|
| `origin` | `dogmatic` (made from zero), `historical` (based on the constitution of another project) |
| `purpose` | `guarantee` (limits), `directive` (goals), `balance` (how the work is done today) |
| `extension` | `synthetic` (short), `analytic` (detailed) |
| `stability` | `flexible`, `semi_rigid`, `rigid`, `super_rigid`, `immutable` |

Each article records how it changes, in `change`: `free` (like any text), `process` (as the
constitution says), or `never`. The stability gives the default. `semi_rigid` needs at least one
`free` article, `super_rigid` at least one `never`, and `immutable` needs `immutable_confirmed: true`,
because nothing can be corrected later. The [server](#changing-it-on-the-server) enforces `change`; in a local folder it is
only a record.

A value is always one line of plain text. Markdown marks at the start of the line, links of MdBind,
template marks, and characters that nobody can see are refused.

## `mdb init`

- `--lang` gives the official language. In a terminal, without it, `mdb init` asks, and needs an answer. Without a
  terminal it is English, and a line says so.
- `--constitution FILE` reads the values from YAML or JSON.
- In a terminal, without the file, `mdb init` asks for each definition and shows how many are left.
- In a terminal, it then shows one line for each law, and you can read, write again, add, or remove articles.
  Without a terminal, the laws enter as they are, except those in the file.
- What has no answer stays in the text as "To be defined", with `status: draft`, and a warning lists it.

Another record can cite an article: `[@ref: Art. 3](CONSTITUTION.md#constitution.art-3)`.

## A new project on the server

1. `GET /v1/templates` lists the templates. `GET /v1/templates/kanban?language=pt_br` says what the
   constitution must define, what each choice means, the laws with all their articles (`laws`), the other settings, the official languages (`languages`), and how
   an agent should conduct the conversation (`conversation`). Here `language` is only that of the answer.
2. `POST /v1/project-previews` receives the answers and returns a `text` for a person to read, and a `code`. The text has the
   complete constitution and each law that changed; `laws` says which ones enter as they are, and `id_formats` how the
   records will be numbered. It writes nothing. When something is missing or wrong, `data` says what, and how much is left.
3. After the person approves the text, `POST /v1/projects` with the same body and the `code` creates the
   project in one commit. The author is who made the request.

```json
{
  "project": "village-garden", "template": "kanban", "language": "en", "name": "Village garden",
  "constitution": {"constituent": "Ana", "choices": {}, "articles": {}},
  "settings": {"limit_doing": 3}
}
```

`language` is the [official language](#the-official-language) of the memory, and it is never assumed: without it, nothing
is created, and `data.missing` has `language`. The `constitution` has the form of [the values](#the-values), also for the
`laws` that change: each one with all its articles. Another answer, another person, another day
(UTC), or a restart of the server makes the code useless: the error is `preview_required`, and a new
preview gives a new code. The same request repeated after a lost answer returns the same project, with
`replayed: true`, while nothing else was written to it. The server cannot know whether the person read the text.

`analysis` is optional: the classification made by the AI (`practice`, `ideology`, `content`, each with a
`class` and a `reason`), only with `permitted: true`, after the person allows it. It is kept in
`constitution-analysis.md` as a forecast, because a new project has no practice yet.

With OAuth, the member needs the role `mdbind:create-project` ([docs/oauth-setup.md](oauth-setup.md#members-who-create-projects)),
and creates through the MCP tools `template_list`, `template_describe`, `project_preview`, and `project_create`.

The administrator can add templates: packages made by `mdb pack`, in the folder `templates` of the data
folder of the server. The name of the file is the name of the template (lowercase letters, digits, `-`,
`_`), and it cannot replace one of MdBind. The checksum in a package shows damage, not who made it: add only
packages that you trust.

## A project that exists

A project made before the laws, or imported, works as before. It receives the laws of its template only when its person
approves them, in two steps:

1. The preview writes nothing. It returns the `text` for the person, the `laws` with their articles, what the constitution
   says today about the same subjects (`already`), the formats of the IDs in use (`id_formats`), how an agent should
   conduct the conversation (`conversation`), and a `code`.
2. After a yes, the adoption writes the laws and their list in one commit, with the same answers, the `code`, and
   `approved_by`.

| | Preview | Adoption |
|---|---|---|
| MCP | `laws_preview` | `laws_adopt` |
| HTTP, in `/v1/projects/ID/commands/` | `laws.preview` | `laws.adopt` |
| `mdb`, on the server or with `--root` | `mdb laws --language en` | the same, with `--code` and `--approved-by` |

- `language` is the official language from now on, and is never assumed. Nothing that exists is translated.
- `laws` has only the laws that change, each with all its articles; `without` has those that the person does not want.
- No rule is removed. The constitution receives one title at its end, with the next numbers, so every citation stays right.
  Where it disagrees with a law, the constitution prevails.
- An immutable constitution does not change: the laws enter, but it does not list them (`listed: false`). The same happens
  without a `CONSTITUTION.md` on the server.
- A law must say the formats of the IDs that the memory uses. While they differ, `problems` says where, and there is no `code`.
- If the constitution, an answer, or the day (UTC on the server) changed, the code is useless (`preview_required`): preview, and show it again.
- The template is the one that the project came from; when the memory does not say it, give `template`.
- A constitution that ends inside a block of code or a comment that was not closed cannot list the laws: close it first.
- It works once. A project that has laws changes them, or receives another, with `file.change`.

The files of the older template stay as they are: its instructions may still say "as the constitution says", and the list in the
constitution leads from there to the laws.

## Changing it on the server

`file.change` and `mdb file` change `CONSTITUTION.md` like any other file, but follow its own rules, in the
`change` of each article:

| `change` | On the server |
|----------|---------------|
| `free` | Changes like any text |
| `process` | Needs `approved_by`, the name of who approved exactly this text; without it, the error is `approval_required` |
| `never` | Refused, for everybody. Nobody can delete the article or change its mark either |

A law always needs `approved_by`, with any constitution: to change, delete, or move it, to add a new one, and to change
the list of the laws in the constitution. The format of the IDs in a law and `id_format` in `.mdb/memory.yaml` change in
the same call, or the change is refused.

A new article of the constitution, and the text around the articles, count as `process`, unless it is flexible. An
immutable constitution does not change at all. The name goes to the history; the server cannot know
whether the person really approved. In a local folder nothing stops the change, and a constitution
without these marks is free on the server too.

A person approves what they see: a change that adds characters that nobody can see to a law, or to the constitution, is
refused.

## The templates of MdBind

They all need three subjects (the project, the powers of people, and the powers of agents), besides the choices and
the rules of change. The limits and other rules are optional. How the memory works is in
`manual.md`, and not in the constitution. The rules of the method are laws, and three are in every template: the memory
of the project, the work sessions (with the same text in all of them), and finished work.

| Template | The other laws |
|----------|----------------|
| Scrum (`default`) | names and numbers, planning of a sprint, closing of a sprint |
| Kanban (`kanban`) | names and numbers, flow of the cards |
| Engineering (`engineering`) | names and numbers, technical decisions |
| Product (`product`) | names and numbers, cycles |
| Minimal (`minimal`) | none; the rhythm of the work is an optional subject of the constitution |

In Scrum, who approves is the PO. In the others, it is "the person who decides", and the constitution says who that is.

In Kanban, the limits of the board are numbers in `wip_limits`, in `BOARD.md`: give them with
`--var limit_doing=3` and `--var limit_blocked=2`, or change them later. Projects created with an
older template keep their files. A memory whose limits are in its constitution, imported again with
`--template kanban`, needs `wip_limits` in `BOARD.md` for the dashboard to show them.
