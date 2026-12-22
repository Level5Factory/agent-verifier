---
type: guide
id: instructions
title: How this wiki is written
description: The brief for whoever updates this wiki, a person or an agent. It says what to cover and what to leave out.
tags: [documentation]
provenance:
  source: primary
---

# How this wiki is written

This is the brief for whoever updates this wiki. An agent writes it with [OpenWiki](https://github.com/langchain-ai/openwiki). The formats and the steps are the same in all of Level5Factory's repositories, and [their guide](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/documentation.md) describes them.

## What to cover

- What this repository holds now and how it works: the roadmap's probe, the workflows and, once they are on the main branch, the core and the packs.
- The ideas of the design in a few words each, with a link to the section of [the architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md) that explains it. Do not repeat the section.
- On each page, whether it describes something that exists or something that is only planned.

## What to leave out

- What `docs/`, `AGENTS.md` or `REVIEW.md` says already. Link to it.
- What concerns another repository. Link to that repository.
- Anything from another project, private or a client's. Examples are invented.
- Lists of files or functions.

## Rules for an update

- Update the wiki when a piece of work is finished, or before a release. The agent that did the work does it.
- Always use OpenWiki's update. Its init deletes everything here except this file.
- Never change the `id` of a page, or the `namespace` in `manifest.ai-xf.yaml`. Other wikis link by them.
- Write in British English, in short sentences.
