---
type: component
id: components-inputs
title: What a run reads
description: How a change, a repository, a push or a message becomes what the checks see, and why a branch cannot hide a text from them. In use today, at version 0.x.
tags: [git, input, security]
links:
  - rel: depends-on
    to: components-core
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T14:40:10.510Z
sources:
  - id: openwiki-source-c100f9ad337946bf23753331
    resource: repo://docs/PACKS.md
  - id: openwiki-source-3a44815832a872f4778f822b
    resource: repo://SECURITY.md
  - id: openwiki-source-461190cf31da47d325ce80bb
    resource: repo://src/agent_verifier/check.py
  - id: openwiki-source-166c0c6fda4d3d72d7054613
    resource: repo://src/agent_verifier/cli.py
  - id: openwiki-source-3c04fd321ce99cf048b700ef
    resource: repo://src/agent_verifier/compose.py
  - id: openwiki-source-e59d4794dc2b4edcb02d87d8
    resource: repo://src/agent_verifier/config.py
  - id: openwiki-source-707bd0142c80461ee6bcddb1
    resource: repo://src/agent_verifier/edge/repository.py
  - id: openwiki-source-7508933af98b2b65274cda5c
    resource: repo://src/agent_verifier/model.py
  - id: openwiki-source-0831987e736d358e6861b580
    resource: repo://tests/test_repository.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T14:40:10.510Z" }
---

# What a run reads

This page describes what is in use today. A check never reads a file or runs git. `src/agent_verifier/edge/repository.py` does that, and gives [the core](core.md) one record, the `Input`, which `model.py` describes. Read this page before you change that module, or if a run looked at something that you did not expect.

## The four ways in

| Command | What the checks see |
| --- | --- |
| `verify run EVENT` | What the branch adds to `main`, or to the branch that `--base` names: each changed file with the text it replaces, each commit message, and the branch's name |
| `verify run EVENT --all` | Every file, without the text it replaces |
| `verify run EVENT --push` | What the push would do to each ref: create, update, force or delete it. If the clone lacks the commit that is on the remote, it says `unknown`. The root commits behind the push are there too |
| `verify run EVENT --message FILE` | Each text, from a file or from the standard input |

The first two read the files as they stand in the checkout. So a new file and an edit count even if they are not committed yet. And a committed text that you have undone since then does not count, though a merge would still take it. [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack) says what to do before the answer decides a push or a merge.

For these two, a check also gets the names of the files that could not be read, and the path of each file that git tracks or would add, with their folders. So it can tell "absent" from "not looked at". But a file that git ignores, and a file inside a submodule, are in neither list, so to a check they look absent.

## Files that have not changed

A check that compares two files may need one that the change leaves alone. It names it in `needs`. The file then comes to this check only, with an old text that equals the new one. No other check sees it, and it does not make a `when` hold.

## A branch must not hide a text

A branch brings its own `.gitattributes` and `.gitmodules`, and git obeys them. With them, a file in the working tree can look different from what a merge would take. So:

- A file that nobody has edited since the checkout is read from what git keeps, not from the working tree.
- A file counts as changed if it differs from the base in either of the two.
- If git would store an edited or a new file in another encoding, the run stops until the file is committed.
- A submodule that has changed is always named, even if the branch asks git to say nothing about it.
- If git shows a commit message differently from how it keeps it, the checks get both.
- No file of the repository is read through a link.

`tests/test_repository.py` plants these tricks. If you change how something is read, plant the trick that your change could let through.

## What cannot be read

[The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack) lists the files that are named and not checked, such as links and files larger than 4 MB. A `when` with a path holds for such a file too, and `each` hands it over like any other. So a check that is about the file still runs, and can say that it could not look.

On a detached HEAD, git does not know the branch, and a check of its name would find nothing and pass. So a run on a change, the first of the four ways in, stops until `--branch` gives the name. The other three do not need it, and ignore `--branch`. With `--push`, a check sees the name of each ref that is pushed, such as `refs/heads/my-branch`.

## Whose configuration counts

`verifier.toml`, and the packs that it gives by path, come from the repository that is checked. Where the result decides a merge, that would let a change loosen its own check. `--config` takes them from another folder, and [`SECURITY.md`](https://github.com/Level5Factory/agent-verifier/blob/main/SECURITY.md) shows how to use it.
