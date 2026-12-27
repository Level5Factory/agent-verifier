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
    at: 2026-12-27T18:37:08.632Z
sources:
  - id: openwiki-source-c100f9ad337946bf23753331
    resource: repo://docs/PACKS.md
  - id: openwiki-source-bb90d229ca413d163d20cd97
    resource: repo://packs/guidance/agent_verifier_guidance/__init__.py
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
  - id: openwiki-source-2c304ab9a417175e0d0878f4
    resource: repo://src/agent_verifier/edge/command.py
  - id: openwiki-source-707bd0142c80461ee6bcddb1
    resource: repo://src/agent_verifier/edge/repository.py
  - id: openwiki-source-7508933af98b2b65274cda5c
    resource: repo://src/agent_verifier/model.py
  - id: openwiki-source-1e1bcb770100115f4fd8f4d7
    resource: repo://src/agent_verifier/protocol.py
  - id: openwiki-source-0831987e736d358e6861b580
    resource: repo://tests/test_repository.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T17:22:03.048Z" }
---

# What a run reads

This page describes what is in use today. A check never reads a file or runs git. `src/agent_verifier/edge/repository.py` does that, and gives [the core](core.md) a record, the `Input`, which `model.py` describes. For a push, and for all the commits of the clone, it can be several. Beside that module, `archives.py` opens archives, and `command.py` reads the `git push` that a hook runs under. Read this page before you change one of them, or if a run looked at something that you did not expect.

## The ways in

| Command | What the checks see |
| --- | --- |
| `verify run EVENT` | What the branch adds to `main`, or to the branch that `--base` names: each changed file with the text it replaces, each commit message, and the branch's name |
| `verify run EVENT --all` | Every file, without the text it replaces |
| `verify run EVENT --push` | What the push would do to each ref: create, update, force or delete it. If the clone lacks the commit that is on the remote, it cannot tell an update from a forced push, and says `unknown`. The root commits behind the push are there too |
| `verify run EVENT --push REMOTE ADDRESS` | The same, and if a check of the suite asks for it, all that the push sends, commit by commit. For such a check the run needs the remote and its address, and stops if they are missing. Git gives both to a pre-push hook. The check gets the address without a password in it |
| `verify run EVENT --history` | Every commit that HEAD or any ref of this clone leads to. Beside branches and tags, that takes in the branches that it remembers of a remote, the newest stash but no older one, and the notes of git that no check of the suite looks at |
| `verify run EVENT --message FILE` | Each text, from a file or from the standard input |

A step of an agent, which `verify decide` and `verify serve` judge, comes another way. `protocol.py` makes the `Input` from the event alone, and reads no file for it. [The harness protocol](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PROTOCOL.md) says what a check sees of a message and of a tool call.

The first two ways in the table read the files as they stand in the checkout. So a new file and an edit count even if they are not committed yet. And a committed text that you have undone since then does not count, though a merge would still take it. [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack) says what to do before the answer decides a push or a merge.

For these two, a check also gets the names of the files that could not be read, and the path of each file that git tracks or would add, with their folders. So it can tell "absent" from "not looked at". But a file that git ignores is in neither list, so to a check it looks absent. A file inside a submodule is in neither list too, but the path of the submodule is, so a check can say that it does not know.

## Files that have not changed

A check that compares two files may need one that the change leaves alone. It names it in `needs`. The file then comes to this check only, with an old text that equals the new one. No other check sees it, and it does not make a `when` hold.

## The files before the change

Where the suite holds an `only = "new"`, the input of a change also says how all of its files were before, in `was`. [The core](core.md#suites-in-a-normal-form) runs a check under it on that too, if the check found something that can be old. No other suite pays for it, and no other way in gives it.

## A branch must not hide a text

A branch brings its own `.gitattributes` and `.gitmodules`, and git obeys them. With them, a file in the working tree can look different from what a merge would take. So:

- A file that nobody has edited since the checkout is read from what git keeps, not from the working tree.
- A file counts as changed if it differs from the base in either of the two.
- If git would store an edited or a new file in another encoding, the run stops until the file is staged or committed.
- A submodule that has changed is always named, even if the branch asks git to say nothing about it.
- If git shows a commit message differently from how it keeps it, the checks get both.
- No file of the repository is read through a link.

`tests/test_repository.py` plants these tricks. If you change how something is read, plant the trick that your change could let through.

## The commits of a push

What one commit adds and a later one takes out is still sent, and git keeps it. So a check that reads the surface `commits` gets what each commit brings: files, messages, people with their time zone but not the time, what else its header says beside the ids of the tree and the parents, and the names of the branches and tags. `model.py` lists them. The options of the push (`-o`) come too, and so do the commits of a branch that the destination refuses while another one goes out: git sends them all the same, unless it goes over http or https. Git tells a hook neither, so the run looks at the `git push` that it runs under. Windows does not show that command. There a run sees only the options in git's settings, and nothing of such a branch. A push that only deletes sends no commit. Such a check still runs then, on an input that holds none, and a check of the surface `push` sees each deletion. [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack) says how to run it. If you change this part, keep these rules:

- **Only the destination knows what it has.** So the run asks it. The remote branches that the clone remembers may be those of another repository.
- **What is no plain text is not passed over.** An archive is opened, and each file in it comes as a part of its own, such as `menu.zip/soup.md`. An archive that cannot be read to its end, and any other file that is no text, comes as the kind `data`, once for each way to read it. A text that a few signs spoil comes as a text, and one in another encoding than UTF-8 with Latin letters also once for each encoding that it can be in, unless that is too much of a guess. In a message and in a name, each byte that is no UTF-8 comes as the letter that it stands for in Latin-1. Git itself writes the message of a commit so, and then nothing tells any more that it was in another encoding. What cannot be read at all is named.
- **Nothing is judged in part.** What is too much to hold at once comes in pieces, from a push and from `--history` alike, and only a check that says `alone` gets them. For any other check the run ends as `unchecked`, unless a finding fails it.
- **What is looked at is what is sent.** Git can show another history than the one it keeps, with replace refs and grafts. No run follows them.

A check can also ask for notes of git, by naming them in `notes`, such as `leaks/reader`. With the commits of a push or of `--history`, it then gets what they say of each commit and tag, and with `--message` of each text. A run on a change gives it none, and `verify decide` and `verify serve` do not either. Any pack can use this, and here `readings` does.

## What cannot be read

[The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack) lists what is named and not checked, in files and in commits. A `when` with a path holds for such a file too, and `each` hands it over like any other. So a check that is about the file still runs, and can say that it could not look.

On a detached HEAD, git does not know the branch, and a check of its name would find nothing and pass. So a run on a change, the first of the ways in, stops until `--branch` gives the name. The others do not need it, and ignore `--branch`. With `--push`, a check of the surface `push` sees the full name of each ref, such as `refs/heads/my-branch`. One of the surface `commits` sees the short name of a branch or a tag, such as `my-branch`, the full name of any other ref, and nothing of a ref that is deleted.

## Whose configuration counts

`verifier.toml`, and the packs that it gives by path, come from the repository that is checked. Where the result decides a merge, that would let a change loosen its own check. `--config` takes them from another folder, and [`SECURITY.md`](https://github.com/Level5Factory/agent-verifier/blob/main/SECURITY.md) shows how to use it.
