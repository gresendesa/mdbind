# Backlog - Consolidator

```yaml
section: project-backlog
record_type: backlog-consolidator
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

This file is a synthetic consolidator of backlog items.

Full details for each item are in dedicated files under scrum/backlog/.

## Convention

- Backlog item: B-XXX
- Detailed file: scrum/backlog/B-XXX.md

## Summary

### Completed

| ID    | Title                                        | Sprint      |
|-------|----------------------------------------------|-------------|
| B-001 | Project setup and data models                | SPR-2026-01 |
| B-002 | Markdown parser and section discovery        | SPR-2026-01 |
| B-003 | Directive tokenization (@ref, @include)      | SPR-2026-01 |
| B-004 | Repository indexing and graph                | SPR-2026-01 |
| B-005 | CLI - mdgraph get command                    | SPR-2026-01 |
| B-006 | CLI - mdgraph tree command                   | SPR-2026-01 |
| B-007 | CLI - mdgraph compose command                | SPR-2026-01 |
| B-008 | Cycle detection and resolution               | SPR-2026-01 |
| B-009 | Persistent index cache                       | SPR-2026-01 |
| B-010 | README and examples directory                | SPR-2026-01 |
| B-011 | Directive syntax renderable as MD link       | SPR-2026-02 |
| B-012 | Configurable depth in tree command           | SPR-2026-03 |
| B-013 | YAML syntax for section metadata block       | SPR-2026-04 |
| B-014 | Translate docs + expand specification.md §1–§11 | SPR-2026-05 (partial) |
| B-015 | mdgraph validate                             | SPR-2026-05 |
| B-025 | --json flag for get and tree                 | SPR-2026-05 |
| B-016 | mdb context                                  | SPR-2026-06 |
| B-017 | mdb backlinks                                | SPR-2026-06 |
| B-018 | mdb search                                   | SPR-2026-06 |
| B-019 | mdb impact                                   | SPR-2026-06 |
| B-020 | mdb neighbors                                | SPR-2026-07 |
| B-021 | mdb explain                                  | SPR-2026-07 |
| B-022 | mdb diff                                     | SPR-2026-07 |
| B-023 | mdb query                                    | SPR-2026-07 |
| B-024 | mdb context-compose                          | SPR-2026-07 |
| B-026 | Rename project to MdBind, CLI command to mdb | SPR-2026-09 |
| B-027 | README.md ideal for GitHub homepage          | SPR-2026-10 |
| B-029 | JSON context fails with YAML date metadata   | SPR-2026-11 |
| B-031 | `mdb diff` fails on historical Markdown parsing with PosixPath file_path | SPR-2026-12 |
| B-030 | Structured query pseudo-fields and regex predicates | SPR-2026-12 |
| B-032 | `mdb metadata` commands for structured YAML metadata | SPR-2026-13 |
| B-033 | Local schema validation for structured section metadata | SPR-2026-14 |
| B-035 | File-scoped validation mode for `mdb validate` | SPR-2026-15 |
| B-036 | File-relative schema reference resolution | SPR-2026-16 |
| B-037 | Schema-backed project memory normalization | SPR-2026-17 |
| B-038 | `mdb validate --file` reports valid external refs as broken | SPR-2026-18 |
| B-039 | Template-driven workspace initialization (mdb init & mdb pack) | SPR-2026-19 |
| B-040 | Sequential ID Scanner & Workflow Validation (Features 2 & 3) | SPR-2026-20 |
| B-034 | Web URI schema references for section metadata | SPR-2026-21 |
| B-041 | Web-based template packages (fetching template ZIPs from web URIs with checksum verification) | SPR-2026-21 |
| B-042 | Global installation guidance using pipx in documentation | SPR-2026-22 |
| B-043 | Session hijacking and instruction hooks for LLM dev environments | SPR-2026-23 |
| B-044 | Manage agent session hooks via CLI command       | SPR-2026-24 |
| B-045 | Implement Kanban, Shape Up, ADR, and Minimal template packages | SPR-2026-25 |
| B-046 | Aperfeiçoar o CONSTITUTION.md de cada template com includes e refs | SPR-2026-26 |
| B-047 | Interactive template selection in mdb init when template is omitted | SPR-2026-26 |
| B-048 | Verification of minimum template conformity         | SPR-2026-27 |
| B-049 | Support language selection in mdb init              | SPR-2026-27 |
| B-050 | Fix local template packaging inside Python package  | SPR-2026-28 |
| B-051 | Link instructions/LLM.md in template constitutions  | SPR-2026-29 |
| B-052 | Template conformity command and default template constitution cleanup | SPR-2026-30 |
| B-053 | Bootstrap the dual-repository MVP architecture | Outside sprint |
| B-062 | Index directives declared inside unbound Markdown subsections | SPR-2026-31 |
| B-063 | Server-side Git storage service | SPR-2026-32 |
| B-064 | Semantic command service, concurrency, and ID allocation | SPR-2026-32 |

### Active candidates

| ID    | Title                                               | PO Priority | Risk       | Status | Detailed File |
|-------|-----------------------------------------------------|-------------|------------|--------|---------------|
| B-065 | Server process, HTTP/JSON API, and tokens | 1 | 3 (high) | done | [B-065](backlog/B-065.md) |
| B-066 | MCP adapter | 1 | 2 (medium) | done | [B-066](backlog/B-066.md) |
| B-067 | `mdb` client mode: connection and reads | 1 | 3 (high) | done | [B-067](backlog/B-067.md) |
| B-068 | Code and memory version synchronization | 2 | 3 (high) | todo | [B-068](backlog/B-068.md) |
| B-069 | Import and export of existing memories | 2 | 2 (medium) | done | [B-069](backlog/B-069.md) |
| B-070 | Progress dashboard for people, read-only | 1 | 3 (high) | done | [B-070](backlog/B-070.md) |
| B-071 | Short summaries, generated from the records | 2 | 2 (medium) | todo | [B-071](backlog/B-071.md) |
| B-072 | End-to-end multi-writer acceptance scenario | 1 | 2 (medium) | todo | [B-072](backlog/B-072.md) |
| B-073 | Incremental validation for server writes | 1 | 2 (medium) | done | [B-073](backlog/B-073.md) |
| B-074 | Clean up legacy validation errors in project memory | 3 | 1 (low) | todo | [B-074](backlog/B-074.md) |
| B-075 | Single source for the package version | 3 | 1 (low) | done | [B-075](backlog/B-075.md) |
| B-076 | Remote Git repository for the memory | 1 | 3 (high) | done | [B-076](backlog/B-076.md) |
| B-077 | Per-project write queue and safe retries | 1 | 2 (medium) | done | [B-077](backlog/B-077.md) |
| B-078 | Read-only memory copy on demand | 1 | 2 (medium) | done | [B-078](backlog/B-078.md) |
| B-079 | Preserve metadata formatting on server writes | 1 | 2 (medium) | done | [B-079](backlog/B-079.md) |
| B-080 | `mdb` 2.0: writes through the server | 1 | 3 (high) | todo | [B-080](backlog/B-080.md) |
| B-081 | Create artifacts in memories with a constitution | 1 | 1 (low) | done | [B-081](backlog/B-081.md) |
| B-082 | Several named Memory Servers in one repository | 3 | 2 (medium) | todo | [B-082](backlog/B-082.md) |
| B-083 | OAuth sign-in for the Memory Server | 1 | 3 (high) | done | [B-083](backlog/B-083.md) |
| B-084 | Create projects from a template through MCP | 1 | 2 (medium) | done | [B-084](backlog/B-084.md) |
| B-085 | Read-only copy of the memory with `mdb snapshot` | 2 | 1 (low) | todo | [B-085](backlog/B-085.md) |
| B-086 | Agents edit every part of a memory | 1 | 3 (high) | done | [B-086](backlog/B-086.md) |
| B-087 | Dashboard adapters for the other templates, and guide for authors | 2 | 2 (medium) | todo | [B-087](backlog/B-087.md) |
| B-088 | Constitution in the form of a legal text | 4 | 2 (medium) | todo | [B-088](backlog/B-088.md) |
| B-089 | IDs with year and month | 1 | 1 (low) | done | [B-089](backlog/B-089.md) |
| B-090 | Analysis of the constitution from the practice | 3 | 2 (medium) | todo | [B-090](backlog/B-090.md) |
| B-091 | Bring many existing memories to a central server | 1 (proposed) | 3 (high) | todo | [B-091](backlog/B-091.md) |
| B-092 | Many projects: folders, search, and pages | 1 (proposed) | 2 (medium) | todo | [B-092](backlog/B-092.md) |
| B-093 | Tell the server where to push a project, and when | 1 (proposed) | 3 (high) | todo | [B-093](backlog/B-093.md) |
| B-094 | Dashboard: what points to each record | 1 | 2 (medium) | done | [B-094](backlog/B-094.md) |
| B-095 | Dashboard: map of the files | 1 | 3 (high) | done | [B-095](backlog/B-095.md) |
| B-096 | Dashboard: overview of the project, and what is finished | 1 | 2 (medium) | done | [B-096](backlog/B-096.md) |
| B-097 | Backup routine of a Memory Server | 1 | 2 (medium) | done | [B-097](backlog/B-097.md) |
| B-098 | Move the memory of MdBind out of the code repository | 1 | 3 (high) | doing | [B-098](backlog/B-098.md) |
| B-099 | Complementary laws and official language of a project | 1 | 3 (high) | done | [B-099](backlog/B-099.md) |

### Obsolete

| ID    | Title                                               | PO Priority                  | Risk      | Reason |
|-------|-----------------------------------------------------|------------------------------|-----------|--------|
| B-028 | Translate CLI help strings to English               | not applicable               | 1 (low)   | PO decision during SPR-2026-11 planning |
| B-054 | Implement the internal Git repository service | 1 (before replacement) | 3 (high) | Superseded by DEC-007 (remote Memory Server direction) |
| B-055 | Implement branch descriptors and permanent memory IDs | 1 (before replacement) | 3 (high) | Superseded by DEC-007 (remote Memory Server direction) |
| B-056 | Implement qualified cross-branch identity and reads | 1 (before replacement) | 3 (high) | Superseded by DEC-007 (remote Memory Server direction) |
| B-057 | Implement the MdBind-native living work contract | 1 (before replacement) | 2 (medium) | Superseded by DEC-007 (remote Memory Server direction) |
| B-058 | Implement the rebuildable SQLite projection | 1 (before replacement) | 3 (high) | Superseded by DEC-007 (remote Memory Server direction) |
| B-059 | Implement the semantic command service and JSON CLI | 1 (before replacement) | 3 (high) | Superseded by DEC-007 (remote Memory Server direction) |
| B-060 | Adapt the local web Kanban and artifact browser | 2 (before replacement) | 3 (high) | Superseded by DEC-007 (remote Memory Server direction) |
| B-061 | Validate the end-to-end agent and recovery scenario | 1 (before replacement) | 2 (medium) | Superseded by DEC-007 (remote Memory Server direction) |

## Template for new items
