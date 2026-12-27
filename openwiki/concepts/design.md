---
type: concept
id: concepts-design
title: The design in short
description: What the words of the verifier's design mean, which of them the code has today, and which section of the architecture explains each one.
tags: [design, packs, suites, rules, findings]
links:
  - rel: relates-to
    to: processes-roadmap-and-probe
    note: The roadmap is the plan for building the design.
verified:
  - by: openwiki/0.11.0
    at: 2026-12-27T18:37:08.632Z
sources:
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-c100f9ad337946bf23753331
    resource: repo://docs/PACKS.md
  - id: openwiki-source-eb7ce360a58ffe4cced33e72
    resource: repo://docs/PROTOCOL.md
  - id: openwiki-source-461190cf31da47d325ce80bb
    resource: repo://src/agent_verifier/check.py
  - id: openwiki-source-166c0c6fda4d3d72d7054613
    resource: repo://src/agent_verifier/cli.py
  - id: openwiki-source-3c04fd321ce99cf048b700ef
    resource: repo://src/agent_verifier/compose.py
  - id: openwiki-source-7508933af98b2b65274cda5c
    resource: repo://src/agent_verifier/model.py
  - id: openwiki-source-d5c6576593ec5a43db7899ac
    resource: repo://src/agent_verifier/output.py
  - id: openwiki-source-1e1bcb770100115f4fd8f4d7
    resource: repo://src/agent_verifier/protocol.py
  - id: openwiki-source-6a5cb87a525ecb4a66a5b357
    resource: repo://src/agent_verifier/serve.py
  - id: openwiki-source-a691d7f599a83ed4d6313a85
    resource: repo://tests/test_layers.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T17:26:53.046Z" }
---

# The design in short

[The architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md) is the design. This page says what its words mean, and which section to read. Only a first part of it is built: [the core and its command](../components/core.md), and [the packs](../components/packs.md). The third column says what the code has of each word.

## The words

| Word | What it means in the design | In the code today | Section |
| --- | --- | --- | --- |
| Pack | One check or several, packaged to run only when a suite names them. No check is built in, not even the one for licences | Yes. [The packs here](../components/packs.md) are in `packs/` | [2](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#2-principles) |
| Suite | Several checks combined. It is a check too, so suites nest. A project lists its suites in `verifier.toml`, one for each event, such as a tool call or a merge | Yes, and a check can read tool calls. Of the packs here, only `disclosure` does | [5.8](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#58-composition) |
| Profile | A team's own rules, kept outside this repository | Not as such, and the first one is planned. But a team can already keep its rules in [a pack of its own](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#2-write-a-pack), outside this repository | [1](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#1-what-it-is-for) |
| Kind | What sort of thing a message, or a part of one, is | Only in part. The core can cut a message into items and read the kind that each declares, but no run does so yet. The `kind` of a part in the code is something simpler, such as a file, a branch or a value that goes into a tool | [3](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#3-the-layers) |
| Rule | What a kind must, may or must not contain or do. It names where it comes from, and carries examples that are its tests | Only as a check written in Python, with its fixtures. A pack can also declare types, which say what an item of a kind must hold, but no run looks at them yet. The language for rules is planned | [3](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#3-the-layers) and [5.2](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#52-rules-and-where-they-come-from) |
| Level | How strict a rule is: `shadow` only logs, `warn` tells the agent, at `ask` a person must agree, and `enforce` denies the action. A new rule starts in `shadow` | Yes. It decides whether a run fails (at `enforce`, or from a lower level on with `--fail-on`), whether a `gate` goes on (not after a finding at `enforce`), whether the text shows the finding (not at `shadow`), and what `verify decide` and `verify serve` answer. A check that names no level is at `warn`. Asking the person is left to the program that gets the decision | [5.2](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#52-rules-and-where-they-come-from) |
| Finding | What a check reports: the rule, what was read, why it holds, the likeliest cause and the fix | Yes, but without the cause, and with the place instead of what was read. One that can be [older than the change](../components/core.md#suites-in-a-normal-form) also holds the text that it is about | [5.1](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#51-the-data-model) |
| Decision | What an agent's hook gets back: allow, warn, ask or deny | Yes, as the answer of `verify decide` and `verify serve`. The gravest finding decides. There is no decision if the event or the configuration cannot be used, if no suite or no check is there for the event, if there is no text to look at, if `verify serve` runs out of time, or if a check could not finish and no finding is at `ask` or `enforce`. An `allow` can also mean that nobody looked: if guards kept every check from the step, `ran` in the answer is 0 | [5.1](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#51-the-data-model) |
| Witness | A link to the file, log, query result or page that holds a figure which an agent reported | No | [5.4](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#54-witnesses) |
| Layer | One of nine parts of the design. Each uses only the layers below it | Not these nine. The core's modules have [layers of their own](../components/core.md) | [3](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#3-the-layers) |
| Surface | A way in: the command line, an agent's hooks, git hooks and CI, or the library | A part of the command line. Git hooks, CI and a harness can call it. `surface` in the code means what is checked: a change, a push, the commits of a push or of a clone, a message or a tool call | [6](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#6-the-surfaces) |
| Harness | The program that runs an agent, such as Claude Code. Any harness can reach the verifier through one protocol, in JSON | [The protocol](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PROTOCOL.md) works. No harness has an adapter for it yet | [6](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#6-the-surfaces) |

## What shapes most decisions

[The principles](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#2-principles) do. Read them before you question a choice. Four of them explain most of the design:

- nothing runs unless a configuration asks for it;
- the core does no input or output;
- the usual path uses no language model and no network;
- an error in the verifier never blocks the agent, but it is never a pass for a merge or a push either.

## When the rest is built

[The roadmap](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md#31-the-order-of-the-work) has the order of the work. [The roadmap and its probe](../processes/roadmap-and-probe.md) says how to pick up a part of it.
