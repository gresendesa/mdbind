# Experience - Retrospective and Process Memory

```yaml
section: project-experience
schema: schema/experience-log.schema.json
record_type: experience-log
status: active
owner: gresendesa
created: "2026-04-08"
last_updated: "2027-01-01"
```

[@ref: schema-backed memory backlog](backlog/B-037.md#B-037)
[@ref: architecture log](architecture.md#project-architecture)

Document status: active
Owner: gresendesa
Creation date: 2026-04-08
Last updated: 2027-01-01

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

- ID: EXP-014
- Date: 2027-01-01
- Context: SPR-2027-01-002 / B-098 (T02)
- Problem: `mdb validate` reported items and sprints without a link from the constitution, although `.mdb/memory.yaml` declares them. The
  release notes of 1.4.0 say that it accepts them.
- Impact: False errors (143 in this memory) in every copy with a layout. The Memory Server was not affected.
- Root cause: The function used `yaml` without importing it, and `except Exception` hid the error as "no layout". A test from before
  the feature still expected the old result, so the suite was green.
- Corrective action: The import was added, and the old test was replaced by tests of the promised behavior.
- Preventive action: A function that ignores errors needs a test of its success, not only of its failures.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-013
- Date: 2027-01-01
- Context: SPR-2027-01-001 / B-097 (T01)
- Problem: Three tests failed on the first day of 2027, without any change in the code.
- Impact: None for users. The suite was red until the tests were corrected.
- Root cause: The tests compared pages with fixed dates, but the pages used the real day.
- Corrective action: The day is fixed in those tests.
- Preventive action: A test with dates in its data also fixes the day of the server.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-012
- Date: 2026-12-31
- Context: SPR-2026-45 / B-099 (S45-T08)
- Problem: The rules of change of a constitution were read before the validation, with a reader of their own. One change with YAML
  aliases that grow kept a thread of the server busy without end, and a constitution with the line breaks of Windows had no
  protection.
- Impact: In 1.6.0, whoever writes to a project can stop the server, and an imported constitution may change without an approval.
  No case is known to have happened.
- Root cause: The reader accepted only one way of writing the metadata, and turned any value into text. The limits of EXP-011 were
  in the validation, which came later.
- Corrective action: The rules read only simple values, in every form that the parser accepts (version 1.7.0).
- Preventive action: `tests/test_platform_laws_hostile.py`. Code that reads a file before the validation needs hostile cases of its own.
- Status: resolved in 1.7.0
- Owner: gresendesa

---

- ID: EXP-011
- Date: 2026-12-30
- Context: SPR-2026-43 / B-086 and B-084 (S43-T08, S43-T09)
- Problem: Until 1.4.0, who could write to one project could make the server open
  any address or show part of a file of its machine, through the `schema` of a
  section, and could stop it for everybody with a slow expression or text.
- Impact: Not observed in use. It affects servers with writers who are not
  trusted, or agents that copy text of others.
- Root cause: The server reused the validation of the local `mdb`, where the
  person who writes the files is the one who runs the command.
- Corrective action: On the server, a schema is a file of the memory, and files
  and schemas are read in a helper process with limits of time and memory.
- Preventive action: `tests/test_platform_hostile_content.py`. Every new use of
  local code by the server asks first who wrote the content.
- Status: resolved in 1.5.0
- Owner: gresendesa

---

- ID: EXP-010
- Date: 2026-12-27
- Context: SPR-2026-37 / B-073 (S37-T01)
- Problem: Two validations of the same memory could describe an old error
  differently: an include cycle was reported at any of its sections, and a link
  to the memory root (`..#x`) showed the random name of the checkout.
- Impact: The server compares errors as text, so a memory with one of these
  errors could refuse writes that had nothing to do with it. Found by reading
  the code; not observed in use.
- Root cause: The cycle search followed the order of a set, which changes with
  the checkout path; only the paths below the checkout were made relative.
- Corrective action: The cycle search follows the order of the files, and the
  checkout path is always removed.
- Preventive action: Equivalence tests compare two validations of each tree in
  different checkouts, including cycles and links to the root.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-009
- Date: 2026-12-26
- Context: SPR-2026-35 / B-076 (S35-T05)
- Problem: Dulwich `send_pack` replaced a commit pushed by someone else,
  without a warning, in an experiment with a local Git server.
- Impact: None in production; used as it is, the server would have destroyed
  the work of others in the remote.
- Root cause: The library leaves the fast-forward check to its caller, unlike
  the `git push` command.
- Corrective action: Ancestor check before every push; the Git server refuses
  changes made after the check.
- Preventive action: Destructive cases are tried in an experiment before the
  design; tests cover divergence, and removing the check makes 4 of them fail.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-008
- Date: 2026-12-26
- Context: SPR-2026-34 / B-066, B-069 (acceptance review)
- Problem: A backtracking regex in `memory.query` froze the whole server; a
  regex with parentheses, such as `/^(todo|done)$/`, returned no results with
  `ok: true`; `mdb import` crashed with a traceback on shallow clones and
  submodules and did not report ignored uncommitted files.
- Impact: Any client could stop the service for everyone, and an agent could
  conclude that existing items did not exist.
- Root cause: The 1.x query code was exposed on a shared server without
  reviewing it for untrusted input; Python `re` holds the GIL and has no
  timeout. The tokenizer split regexes at parentheses and leftover tokens were
  ignored. Characterization tests pinned the existing output, defects included.
- Corrective action: Regex search with a time limit per query, regex tokens
  kept whole, malformed expressions rejected by the server, typed import
  errors, and an uncommitted-files warning; 15 new tests.
- Preventive action: Reads moved from the CLI to the server are tested with
  hostile input, and acceptance measures simultaneous clients.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-007
- Date: 2026-11-19
- Context: SPR-2026-34 / B-069 (manual validation)
- Problem: `mdb import` without `--json` crashed with `AttributeError`
  (`report.repo`) after the import had completed, so the command exited with
  a traceback although the project was created correctly.
- Impact: A successful import looked failed to a human operator; a retry
  would then be refused with "project already exists".
- Root cause: The human-readable summary used a field name that does not
  exist on `ImportReport` (`repo_name`). The CLI test only exercised `--json`,
  so the text branch was never executed by automated tests.
- Corrective action: Fixed the field name; `test_cli_import_export` now runs
  the text branch and checks its summary line.
- Preventive action: CLI tests for new commands cover both the `--json` and
  the text output branch. Manual validation keeps running the commands as a
  human would (without `--json`).
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-006
- Date: 2026-11-17
- Context: SPR-2026-33 / B-065 (retrospective)
- Problem: Under 6 concurrent HTTP writers, write latency reached p95 5.96 s
  (p50 1.70 s) even on a small memory.
- Impact: HTTP clients with short default timeouts (5-10 s) could abort writes
  that the server later commits, leaving the caller unsure of the outcome.
- Root cause: Every reapply after a lost compare-and-swap revalidates the
  whole candidate tree (DEC-009), and validation is CPU bound in one process.
- Corrective action: Measurements recorded in B-073; documented guidance of a
  write timeout of at least 30 s. Envelopes are deterministic, so a client
  can confirm the outcome by reading the artifact.
- Preventive action: The live-server test reports p50/p95 on every run;
  B-073 (incremental validation) carries the fix.
- Update 2026-12-27: B-073 implemented in SPR-2026-37; writes on `scrum/` went
  from 1.3 s to 0.14 s.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-004
- Date: 2026-11-17
- Context: SPR-2026-32 / B-063, B-064
- Problem: Concurrent writers crashed with dulwich `FileLocked`, first on ref
  updates and later on loose object writes.
- Impact: Without handling, concurrent memory writes would fail randomly
  instead of retrying or reapplying.
- Root cause: dulwich takes lock files with O_EXCL and raises immediately on
  contention. Identical objects (same content hash) written by two writers at
  the same time contend for the same object lock.
- Corrective action: Ref CAS retries with backoff until a deadline; object
  writes go through a proxy that waits until the object exists.
- Preventive action: Multi-process and multi-thread tests
  (`test_concurrent_processes_never_lose_a_commit`,
  `test_concurrent_creations_receive_distinct_ids`,
  `test_multi_process_writers_lose_nothing`) run in the regular suite.
- Status: resolved
- Owner: gresendesa

---

- ID: EXP-005
- Date: 2026-11-17
- Context: Memory Server planning and SPR-2026-32 manual validation
- Problem: A broken `@ref` (`decisions.md` without a section anchor) was
  committed in `scrum/memory-server.md`, and the memory already held 16
  other legacy errors.
- Impact: Memory graph edges silently missing; validation noise hides new
  errors.
- Root cause: Planning records were checked only with `mdb validate --file`,
  which skips external targets by design. Repository-wide validation was not
  run because `mdb validate` at the repository root fails on intentional test
  fixtures.
- Corrective action: Fixed the ref; validated with `mdb validate --root scrum`.
- Preventive action: Validate memory changes with `mdb validate --root scrum`
  (not only `--file`). The Memory Server rejects writes that add errors.
- Status: mitigated (legacy errors remain)
- Owner: gresendesa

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
