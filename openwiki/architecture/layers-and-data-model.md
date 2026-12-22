---
type: Architecture
id: layers-and-data-model
title: Layers and data model
description: The nine layers of the design, the one rule of dependency between them, and the records that pass through. Planned, not built.
tags: [architecture, layers, data-model]
provenance:
  source: synthesis
links:
  - rel: references
    to: packs-and-suites
  - rel: references
    to: rules-and-findings
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# Layers and data model

This page describes the plan. The full design is in [the architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md), sections 3 to 5.

## How an input becomes a decision

```mermaid
flowchart LR
  A[Input] --> B[Reading]
  B --> C[Kinds and types]
  C --> D[Choosing what runs]
  D --> E[Rules and state]
  E --> F[Explaining]
  F --> G[Decision]
```

## The layers

From the outside in:

| Layer | Its job |
| --- | --- |
| Surfaces | The ways in, such as the command line, hooks and the library. See [surfaces and speed](surfaces-and-speed.md) |
| Learning | Each rule's rate of false alarms, from users' corrections |
| Explaining | Why a finding holds, its likeliest cause and the fix |
| Choosing | Which checks run for this input |
| State | What lasts across messages and tool calls, such as instructions and tests run |
| Rules | What each kind must, may and must not contain or do. See [rules and findings](../concepts/rules-and-findings.md) |
| Types | The fields that each kind must have |
| Kinds | What sort of thing each part of a message is, declared or worked out |
| Reading | Messages, tool calls, diffs and records, turned into one model |

[Packs](../concepts/packs-and-suites.md) sit outside the core and use its public interfaces only.

**The rule of dependency:** a layer uses only the layers below it. A test is to read every module's imports and fail on a breach.

## The core does no input or output

Opening files, running git and calling the hosting service happen outside the core, at its edge. The layer called Reading only turns what it is given into one model. So the core can be tested alone, and [ported to Mojo](surfaces-and-speed.md#the-mojo-port) alone. Results are to be repeatable too: the same input and rules give the same findings, in the same order, on every machine.

## The records

| Record | What it holds |
| --- | --- |
| Input | Where it came from, its text or data, its time and its session |
| Item | One part of a message, with its kind |
| ToolCall | The tool, its arguments, its pipes and the paths it writes |
| Rule | What applies to which kinds, at what level and cost, and where it comes from |
| Finding | What was wrong, why, and the fix |
| Decision | Allow, warn, ask or deny |
| State | What a session remembers, kept as lines of JSON |
