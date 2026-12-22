---
type: Repository guide
id: wiki-instructions
title: How this wiki is written
description: The brief for whoever writes or updates this wiki, a person or an agent, with the three formats it keeps to.
tags: [documentation, openwiki, okf, ai-xf]
provenance:
  source: primary
---

# How this wiki is written

This wiki gives a short way in to agent-verifier for people and agents. The full design stays in [the architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md) and [the roadmap](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ROADMAP.md). Summarise them and link to them. Do not copy them.

## What to cover

- What exists today and what is only planned. Say which one each page describes.
- The design's main ideas: packs, suites, rules, findings, layers, surfaces and speed.
- How the roadmap and its probe work, and what a change needs before it merges.

## What to leave out

- Anything from another project, private or a client's. Examples are invented.
- Pages that repeat a list of files.

## The three formats

One set of Markdown files meets all three. OpenWiki writes OKF. AI-XF adds a few front matter keys and a manifest to OKF, and an OpenWiki update keeps them.

| Format | Version | What it asks of a page |
| --- | --- | --- |
| [OKF](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) | 0.3 | Front matter with a `type`. Ordinary Markdown links between pages. |
| [OpenWiki](https://github.com/langchain-ai/openwiki) | 0.11.0 | Pages written through its own steps, each with claims that name the lines they rest on. |
| [AI-XF](https://github.com/DavidROliverBA/ai-xf-format/blob/main/SPEC.md) | 0.6.2, Level 2 | A unique `id` that never changes, and a sign of trust, which here is a `provenance` map. A typed link in `links` to a page of this wiki is repeated as a link in the text. |

## How to update it

Whoever changes something that a page describes updates the wiki in the same pull request.

1. Install OpenWiki: `npm install -g openwiki@0.11.0`.
2. Connect it to your coding agent. For Claude Code, that is `openwiki integrations install claude`. No model key is needed.
3. Set `OPENWIKI_TELEMETRY_DISABLED=1`, and ask the agent to update this repository's OpenWiki.

## Rules for an update

- Update through OpenWiki, not by hand. It keeps `generated`, `verified`, `sources`, the index files and `.claims/`.
- Use OpenWiki's update mode only. Its init mode deletes the whole wiki except this file, and with it the ids, the typed links and the manifest.
- Keep each page's `id`, `provenance` and `links`. A new page gets an `id` and `provenance`, and `links` if it has any.
- For every entry in `links` that names a page of this wiki, put a Markdown link to that page in the text.
- Keep `manifest.ai-xf.yaml`. Its `namespace` never changes, because other wikis link by it.
- A page that is no longer needed stays as a short page with `status: deprecated`, so that links to it still work. It keeps at least one claim, because OpenWiki refuses a page without one. If another page replaces it, name that page in `superseded_by` and in a `superseded-by` link, and link to it in the text.
- Write in British English, in short sentences.
