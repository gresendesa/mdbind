# CONSTITUTION - MdBind

```yaml
section: constitution
record_type: constitution
status: active
owner: gresendesa
last_updated: "2027-01-01"
```

Version: 1.3
Status: Active
Owner: gresendesa
Official language: English

## 0. Official Language

The official language of this project is **English**.

All documentation, specification, code comments, commit messages, and records of the memory
must be written in English. The only exceptions are:
- Conversations with the PO (owner), which may occur in any language.
- Legacy content predating this constitution version, which will be migrated progressively.

## 1. Purpose

Build a CLI tool as specified in specification.md.

## 2. Non-Negotiable Rules

1. No delivery is complete without documented manual testing.
2. No delivery is complete without a regression checklist executed.
3. Automated tests are mandatory in the development process.
4. Sprint commits only occur after explicit PO acceptance.
5. Technical closure must follow one commit per sprint per repository involved.
   Rules 4 and 5 are about the code. In the memory, each write is a commit of the server.
6. Every new `mdb` command must be added to `docs/cli-map/cli-map.yaml`, and the
   image regenerated from it, in the same change.

## 3. Strategic Priority

Current priority order:
1. Implementation and documentation

## 4. Branch and Change Policy

Branch model:
- Simplified Git Flow.

Change approval:
- Only the owner approves changes to the constitution and memory guidelines.

Accepted release risk:
- Medium (post-release adjustments are accepted when necessary).

## 4.1 Naming Convention

Official ID standards:

1. Backlog items
- Format: B-YYYY-MM-NNN
- Example: B-2027-01-001

2. Sprints
- Format: SPR-YYYY-MM-NNN
- Example: SPR-2027-01-001

3. Sprint internal tasks
- Format: TXX, cited with the ID of its sprint
- Example: T03 of SPR-2027-01-001

Rules:
- The numbers of items and sprints restart each month (DEC-024).
- These formats are for records created from January 2027. The previous ones were B-XXX, SPR-YYYY-NN,
  and S{N}-TXX, and the records that have them keep them.
- IDs cannot be reused.
- Discontinued IDs must be marked as obsolete.
- Any new item must have an ID before entering doing.

## 5. Definition of Done (DoD)

To mark any item as done, the following is mandatory:
1. Documented manual test.
2. Regression checklist executed.
3. Records updated in the project memory (section 6).
4. Manual validation executed on rebuilt/reinstantiated containers at sprint close.
5. Final commit only after explicit PO acceptance with system running.
6. Automated tests in `tests/` executed successfully (no failures).

## 5.2 Sprint Closure Gate (mandatory)

At sprint closure, the following is mandatory:
1. Rebuild local images with a stable tag (do not create an image per sprint).
2. Tear down previous instance and bring up new instance for validation.
3. Obtain explicit PO acceptance in a running environment.
4. Execute one commit per sprint per code repository involved in the scope.

## 5.1 Sprint Planning (mandatory)

Every sprint must go through a formal planning session, conducted by the agent with owner participation.

Planning requirements:
1. Ask the PO for the priority of eligible backlog items.
2. Record/update the PO Priority field in the backlog.
3. Select backlog items for the sprint respecting PO priority.
4. Break items into technical tasks.
5. Calculate risk per task and aggregate sprint risk.
6. Define execution order.
7. Record anticipated blockers and mitigations.

PO Priority scale:
- 1 = critical
- 2 = high
- 3 = medium
- 4 = low

Rule:
- No item enters a sprint without a defined PO Priority.

Task risk scale:
- low = 1
- medium = 2
- high = 3

Sprint risk calculation:
- Simple weighted average of selected task risks.
- Final classification:
  - <= 1.4: low
  - > 1.4 and <= 2.3: medium
  - > 2.3: high

## 6. Agent Memory Management

The operational memory of the project is the project `mdbind` of the Memory Server, in a private repository of its own. A
copy in the code repository, while one exists, is not the memory. The paths below are from the root of the memory.

0. Access
- The Memory Server is the only writer. People and agents read and change the memory through it, with `mdb` or MCP.
- A downloaded or exported copy is only for reading. A change in a copy is not a change of the memory.
- If the server is not available, the work that needs the memory waits. Nobody writes the records in another place.
- The address of the server, credentials, and private data do not enter the public code repository.
- `.mdb/memory.yaml`, in the memory, defines the types of record, their folders, and the format of their IDs. The server
  gives the ID of each new item and sprint.
- Every file that is not an item or a sprint must be reachable by links from this constitution.

1. backlog.md
- Must act as a synthetic backlog consolidator.
- Must contain only ID, title, status, PO priority, risk, and pointer to the detailed file.
- Whoever changes an item also updates its line here.

[@ref: backlog consolidator](backlog.md#project-backlog)

2. backlog/<ID of the item>.md
- Each backlog item must have its own file under backlog/.
- The detailed file must contain scope, acceptance criteria, dependencies, owner, and update history.

3. sprint.md
- Must act as a synthetic sprint consolidator.
- Must contain only summary status, focus, risk, and pointer to the detailed file.
- Whoever changes a sprint also updates its summary here.

[@ref: sprint consolidator](sprint.md#project-sprints)

4. sprint/<ID of the sprint>.md
- Each sprint must have its own file under sprint/.
- The detailed file must contain planning, tasks, risk, execution, blockers, and closure.

5. architecture.md, memory-server.md, and living-memory-platform.md
- architecture.md must record the changes of components, contracts, and flows.
- memory-server.md describes the Memory Server. living-memory-platform.md is the plan that it replaced, kept as history.

[@ref: architecture log](architecture.md#project-architecture)
[@ref: Memory Server](memory-server.md#memory-server)
[@ref: replaced plan](living-memory-platform.md#living-memory-platform)

6. experience.md
- Must be updated at every relevant retrospective or incident.
- Must record problem, root cause, corrective action, and prevention.

[@ref: experience log](experience.md#project-experience)

7. decisions.md
- Must maintain a history of decisions about memory architecture and process governance.
- Each decision must record context, choice, impact, and date.

[@ref: decision log](decisions.md#project-decisions)

8. History
- History must not be deleted.
- Old content must be marked as obsolete, with date and reason.

## 7. Record Standard

Every record of the memory must include:
- status
- owner
- creation date
- last updated date

Default statuses:
- todo
- doing
- blocked
- done
- obsolete

## 8. Validity and Changes

Version 1.3 takes effect when the memory is imported to the Memory Server (B-098). Until then, version 1.2 is valid, and the
memory is the folder scrum/ of the code repository.
Any change requires explicit owner approval.
