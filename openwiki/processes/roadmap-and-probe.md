---
type: process
id: processes-roadmap-and-probe
title: The roadmap and its probe
description: How goals, work packages and issues fit together, how to change them, and what the probe catches. In use today.
tags: [roadmap, planning, contributing]
verified:
  - by: openwiki/0.11.0
    at: 2026-12-27T11:22:51.993Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-d65c6e1aa43daf2abe5bdc92
    resource: repo://docs/ROADMAP.md
  - id: openwiki-source-8cd5c62d14fd22cf07af9d15
    resource: repo://docs/roadmap/check_roadmap.py
  - id: openwiki-source-8f2f2b694d3e56097352152e
    resource: repo://docs/roadmap/test_check_roadmap.py
  - id: openwiki-source-1d54faedcecae6d13c524fe6
    resource: repo://docs/SURVEY.md
  - id: openwiki-source-05ccef8d4cf1698187f20464
    resource: repo://pyproject.toml
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T18:19:55.898Z" }
---

# The roadmap and its probe

This page describes what is in use today.

## How it fits together

- `docs/roadmap/packages.json` is the source. It holds the goals and the work packages V1 to V31.
- [`docs/ROADMAP.md`](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md) holds two tables that are written from that file, and text that is written by hand.
- Package V*n* is issue #*n* of the repository. Issue #32 is the epic, which lists all the packages.

Each package names the packages it needs first. V1, a review of the design, V2, the skeleton of the product, and V19, a survey of similar tools, need nothing. [Section 3.3 of the roadmap](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md#33-what-is-built) lists the packages of the product that are built, and what is still to come of those that are built in part. Its lists leave out the review V1, which has taken place, and [the survey](https://github.com/Level5Factory/agent-verifier/blob/main/docs/SURVEY.md), which is there. The first general [packs](../concepts/design.md) are V13, which needs V4, V6, V12 and V14. Some packs can start sooner, such as V7, which checks guidance files and needs only V4.

## Pick up a package

Read section 3.3 first, because several packages are built in part. Then read the entry in `packages.json`, not only its title in the table. `what` says what to build, `done` when it is finished, `touches` which files it changes, and `tests` which kinds of test it needs. [Section 5 of the roadmap](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md#5-tests) says what each kind measures, and which planted fault it must catch.

Every package under `needs` has to be finished first, and so does everything that those packages need. A package is finished when its issue is closed. Look for an open pull request that names the issue too, because somebody may be working on it already.

## Change the roadmap

1. Edit `docs/roadmap/packages.json`.
2. Write the tables again:

   ```sh
   python3 docs/roadmap/check_roadmap.py --write
   ```

3. Check the result, and run the tests. They need Python 3.11 or later, and what `pip install -e '.[dev]'` installs, which is pytest and PyYAML:

   ```sh
   python3 docs/roadmap/check_roadmap.py
   python3 -m pytest -q
   ```

4. Change the package's issue in the same way. Its title is the number, the track and the package's title, such as `V7 (packs): Guidance lint, as a pack`. The title also stands in the epic, and in each issue that needs this package.
5. Compare the titles of the issues with the packages. This does not look at their text:

   ```sh
   python3 docs/roadmap/check_roadmap.py --github Level5Factory/agent-verifier
   ```

   It needs the GitHub command line tool, `gh`, signed in. If `gh` is not signed in, every issue is reported as missing.

**A new package** has no number yet. The probe wants V1 to V*n* without a gap, and issue #32 is the epic. Settle that in an issue first.

Do not edit the two tables in `docs/ROADMAP.md` by hand. The probe fails if they differ from the JSON file.

## What the probe catches

- a package with a missing field, or a size other than S, M or L (without some fields, such as the title, it stops with a Python error);
- packages that are not numbered V1 to V*n* in order;
- a need that names no package, or a circle of needs;
- a goal that no package covers, or one that a package names and that is not defined;
- a table that is out of date;
- with `--github`, a missing issue, a wrong title or a missing epic.

It ends with status 1 on any failure. Its tests plant faults of most of these kinds and expect the probe to find them. Three have no test: packages that are not numbered in order, a goal that is not defined, and a missing issue of a package.

The probe also runs on every pull request, but without `--github`, so step 5 is the only comparison with the issues. See [checks and merging](checks-and-merging.md).
