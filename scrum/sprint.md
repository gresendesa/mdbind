# Sprints - Consolidator

```yaml
section: project-sprints
record_type: sprint-consolidator
status: active
owner: gresendesa
created: "2026-04-08"
last_updated: "2027-01-01"
```

Document status: active
Owner: gresendesa
Creation date: 2026-04-08
Last updated: 2027-01-01

## Purpose

This file is a synthetic consolidator of sprints.

Full details for each sprint are in dedicated files under scrum/sprint/.

## Convention

- Sprint: SPR-YYYY-MM-NNN (until 2026: SPR-YYYY-NN)
- Detailed file: scrum/sprint/<ID of the sprint>.md

## Registered sprints

### SPR-2026-01

- Status: done
- Focus: Full mdgraph implementation (models, pipeline, CLI, cycles, cache)
- PO Priority of items: 2 (high) for all
- Sprint risk: high (B-007 risk 3; resolved)
- Result: 9/9 items delivered, 107 tests passing
- Detailed file: scrum/sprint/SPR-2026-01.md

### SPR-2026-02

- Status: done
- Focus: Renderable directive syntax as Markdown link (B-011)
- PO Priority of items: 1 (critical)
- Sprint risk: medium
- Result: 1/1 item delivered, 130 tests passing
- Note: includes heading normalization hotfix in composer (root always becomes H1, children relativized correctly)

### SPR-2026-03

- Status: done
- Focus: Configurable depth in tree command (B-012)
- PO Priority of items: 1 (critical)
- Sprint risk: low
- Result: 1/1 item delivered, 126 tests passing
- Detailed file: scrum/sprint/SPR-2026-03.md

### SPR-2026-04

- Status: done
- Focus: YAML syntax for section metadata block (B-013)
- PO Priority of items: 1 (critical)
- Sprint risk: medium
- Result: 1/1 item delivered, 132 tests passing
- Detailed file: scrum/sprint/SPR-2026-04.md

### SPR-2026-05

- Status: done
- Focus: Documentation translation, spec expansion (§9–§11), B-015 (validate), B-025 (--json)
- PO Priority of items: B-014 = 2 (high), B-015 = 1 (critical), B-025 = 1 (critical)
- Sprint risk: low (weighted avg 1.33)
- Result: 5/5 tasks done, 152 tests passing
- Detailed file: scrum/sprint/SPR-2026-05.md

### SPR-2026-06

- Status: done
- Focus: IA v1 graph operations — context, backlinks, search, impact
- PO Priority of items: 2 (high) for all
- Sprint risk: medium (weighted avg 1.75)
- Result: 4/4 tasks done, 178 tests passing
- Detailed file: scrum/sprint/SPR-2026-06.md

### SPR-2026-07

- Status: done
- Focus: IA v2 graph operations — neighbors, explain, diff, query, context-compose
- PO Priority of items: 2 (high) for all
- Sprint risk: medium (weighted avg 2.2)
- Result: 5/5 tasks done, 209 tests passing
- Detailed file: scrum/sprint/SPR-2026-07.md

### SPR-2026-08

- Status: done
- Focus: B-014 completion — README rewrite + examples translation
- PO Priority of items: 2 (high)
- Sprint risk: low (all documentation)
- Result: 3/3 tasks done, 209 tests passing
- Detailed file: scrum/sprint/SPR-2026-08.md

### SPR-2026-09

- Status: done
- Focus: B-026 — rename project to MdBind, CLI command to mdb
- PO Priority: 2 (high)
- Sprint risk: medium
- Result: 5/5 tasks done, 209 tests passing
- Detailed file: scrum/sprint/SPR-2026-09.md

### SPR-2026-10

- Status: done
- Focus: B-027 — README.md ideal for GitHub project homepage
- PO Priority of items: 2 (high)
- Sprint risk: low (documentation only, weighted avg 1.0)
- Result: 5/5 tasks done, 209 tests passing
- Detailed file: scrum/sprint/SPR-2026-10.md

### SPR-2026-11

- Status: done
- Focus: B-029 — JSON context fails with YAML date metadata
- PO Priority of items: 2 (high)
- Sprint risk: medium (weighted avg 1.6)
- Result: 5/5 tasks done, 211 tests passing
- Detailed file: scrum/sprint/SPR-2026-11.md

### SPR-2026-12

- Status: done
- Focus: B-031 `mdb diff` PosixPath bugfix and B-030 structured query enhancements
- PO Priority of items: B-031 = 1 (critical), B-030 = 3 (medium)
- Sprint risk: medium (weighted avg 1.89)
- Result: 9/9 tasks done, 216 tests passing
- Detailed file: scrum/sprint/SPR-2026-12.md

### SPR-2026-13

- Status: done
- Focus: B-032 - `mdb metadata` commands for structured YAML metadata
- PO Priority of items: B-032 = 2 (high)
- Sprint risk: medium (weighted avg 2.0)
- Result: 11/11 tasks done, 228 tests passing
- Detailed file: scrum/sprint/SPR-2026-13.md

### SPR-2026-14

- Status: done
- Focus: B-033 - local per-section schema validation in `mdb validate`
- PO Priority of items: B-033 = 2 (high)
- Sprint risk: high (weighted avg 2.33)
- Result: 10/10 tasks done, 235 tests passing; PO accepted after manual test
- Detailed file: scrum/sprint/SPR-2026-14.md

### SPR-2026-15

- Status: done
- Focus: B-035 - file-scoped validation mode for `mdb validate`
- PO Priority of items: B-035 = 2 (high)
- Sprint risk: medium (weighted avg 1.89)
- Result: 9/9 tasks done, 241 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-15.md

### SPR-2026-16

- Status: done
- Focus: B-036 - file-relative schema reference resolution
- PO Priority of items: B-036 = 1 (critical)
- Sprint risk: medium (weighted avg 1.67)
- Result: 6/6 tasks done, 242 tests passing; PO accepted; version bumped to
  0.1.11
- Detailed file: scrum/sprint/SPR-2026-16.md

### SPR-2026-17

- Status: done
- Focus: B-037 - schema-backed project memory normalization
- PO Priority of items: B-037 = 2 (high)
- Sprint risk: medium (weighted avg 2.25)
- Result: 8/8 tasks done, 242 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-17.md

### SPR-2026-18

- Status: done
- Focus: B-038 - file-mode external ref validation false positives
- PO Priority of items: B-038 = 2 (high)
- Sprint risk: medium (weighted avg 2.22)
- Result: 9/9 tasks done, 244 tests passing; PO accepted; version bumped to
  0.1.12
- Detailed file: scrum/sprint/SPR-2026-18.md

### SPR-2026-19

- Status: done
- Focus: B-039 - template-driven workspace initialization
- PO Priority of items: B-039 = 2 (high)
- Sprint risk: low (weighted avg 1.38)
- Result: 8/8 tasks done, 253 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-19.md

### SPR-2026-20

- Status: done
- Focus: B-040 - sequential ID scanner & workflow validation
- PO Priority of items: B-040 = 2 (high)
- Sprint risk: low (weighted avg 1.38)
- Result: 8/8 tasks done, 257 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-20.md

### SPR-2026-21

- Status: done
- Focus: B-034 & B-041 - web-based schemas & templates
- PO Priority of items: B-034 = 2 (high), B-041 = 2 (high)
- Sprint risk: medium
- Result: 8/8 tasks done, 262 tests passing; PO accepted; version bumped to 0.1.13
- Detailed file: scrum/sprint/SPR-2026-21.md

### SPR-2026-22

- Status: done
- Focus: B-042 - Global installation guidance using pipx in documentation
- PO Priority of items: B-042 = 2 (high)
- Sprint risk: low
- Result: 2/2 tasks done, 262 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-22.md

### SPR-2026-23

- Status: done
- Focus: B-043 - Session hijacking and instruction hooks for LLM dev environments
- PO Priority of items: B-043 = 1 (critical)
- Sprint risk: medium
- Result: 5/5 tasks done, 266 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-23.md

### SPR-2026-24

- Status: done
- Focus: B-044 - Manage agent session hooks via CLI command
- PO Priority of items: B-044 = 1 (critical)
- Sprint risk: low
- Result: 5/5 tasks done, 267 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-24.md

### SPR-2026-25

- Status: done
- Focus: B-045 - Implement Kanban, Shape Up, ADR, and Minimal template packages
- PO Priority of items: B-045 = 1 (critical)
- Sprint risk: medium
- Result: 6/6 tasks done, 268 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-25.md

### SPR-2026-26

- Status: done
- Focus: B-046 & B-047 - Template constitutions refinement and interactive init template selection
- PO Priority of items: B-046 = 2 (high), B-047 = 2 (high)
- Sprint risk: medium (weighted avg 1.5)
- Result: 8/8 tasks done, 269 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-26.md

### SPR-2026-27

- Status: done
- Focus: B-048 & B-049 - Minimum template conformity validation and multi-language template selection
- PO Priority of items: B-048 = 2 (high), B-049 = 2 (high)
- Sprint risk: medium (weighted avg 1.4)
- Result: 10/10 tasks done, 274 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-27.md

### SPR-2026-28

- Status: done
- Focus: B-050 - Fix local template packaging inside Python package
- PO Priority of items: B-050 = 1 (critical)
- Sprint risk: low
- Result: 1/1 task done, 274 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-28.md

### SPR-2026-29

- Status: done
- Focus: B-051 - Link instructions/LLM.md in template constitutions
- PO Priority of items: B-051 = 2 (high)
- Sprint risk: low
- Result: 5/5 tasks done, 274 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-29.md

### SPR-2026-30

- Status: done
- Focus: B-052 - Template conformity command and default template constitution cleanup
- PO Priority of items: B-052 = 2 (high)
- Sprint risk: low
- Result: 4/4 tasks done, 278 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-30.md

### SPR-2026-31

- Status: done
- Focus: B-062 - Index directives declared inside unbound Markdown subsections
- PO Priority of items: B-062 = 1 (critical)
- Sprint risk: medium (weighted average 1.6)
- Result: B-062 delivered, 286 tests passing; original 237-section workspace
  validated with 543 edges and no issues; PO accepted
- Detailed file: scrum/sprint/SPR-2026-31.md

### SPR-2026-32

- Status: done
- Focus: Memory Server core - B-063 Git storage service and B-064 semantic
  command service
- PO Priority of items: B-063 = 1 (critical), B-064 = 1 (critical)
- Sprint risk: high (weighted average 2.44)
- Result: 9/9 tasks done, 318 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-32.md

### SPR-2026-33

- Status: done
- Focus: Memory Server process - B-065 HTTP/JSON API, tokens, and SQLite
  projection
- PO Priority of items: B-065 = 1 (critical)
- Sprint risk: high (weighted average 2.38)
- Result: 8/8 tasks done, 358 tests passing; PO accepted. Follow-up: B-075
  (package version)
- Detailed file: scrum/sprint/SPR-2026-33.md

### SPR-2026-34

- Status: done
- Focus: Agents on the Memory Server - B-066 MCP adapter, B-069 import/export,
  B-075 package version
- PO Priority of items: B-066 = 1 (critical), B-069 = 2 (high), B-075 = 3
  (medium)
- Sprint risk: medium (weighted average 2.22)
- Result: 9/9 tasks done, 415 tests passing; DEC-011 recorded; PO accepted
  after review corrections (EXP-008)
- Detailed file: scrum/sprint/SPR-2026-34.md

### SPR-2026-35

- Status: done
- Focus: Several writers and a remote Git repository for the memory - B-077
  write queue and safe retries, B-079 metadata formatting, B-076 remote Git
  repository
- PO Priority of items: B-077, B-079, and B-076 = 1 (critical)
- Sprint risk: medium (weighted average 2.0)
- Result: 10/10 tasks done, 524 tests passing; DEC-013 approved; PO accepted
- Detailed file: scrum/sprint/SPR-2026-35.md

### SPR-2026-36

- Status: done
- Focus: Read-only memory copy downloaded on demand - B-078
- PO Priority of items: B-078 = 1 (critical)
- Sprint risk: medium (weighted average 1.83)
- Result: 6/6 tasks done, 557 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-36.md

### SPR-2026-37

- Status: done
- Focus: Fast validation of server writes - B-073
- PO Priority of items: B-073 = 1 (critical)
- Sprint risk: medium (weighted average 1.5)
- Result: 6/6 tasks done, 577 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-37.md

### SPR-2026-38

- Status: done
- Focus: Create artifacts in memories with a constitution - B-081
- PO Priority of items: B-081 = 1 (critical)
- Sprint risk: low (weighted average 1.33)
- Result: 3/3 tasks done, 604 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-38.md

### SPR-2026-39

- Status: done
- Focus: `mdb` connected to a Memory Server, main reads - B-067 (first of two sprints)
- PO Priority of items: B-067 = 1 (critical)
- Sprint risk: medium (weighted average 2.17)
- Result: 6/6 tasks done, 677 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-39.md

### SPR-2026-40

- Status: done
- Focus: Remaining reads and version 1.2.0 - B-067 (second of two sprints)
- PO Priority of items: B-067 = 1 (critical)
- Sprint risk: medium (weighted average 2.0)
- Result: 7/7 tasks done, 696 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-40.md

### SPR-2026-41

- Status: done
- Focus: OAuth sign-in for the Memory Server - B-083
- PO Priority of items: B-083 = 1 (critical)
- Sprint risk: medium (weighted average 2.0)
- Result: 7/7 tasks done, 791 tests passing; PO accepted with one caveat
- Detailed file: scrum/sprint/SPR-2026-41.md

### SPR-2026-42

- Status: done
- Focus: Read-only dashboard for people, with an adapter for each template - B-070
- PO Priority of items: B-070 = 1 (critical)
- Sprint risk: medium (weighted average 2.29)
- Result: 7/7 tasks done, 1,024 tests passing; PO accepted and waived the trial with people
- Detailed file: scrum/sprint/SPR-2026-42.md

### SPR-2026-43

- Status: done
- Focus: A project starts with a conversation - B-084 and B-089
- PO Priority of items: B-084 = 1, B-089 = 1
- Sprint risk: medium (weighted average 2.1)
- Detailed file: scrum/sprint/SPR-2026-43.md

### SPR-2026-44

- Status: done
- Focus: See the whole project - B-094, B-095, and B-096
- PO Priority of items: B-094 = 1, B-095 = 1, B-096 = 1
- Sprint risk: medium (weighted average 2.3)
- Result: 6/6 tasks done, 1,342 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-44.md

### SPR-2026-45

- Status: done
- Focus: The laws of a project - B-099
- PO Priority of items: B-099 = 1
- Sprint risk: medium (weighted average 2.25)
- Result: 8/8 tasks done, 1,560 tests passing; PO accepted
- Detailed file: scrum/sprint/SPR-2026-45.md

### SPR-2027-01-001

- Status: done
- Focus: Backup of a Memory Server - B-097
- PO Priority of items: B-097 = 1 (critical)
- Sprint risk: medium (weighted average 2.17)
- Result: 6/6 tasks done, 1,659 tests; PO accepted; version 1.8.0
- Detailed file: scrum/sprint/SPR-2027-01-001.md

### SPR-2027-01-002

- Status: doing
- Focus: The memory of MdBind on the Memory Server - B-098
- PO Priority of items: B-098 = 1 (critical)
- Sprint risk: high (weighted average 2.33)
- Detailed file: scrum/sprint/SPR-2027-01-002.md
