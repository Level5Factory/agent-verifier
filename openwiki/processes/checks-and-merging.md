---
type: process
id: processes-checks-and-merging
title: Checks and merging
description: Which checks run on a pull request, what has to pass before it merges by itself, and where its rules are. In use today.
tags: [ci, pull-requests, contributing]
links:
  - rel: depends-on
    to: processes-roadmap-and-probe
verified:
  - by: openwiki/0.11.0
    at: 2026-12-27T12:27:31.253Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-df6b122c1fbe7edcfc736971
    resource: repo://.github/workflows/code-scanning.yml
  - id: openwiki-source-694ab71ada471b7df8d35d38
    resource: repo://.github/workflows/reading.yml
  - id: openwiki-source-4da3293eda4b985c138127a5
    resource: repo://.github/workflows/review-and-merge.yml
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
  - id: openwiki-source-8963e00a520ba6fd54c2ab71
    resource: repo://REVIEW.md
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T17:25:34.115Z" }
---

# Checks and merging

This page describes what is in use today.

## The rules

[`AGENTS.md`](https://github.com/Level5Factory/agent-verifier/blob/main/AGENTS.md) has the rules that a pull request keeps, and says who reviews and merges it if the workflow does not. [`REVIEW.md`](https://github.com/Level5Factory/agent-verifier/blob/main/REVIEW.md) adds what the review blocks here, besides those rules and what every review looks for.

## Run the checks first

[`CONTRIBUTING.md`](https://github.com/Level5Factory/agent-verifier/blob/main/CONTRIBUTING.md) has the commands. [The core and its command](../components/core.md) says what the tests want a change to the core to keep, and [the roadmap and its probe](roadmap-and-probe.md) what the probe finds.

## What runs on GitHub

`.github/workflows/checks.yml` runs on every pull request, and when a person pushes or merges to `main`:

| Job | What it checks |
| --- | --- |
| `roadmap` | The roadmap, with its probe |
| `checks / build`, `checks / types`, `checks / tests`, `checks / lint`, `checks / secrets`, `checks / security`, `checks / docs` | What each name says. `docs` checks the format of this wiki. They come from a workflow that Level5Factory's repositories share, and [its guide](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/checks.md) says what each one runs |

`.github/workflows/code-scanning.yml` has GitHub's CodeQL look for security faults in the workflows and in the Python code, on every pull request, when a person pushes or merges to `main`, and once a week. It adds two checks: `scan / scan` says that the scan ran, and `CodeQL` fails if the change brings a finding of the severity error, critical or high. [The guide to the checks](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/checks.md#githubs-own-code-scanning) says what to do with a finding.

`.github/workflows/review-and-merge.yml` runs beside both. It does nothing while the pull request is a draft. Once it is marked ready:

1. The job `call / review` waits for every check on the commit. If one fails, Claude does not review the change, and `call / review` fails too.
2. If they pass, Claude reviews the change.
3. If the review approves, `call / merge` merges the change. No kind of file is left to a person any more, but GitHub can refuse the workflow a change to a file in `.github/workflows/`. The commands that `AGENTS.md` links then merge it. The label `hold` keeps a pull request open.

The file lists some of the jobs under `checks:`, and `checks / docs` is not one of them. It has to pass all the same, because the workflow waits for [every check on the commit](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/review-and-merge.md#know-before-you-rely-on-it).

**A pull request has not merged?** If Claude asked for changes, they are in its review on the pull request. Otherwise open the run of `call / review` first, and then the one of `call / merge`. The summary or the log of the job that stopped it says why.

Both jobs come from a shared workflow too. The review needs the secret `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`. Without one, the workflow reviews and merges nothing. The secret `PRIVATE_TERMS` can hold words that must not become public. Each review, and each issue that `reading.yml` writes, is searched for them before it is posted. [The guide to review and merge](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/review-and-merge.md) says what happens in every other case, such as a conflict or a pull request from a fork.

A merge that the workflow makes does not start the checks or the scan on `main` again.

`.github/workflows/reading.yml` has Claude read the whole repository for faults, and for documentation that does not fit the code. It runs only when somebody starts it, because it costs as much as several reviews.
