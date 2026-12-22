---
type: Runbook
id: checks-and-merging
title: Checks and merging
description: What a pull request needs, which checks run on it, and when it merges by itself. In use today.
tags: [ci, pull-requests, contributing]
provenance:
  source: synthesis
links:
  - rel: depends-on
    to: roadmap-and-probe
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T12:14:55.548Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-4da3293eda4b985c138127a5
    resource: repo://.github/workflows/review-and-merge.yml
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
generated: { by: "claude-code", at: "2026-12-22T12:14:55.548Z" }
---

# Checks and merging

This page describes what is in use today.

## What a pull request needs

- It closes an issue, with `Closes #n` in its description.
- It brings in no code or dependency without a permissive licence, such as MIT, BSD, Apache-2.0 or ISC. The notice is kept.
- It names nothing from another project.
- The main branch is never rewritten: no force-push, no deleted branch, no pushed tag.

## Run the checks first

```sh
pip install pytest
python3 docs/roadmap/check_roadmap.py
python3 -m pytest -q
```

[The roadmap and its probe](../workflows/roadmap-and-probe.md) explains what the first one finds.

## What runs on GitHub

The workflow in `.github/workflows/checks.yml` runs on every pull request, and when a person pushes or merges to `main`. A merge that the workflow below makes does not start it again. It runs:

- the roadmap's probe;
- the tests;
- a check of the build, the types, the style of the code, secrets and security holes, one job for each. These come from tools that Level5Factory's repositories share.

The workflow in `.github/workflows/review-and-merge.yml` then does two things:

1. **Review.** Claude reviews the change. It skips a draft until it is marked ready. It also skips a pull request from a fork, which a person reviews and merges.
2. **Merge.** If the review approves, the change merges once all of these checks pass.

Both steps need the secret `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`. Without one, nothing is reviewed, and a person merges.

A person merges a change to `pyproject.toml`. The shared tools leave more cases to a person, such as large changes, and changes to `AGENTS.md` or to a workflow. Their [guide](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/review-and-merge.md) lists them all. It describes the newest version, which can be ahead of the one in use here.
