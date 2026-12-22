---
type: Concept
id: rules-and-findings
title: Rules and findings
description: How a rule is written, tested and raised in strictness, and what a finding and a decision contain. Planned, not built.
tags: [rules, findings, levels, evidence]
provenance:
  source: synthesis
links:
  - rel: depends-on
    to: layers-and-data-model
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# Rules and findings

This page describes the plan. None of it is built yet. How checks are packaged and switched on is in [packs and suites](packs-and-suites.md).

## A rule

Rules live in TOML files, one for each area. An unknown key is an error. Each rule:

- says what is obligatory, permitted or forbidden, and for which kinds of input;
- names where it comes from, such as the file and line of the guidance it enforces;
- carries examples that must pass (`ok:`) and must fail (`bad:`), which are its tests.

## Levels

| Level | What happens on a breach |
| --- | --- |
| `shadow` | It is only logged |
| `warn` | The agent is told |
| `ask` | The agent must confirm |
| `enforce` | The action is denied |

A new rule starts in `shadow`. It rises only while its rate of false alarms stays under a set bound, and falls when it does not. Users' corrections feed that rate.

## A finding and a decision

A **finding** names its rule and level, the part that was read, why the finding holds, the likeliest cause, the fix and how sure the verifier is. A **decision** is what an agent's hook gets back: allow, warn, ask or deny. The records are listed in [layers and data model](../architecture/layers-and-data-model.md).

## Figures need a witness

A figure that an agent reports carries a **witness**: a link to the file, log, query result or page that holds it. The verifier opens the witness and looks for the figure. This is the only check that uses the network, and it never runs while a tool call waits.

## When the verifier itself fails

An internal error never blocks the agent. It is logged. After three in one session, the verifier stands down for that session and says so. The design does not say yet how a merge gate would learn of this. A pipeline that needs a pass should not read silence as one.
