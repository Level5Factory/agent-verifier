---
type: guide
id: quickstart
title: Quickstart
description: What agent-verifier is, what exists today, and which page or file to open for each task.
tags: [quickstart, overview]
links:
  - rel: references
    to: concepts-design
  - rel: references
    to: components-core
  - rel: references
    to: components-inputs
  - rel: references
    to: components-packs
verified:
  - by: openwiki/0.11.0
    at: 2026-12-27T11:09:26.836Z
sources:
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-c100f9ad337946bf23753331
    resource: repo://docs/PACKS.md
  - id: openwiki-source-8cd5c62d14fd22cf07af9d15
    resource: repo://docs/roadmap/check_roadmap.py
  - id: openwiki-source-8f2f2b694d3e56097352152e
    resource: repo://docs/roadmap/test_check_roadmap.py
  - id: openwiki-source-1d54faedcecae6d13c524fe6
    resource: repo://docs/SURVEY.md
  - id: openwiki-source-95d2d09b1c1cd8494194e779
    resource: repo://packs/disclosure/agent_verifier_disclosure/__init__.py
  - id: openwiki-source-23775c3de52f3ab95a13cb8b
    resource: repo://README.md
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T17:26:53.046Z" }
---

# Quickstart

agent-verifier checks what an AI agent says and does against rules that a project chooses, and whether the agent's work meets its purpose. It is for any agent and any project.

## What exists today

It is an early version. The main branch holds:

- the core, and the command `verify` that runs it. It checks files, changes, pushes and the commits in them, messages and an agent's tool calls. No harness has an adapter for it yet, so whoever runs the agent has to ask it;
- the [packs](components/packs.md) of checks: for licences, for terms that a team keeps to itself and for keys, for the proof that somebody has read what goes out, for how many tests ran and were skipped, for pushes, for plans, for the guidance of agents, for recorded numbers, and for an agent life cycle written as YAML with the record of a project that adopts it. None runs until a project switches it on, and only the one for terms and keys reads tool calls;
- a guide and a template for writing a pack, and benchmarks that hold the core and the packs to bounds on their time;
- the architecture and the roadmap, in `docs/`. Most of what they describe is still planned. A survey of comparable tools, standards and harnesses is there too;
- a probe that checks the roadmap;
- the workflows that check, review and merge pull requests.

## Where to go for a task

| Task | Start here |
| --- | --- |
| Try the command | [The README](https://github.com/Level5Factory/agent-verifier/blob/main/README.md#try-it) |
| Use a pack, or write one | [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md) |
| Call the command from a hook or a script, or keep down what an agent reads of it | [The guide on cost](https://github.com/Level5Factory/agent-verifier/blob/main/docs/COST.md) |
| Have each step of an agent judged | [The harness protocol](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PROTOCOL.md) |
| Change the core | [The core and its command](components/core.md) |
| Change a pack here, or add one | [The packs and their benchmarks](components/packs.md) |
| Find out why a run looked at something, or did not | [What a run reads](components/inputs.md) |
| Learn the ideas and the words of the design | [The design in short](concepts/design.md) |
| Question or change the design | [The architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md) |
| See what comparable tools do, and where a harness can call a check | [The survey](https://github.com/Level5Factory/agent-verifier/blob/main/docs/SURVEY.md) |
| Pick up a work package, or change the roadmap | [The roadmap and its probe](processes/roadmap-and-probe.md) |
| Open a pull request | [Checks and merging](processes/checks-and-merging.md) |
| See the repository for packs that are kept outside this one. It has no packs yet | [agent-verifier-packs](https://github.com/Level5Factory/agent-verifier-packs) |
| Update this wiki | [How this wiki is written](INSTRUCTIONS.md) |

## Before a change

Read [`AGENTS.md`](https://github.com/Level5Factory/agent-verifier/blob/main/AGENTS.md). Two of its rules are easy to miss: a check never goes into the core, and nothing from any other project, private or a client's, appears in this repository, not even in a commit message.
