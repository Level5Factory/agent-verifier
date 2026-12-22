---
type: Concept
id: packs-and-suites
title: Packs and suites
description: How checks are packaged as opt-in packs, combined into suites, and switched on in verifier.toml. Planned, not built.
tags: [packs, suites, configuration, composition]
provenance:
  source: synthesis
links:
  - rel: relates-to
    to: rules-and-findings
  - rel: depends-on
    to: layers-and-data-model
  - rel: references
    to: roadmap-and-probe
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-d65c6e1aa43daf2abe5bdc92
    resource: repo://docs/ROADMAP.md
  - id: openwiki-source-7e53547ea8a0c2a27d7e1bec
    resource: repo://docs/roadmap/packages.json
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# Packs and suites

This page describes the plan. No pack has been written on the main branch.

## Nothing is built in

The core holds no check, not even the licence check. Every check is a **pack**. A pack runs only when a **suite** in the configuration names it. With no configuration, the verifier checks nothing and says so.

A team's own rules are a **profile**. A profile lives outside this repository and uses the same public interface as the packs that this repository ships.

## What a check is

Every check has one interface. It takes an input and returns findings. It declares what kinds of input it reads, what it costs to run, its level, and where its rule comes from. A check does no input or output itself, and neither does [the core](../architecture/layers-and-data-model.md). See [rules and findings](rules-and-findings.md) for levels and findings.

## How checks combine

A suite is made from checks, and is itself a check, so suites nest.

| Combinator | What it does |
| --- | --- |
| `all(a, b)` | Runs every check and joins the findings |
| `gate(a, b)` | Runs `b` only if `a` found nothing at the level `enforce` |
| `when(p, a)` | Runs `a` only where `p` holds, such as for one kind, path or event |
| `each(part, a)` | Runs `a` on each part, such as each changed file |
| `first(a, b)` | Runs the first check that applies |
| `at(level, a)` | Runs `a` with its findings moved to another level |

The combinators follow stated laws. For example, `all` gives the same findings in any order and grouping. Each law is to be a property test, so a suite can be split, merged or run in parallel safely.

## Configuration

A project lists its suites in `verifier.toml`, one for each event:

```toml
[suite.pre-merge]
all = ["licences", "secrets", "plans"]
```

A pack that no suite names is never imported, so installing it costs nothing.

## Which packs come first

The first general packs are licences, secrets, git safety, shell safety and file scope. They are package V13 of the roadmap, and need four others first: the rule language (V4), the [harness protocol](../architecture/surfaces-and-speed.md) (V6), composition (V12) and the extension API (V14). [The roadmap and its probe](../workflows/roadmap-and-probe.md) says how to read a package.

Package V24 brings packs for documentation: OpenWiki, OKF (Open Knowledge Format), AI-XF (AI eXchange Format) and plain Markdown.

## Where a pack goes

The roadmap puts the first packs in `packs/<name>/` of this repository. There is also a repository for packs, [agent-verifier-packs](https://github.com/Level5Factory/agent-verifier-packs). Which packs go there has not been written down yet.
