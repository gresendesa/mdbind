# Lending Server

```yaml
section: lending-server
status: active
tags: [api, server]
```

[@include: commands](#lending-server-commands)
[@include: rules](#lending-server-rules)
[@ref: architecture](architecture.md#project-architecture)

## Commands

```yaml
section: lending-server-commands
title: Commands of the server
tag: api
```

[@ref: client](backlog/B-067.md#B-067)

`lend out`, `lend back`, and `lend find`.

### Examples

```
lend find "saw"
```

## Rules

```yaml
section: lending-server-rules
title: Rules of the server
```

[@ref: commands](#lending-server-commands)

1. One tool has one borrower.
2. A tool in repair stays in the library.

An example of a link, which is not one: `[@ref: x](y.md#z)`.
