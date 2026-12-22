---
type: Guide
id: quickstart
title: Quickstart
description: What agent-verifier is, what exists today, and which page or file to open for each task.
tags: [quickstart, overview]
provenance:
  source: synthesis
links:
  - rel: references
    to: packs-and-suites
  - rel: references
    to: rules-and-findings
  - rel: references
    to: layers-and-data-model
  - rel: references
    to: surfaces-and-speed
  - rel: references
    to: roadmap-and-probe
  - rel: references
    to: checks-and-merging
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-8cd5c62d14fd22cf07af9d15
    resource: repo://docs/roadmap/check_roadmap.py
  - id: openwiki-source-8f2f2b694d3e56097352152e
    resource: repo://docs/roadmap/test_check_roadmap.py
  - id: openwiki-source-23775c3de52f3ab95a13cb8b
    resource: repo://README.md
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# Quickstart

agent-verifier checks what an AI agent says and does against rules that a project chooses, and whether the agent's work meets its purpose. It is for any agent and any project.

## What exists today

The design comes before the code. This repository holds:

- the architecture and the roadmap;
- a probe that checks the roadmap, with its tests;
- the workflows that check pull requests.

There is no verifier to install or run yet. Pages under `architecture` and `concepts` describe the plan.

## The idea in four points

- **Nothing is built in.** Every check is a pack, and runs only when a project's configuration names it. See [packs and suites](concepts/packs-and-suites.md).
- **Each finding explains itself.** It names its rule, what it read, why the rule applies and how to fix it. See [rules and findings](concepts/rules-and-findings.md).
- **The core stays pure.** Opening files, running git and using the network happen outside it. See [layers and data model](architecture/layers-and-data-model.md).
- **It is fast.** The usual path uses no language model and no network. See [surfaces and speed](architecture/surfaces-and-speed.md).

## Where to go for a task

| Task | Start here |
| --- | --- |
| Understand or question the design | [Layers and data model](architecture/layers-and-data-model.md), then [the architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md) |
| Plan a new pack | [Packs and suites](concepts/packs-and-suites.md) |
| Pick up a work package, or change the roadmap | [The roadmap and its probe](workflows/roadmap-and-probe.md) |
| Open a pull request | [Checks and merging](operations/checks-and-merging.md) |
| Update this wiki | [How this wiki is written](INSTRUCTIONS.md) |

## Before a change

Read [`AGENTS.md`](https://github.com/Level5Factory/agent-verifier/blob/main/AGENTS.md). Two of its rules are easy to miss: a check never goes into the core, and nothing from another project appears in this repository, not even in a commit message.
