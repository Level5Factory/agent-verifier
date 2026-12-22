---
type: Architecture
id: surfaces-and-speed
title: Surfaces and speed
description: The ways into the verifier, the protocol that any agent harness can use, the time limits, and what the Mojo port covers. Planned, not built.
tags: [surfaces, protocol, performance, mojo]
provenance:
  source: synthesis
links:
  - rel: part-of
    to: layers-and-data-model
  - rel: references
    to: rules-and-findings
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-d65c6e1aa43daf2abe5bdc92
    resource: repo://docs/ROADMAP.md
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# Surfaces and speed

This page describes the plan. No surface has been built. They form the outermost of the [layers](layers-and-data-model.md).

A **harness** is the program that runs an agent, such as Claude Code.

## The ways in

| Surface | Use |
| --- | --- |
| Command line | Check a message, a record or the guidance files, run the rules' examples, run the benchmarks |
| Agent hooks | Judge a tool call before and after it runs, and the end of a turn. Claude Code comes first |
| Git hooks and CI | Check commits and change requests |
| Library | `agent_verifier.check(input)` returns findings |
| Harness protocol | Any harness, through an adapter. Claude Code's hooks are the first adapter |

Findings come out as JSON or as SARIF, with documented exit codes. [Rules and findings](../concepts/rules-and-findings.md) says what a finding holds.

## The harness protocol

An event goes in as JSON on standard input: before a tool, after it, a message, or the end of a turn. A decision comes out as JSON on standard output: allow, warn, ask or deny, with its findings. The protocol belongs to no harness. The design does not name the fields yet. That is part of package V6 of [the roadmap](../workflows/roadmap-and-probe.md).

A process that stays running answers, so that no call pays for a start-up. If it is not running, a new process starts for that one call and does the same work more slowly.

## The time limits

| Work | Python | Mojo port |
| --- | --- | --- |
| A message of up to 20 KB | 50 ms | 5 ms |
| A tool call | 10 ms | 1 ms |

These hold for 99 calls in 100, on one core. The usual path uses no language model and no network. The one check that uses the network looks up reported figures, and it never runs while a tool call waits. Benchmarks are to run in every build, and to fail it on a slowdown larger than the measuring error.

A check that asks a language model is allowed, but it is off by default, never runs in a hook, and never enforces.

## The Mojo port

The verifier is written in Python first, and Python stays the reference. A port to Mojo, a compiled language close to Python, follows. The port covers reading, kinds, types, rules, state and choosing. The surfaces, the edge and learning stay in Python. The port has to give the same findings as Python on a shared set of cases.
