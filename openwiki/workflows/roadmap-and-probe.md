---
type: Workflow
id: roadmap-and-probe
title: The roadmap and its probe
description: How goals, work packages and issues fit together, how to change them, and what the probe catches. In use today.
tags: [roadmap, planning, contributing]
provenance:
  source: synthesis
links:
  - rel: references
    to: checks-and-merging
  - rel: references
    to: packs-and-suites
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-d65c6e1aa43daf2abe5bdc92
    resource: repo://docs/ROADMAP.md
  - id: openwiki-source-8cd5c62d14fd22cf07af9d15
    resource: repo://docs/roadmap/check_roadmap.py
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# The roadmap and its probe

This page describes what is in use today.

## How it fits together

- `docs/roadmap/packages.json` is the source. It holds the goals and the work packages V1 to V31.
- [`docs/ROADMAP.md`](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md) holds two tables that are written from that file, and text that is written by hand.
- Package V*n* is issue #*n* of the repository. The epic is issue #32.

Each package names the packages it needs first. V1, a review of the design, and V19, a survey of similar tools, need nothing and can start now. The [first packs](../concepts/packs-and-suites.md) are V13, which needs V4, V6, V12 and V14.

## Pick up a package

Read its entry in `packages.json`, not only its title in the table. `what` says what to build, `done` when it is finished, `touches` which files it changes, and `tests` which kinds of test it needs. Every package under `needs` has to be finished first.

## Change the roadmap

1. Edit `docs/roadmap/packages.json`.
2. Write the tables again:

   ```sh
   python3 docs/roadmap/check_roadmap.py --write
   ```

3. Check the result, and run the tests. They need pytest:

   ```sh
   python3 docs/roadmap/check_roadmap.py
   python3 -m pytest -q
   ```

4. If a title or a track changed, change the issue's title too. Its form is `V3 (engine): ` and then the package's title. This compares every package with its issue:

   ```sh
   python3 docs/roadmap/check_roadmap.py --github Level5Factory/agent-verifier
   ```

   It needs the GitHub command line tool, `gh`, signed in. If `gh` is not signed in, every issue is reported as missing.

Do not edit the two tables in `docs/ROADMAP.md` by hand. The probe fails if they differ from the JSON file.

## What the probe catches

- a package with a missing field, or a size other than S, M or L (without some fields, such as the title, it stops with a Python error);
- a need that names no package, or a circle of needs;
- a goal that no package covers;
- a table that is out of date;
- with `--github`, a missing issue, a wrong title or a missing epic.

It ends with status 1 on any failure. Its tests plant faults of these kinds and expect the probe to find them.

The probe also runs on every pull request, but without `--github`, so step 4 is the only comparison with the issues. See [checks and merging](../operations/checks-and-merging.md).
