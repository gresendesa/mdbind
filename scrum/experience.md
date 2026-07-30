# Experience - Retrospective and Process Memory

```yaml
section: project-experience
schema: schema/experience-log.schema.json
record_type: experience-log
status: active
owner: gresendesa
created: "2026-04-08"
last_updated: "2026-07-30"
```

[@ref: schema-backed memory backlog](backlog/B-037.md#B-037)
[@ref: architecture log](architecture.md#project-architecture)

Document status: active
Owner: gresendesa
Creation date: 2026-04-08
Last updated: 2026-07-30

## Purpose

Record observed problems in the development process, their causes, and how to prevent recurrence.

## Record format

- ID:
- Date:
- Context:
- Problem:
- Impact:
- Root cause:
- Corrective action:
- Preventive action:
- Status: open | mitigated | resolved | obsolete
- Owner:

## Records

---

- ID: EXP-003
- Date: 2026-07-30
- Context: SPR-2026-31 / B-062
- Problem: Renderable MdBind directives under ordinary nested headings were
  silently omitted from parsed sections and therefore never became graph edges.
- Impact: Dependency sections could look correct in Markdown while graph
  traversal and validation ignored their references.
- Root cause: Directive binding stopped at the first nested heading to prevent
  child-section leakage, but did not distinguish independently bound child
  sections from ordinary structural headings.
- Corrective action: Bind metadata first, then assign directives across unbound
  nested headings while excluding independently bound descendant ranges.
- Preventive action: Added before-state characterization plus parser, graph,
  CLI validation, nested ownership, ordering, isolation, and cache invalidation
  regression coverage.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-001
- Date: 2026-06-09
- Context: SPR-2026-11 / B-029
- Problem: `mdb context --json` crashed when section metadata contained a
  YAML date value such as `created_at: 2026-06-08`.
- Impact: JSON context output was unavailable for repositories using date-like
  metadata values.
- Root cause: PyYAML parsed the date-like scalar as a Python `date`, and the CLI
  called `json.dumps` without a serializer for non-JSON-native values.
- Corrective action: Added a CLI JSON serialization helper that uses
  `default=str` and routed CLI JSON output through it.
- Preventive action: Added regression tests for `context --json` and
  `context-compose --json` with YAML date metadata.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-002
- Date: 2026-06-11
- Context: SPR-2026-12 / B-031
- Problem: `mdb diff --json` could crash while parsing historical Markdown
  files from Git because `ParsedSection.file_path` received a `PosixPath`.
- Impact: Structural diff output was unavailable for affected repositories and
  wrappers around MDBind received an internal traceback.
- Root cause: The CLI historical graph builder called `parse_text(content,
  abs_path)` with `abs_path` as a `Path`, while the parser/model contract
  expects a string file path.
- Corrective action: Pass `str(abs_path)` to `parse_text` in the `mdb diff`
  historical parsing path.
- Preventive action: Added a regression test using an isolated temporary Git
  repository and `mdb diff --since HEAD --json`.
- Status: resolved
- Owner: gresendesa
