---
type: concept
id: concepts-design
title: The design in short
description: What the words of the verifier's design mean, with the section of the architecture that explains each one. Planned, not built.
tags: [design, packs, suites, rules, findings]
provenance:
  source: synthesis
links:
  - rel: relates-to
    to: workflows-roadmap-and-probe
    note: The roadmap is the plan for building the design.
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:38:01.085Z
sources:
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
generated: { by: "claude-code", at: "2026-12-22T12:38:01.085Z" }
---

# The design in short

None of this is on the main branch yet. [The architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md) is the design. This page says what its words mean, and which section to read.

## The words

| Word | What it means | Section |
| --- | --- | --- |
| Pack | A check that is packaged to run only when a suite names it. No check is built in, not even the one for licences | [2](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#2-principles) |
| Suite | Several checks combined. It is a check too, so suites nest. A project lists its suites in `verifier.toml`, one for each event, such as a tool call or a merge. To switch a pack on, name it there: `[suite.pre-merge]` with `all = ["licences", "secrets"]` | [5.8](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#58-composition) |
| Profile | A team's own rules, kept outside this repository | [1](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#1-what-it-is-for) |
| Kind | What sort of thing a message, or a part of one, is | [3](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#3-the-layers) |
| Rule | What a kind must, may or must not contain or do. It names where it comes from, and carries examples that are its tests | [3](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#3-the-layers) and [5.2](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#52-rules-and-where-they-come-from) |
| Level | How strict a rule is: `shadow` only logs, `warn` tells the agent, `ask` makes the agent confirm first, and `enforce` denies the action. A new rule starts in `shadow` | [5.2](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#52-rules-and-where-they-come-from) |
| Finding | What a check reports: the rule, what was read, why it holds, the likeliest cause and the fix | [5.1](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#51-the-data-model) |
| Decision | What an agent's hook gets back: allow, warn, ask or deny | [5.1](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#51-the-data-model) |
| Witness | A link to the file, log, query result or page that holds a figure which an agent reported | [5.4](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#54-witnesses) |
| Layer | One of nine parts of the design. Each uses only the layers below it | [3](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#3-the-layers) |
| Surface | A way in: the command line, an agent's hooks, git hooks and CI, or the library | [6](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#6-the-surfaces) |
| Harness | The program that runs an agent, such as Claude Code. Any harness can reach the verifier through one protocol, in JSON | [6](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#6-the-surfaces) |

## What shapes most decisions

[The principles](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#2-principles) do. Read them before you question a choice. Four of them explain most of the design:

- nothing runs unless a configuration asks for it;
- the core does no input or output;
- the usual path uses no language model and no network;
- an error in the verifier never blocks the agent.

## When it is built

[The roadmap](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md#31-the-order-of-the-work) has the order of the work. [The roadmap and its probe](../workflows/roadmap-and-probe.md) says how to pick up a part of it.
