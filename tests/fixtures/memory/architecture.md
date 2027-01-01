# Architecture

```yaml
section: project-architecture
schema: schema/architecture-log.schema.json
record_type: architecture-log
status: active
owner: lia
created: "2026-06-01"
last_updated: "2026-11-30"
```

[@ref: decisions](decisions.md#project-decisions)
[@ref: Lending Server](lending-server.md#lending-server)

## Parts

- Counter: the screen of the volunteer.
- Shelf: where each tool is.

```json
{"tool": "drill", "loans": [{"member": 7, "days": 3}]}
```

```text
counter -> server -> shelf
```
