---
type: component
id: components-core
title: The core and its command
description: How `verify` gets from verifier.toml to a result, which module does each step, how its answer stays short, and what a change to the core must keep. In use today, at version 0.x.
tags: [core, cli, suites, architecture]
links:
  - rel: relates-to
    to: concepts-design
    note: The core is the first part of the design that is built.
verified:
  - by: openwiki/0.11.0
    at: 2026-12-27T18:37:08.632Z
sources:
  - id: openwiki-source-e8e61d605125cac4d909755e
    resource: repo://docs/ARCHITECTURE.md
  - id: openwiki-source-c100f9ad337946bf23753331
    resource: repo://docs/PACKS.md
  - id: openwiki-source-166c0c6fda4d3d72d7054613
    resource: repo://src/agent_verifier/cli.py
  - id: openwiki-source-3c04fd321ce99cf048b700ef
    resource: repo://src/agent_verifier/compose.py
  - id: openwiki-source-e59d4794dc2b4edcb02d87d8
    resource: repo://src/agent_verifier/config.py
  - id: openwiki-source-fc8f172521174f3577d91f2d
    resource: repo://src/agent_verifier/damage.py
  - id: openwiki-source-707bd0142c80461ee6bcddb1
    resource: repo://src/agent_verifier/edge/repository.py
  - id: openwiki-source-e674cbf2419a04f0caffb441
    resource: repo://src/agent_verifier/ext.py
  - id: openwiki-source-d939d4ef1deed6743d7b6146
    resource: repo://src/agent_verifier/kinds.py
  - id: openwiki-source-7508933af98b2b65274cda5c
    resource: repo://src/agent_verifier/model.py
  - id: openwiki-source-d5c6576593ec5a43db7899ac
    resource: repo://src/agent_verifier/output.py
  - id: openwiki-source-91d7b5945f15585ce6d91d6b
    resource: repo://src/agent_verifier/read/diff.py
  - id: openwiki-source-6a5cb87a525ecb4a66a5b357
    resource: repo://src/agent_verifier/serve.py
  - id: openwiki-source-70fb33c8a7cfc807d5fccb73
    resource: repo://src/agent_verifier/types.py
  - id: openwiki-source-5f897a01c1c2937cc7c64acb
    resource: repo://tests/test_compose.py
  - id: openwiki-source-81af13fa7982f0b3becf1286
    resource: repo://tests/test_config.py
  - id: openwiki-source-d6595982a5cb2fc9426382fc
    resource: repo://tests/test_cost.py
  - id: openwiki-source-a691d7f599a83ed4d6313a85
    resource: repo://tests/test_layers.py
  - id: openwiki-source-0ece1272b58d99d4e69912fa
    resource: repo://tests/test_protocol.py
  - id: openwiki-source-0831987e736d358e6861b580
    resource: repo://tests/test_repository.py
  - id: openwiki-source-6279fe220351e0bc207a0100
    resource: repo://tests/test_serve.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T17:22:03.048Z" }
---

# The core and its command

This page describes what is in use today. The core is the first part of [the design](../concepts/design.md) that is built, and the command `verify` runs it. It holds no check. [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md) says how to use a pack, how to write one, and what each exit code means. This page is for whoever changes the core, in `src/agent_verifier/`.

## From the command to a result

`verify run EVENT` goes through these steps:

1. **Configuration.** `config.py` reads `verifier.toml`, and refuses an unknown key at the top level, under `[pack.NAME]` and directly under `[suite.NAME]`. The top of the module describes all the keys.
2. **Suite.** It takes the suite whose name is the event. Only the packs that this suite names are imported. `ext.py` finds a pack by its path or as an installed one, and refuses it if it does not fit this version of the interface. The items inside a suite, and the settings of its packs, are checked only here. So a mistake among the items of another suite does not show. `verify test` without the name of a pack builds every suite.
3. **Input.** `edge/repository.py` turns a change, a repository or a message into a record. A push, and all the commits of the clone, can become several. See [what a run reads](inputs.md).
4. **Plan.** `compose.py` turns the suite into one function, runs it on the input, and gives one report, also for several inputs. The findings come out in a fixed order, each of them once.
5. **Result.** `output.py` writes the report as text or JSON, and gives the exit code.

`verify test` runs the fixtures of the packs instead. With `--damaged` it also tries them damaged, to find a check that passes although it could not look, or that takes long. [The guide](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#2-write-a-pack) says what it tries.

`verify decide` and `verify serve` take one step of an agent as an event and answer with a decision, as [the harness protocol](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PROTOCOL.md) says. They use the same configuration, suites and plan. `protocol.py` does steps 3 and 5 for them: it turns the event into the record, and the report into the answer. `serve.py` puts them together.

## A pass has to be earned

Much of the care in this code goes into one rule: if nobody could look, it is not a pass.

| What happened | The run ends as |
| --- | --- |
| A check broke | `unchecked`, or `fail` if any check, the broken one included, found something that fails the run |
| No check in the suite reads this kind of input | `unchecked` |
| No configuration, no suite for the event, or nothing to look at: a branch that changes no file and adds no commit, a repository without a text or without a commit, an empty message, or a push for which git names no ref | `nothing was checked` |

One case of the last row ends with exit code 0 all the same: a pre-push hook in which git names nothing to push, if the destination already has all that the command of the push names. Git takes any other code for a failure. The run still says that nothing was checked, also with `--quiet`. If something is missing there, or nothing shows what the push would send, the code is 4, because another command of the hook may have read git's lines before. If the destination does not answer, it is 2. [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack) says how to give the lines to both.

A push that only deletes branches or tags is not such a case, because git names them. The checks run as on any other push, and the run can pass. No commit is sent, so there is nothing that a check of the commits could miss. A check of the surface `push` sees each deletion, and that is where to hold one back. [What a run reads](inputs.md#the-commits-of-a-push) has more on it.

A pass can still leave something out:

- Checks that a `when` or a `gate` kept from the input. The output counts them as skipped. Even a run in which every check was skipped is a pass, because the configuration asked for that.
- Checks that read another kind of input, if another check of the suite could look. The output counts them too.
- Checks that a `first` left out, because an earlier one ran. The output does not count these.
- Findings that were there before the change, where the suite asks for that with `only = "new"`. The text counts those above the level `shadow`, and the JSON lists them all as `known`.
- Files that could not be read. The text counts them and names up to ten. If there are more, it shows up to ten groups of them, by their endings, with one name from each. `--full` and the JSON name them all.

The text also counts the findings at the level `shadow`, but only the JSON shows them.

A change to the core has to keep this rule. Most of the tests about it are in `tests/test_repository.py` and in `test_outcome` of `tests/test_compose.py`. Those for `verify decide` and `verify serve` are in `tests/test_protocol.py` and `tests/test_serve.py`.

## A short answer

An agent pays for each line that it reads. So the text of a run stays under 10,000 characters, and it counts what it leaves out. `--full` prints every finding above the level `shadow`, every error, and the name of every file that could not be read, however long that is. But some things stand in neither the text nor the JSON. One is a name that a finding `hides`, such as that of a branch with a private term in it. Others are the `words` of a finding and what the `hide` of a check takes out, wherever another pack would quote them: the output then shows `(hidden)`. [The guide on cost](https://github.com/Level5Factory/agent-verifier/blob/main/docs/COST.md) says what the text holds and how to call the command from a hook.

`tests/test_cost.py` holds a change of the output to three rules:

- **No recorded answer grows unseen.** The test records the length of typical answers, and of the longest one that a search found. It fails when one grows, and also when one shrinks, until the new length is recorded.
- **What is left out is counted.** The test looks at reports made at random.
- **The same input gives the same text.** So a harness can see that the agent already knows an answer.

With `--quiet`, a run prints nothing when all is well: a check ran, the run is a pass, every file could be read, and there is no finding above the level `shadow`. The counts of skipped checks and of findings in shadow are then not printed either. To find out whether a guard keeps its check from everything, leave `--quiet` out and look at the count of skipped checks.

## Suites in a normal form

A suite is a tree of combinators, such as `all`, `gate` and `when`. `normal` in `compose.py` flattens it by the laws of [section 5.8](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#58-composition) before it runs. So a nested suite costs what the same checks written flat cost. `tests/test_compose.py` tests the laws on suites and inputs made at random. A new combinator needs its laws in that test.

`only = "new"` in `verifier.toml` makes only those findings count that a change brings. The combinator `new` stands at each single check by itself, so a `gate` around several of them goes on when the first one finds nothing new. A check under it that finds something in a change which can be old runs once more, on the files as they were before it. What it says there too, in the same words, about the same text of the same file and at a line with the same text, is left out, as many times as it said it there. If the second run cannot finish, all that the first one found counts, and the run ends as `unchecked`, unless a finding fails it. Only a finding that names its line and all of the text that it is about can be left out. So whatever a check could not read counts each time, and so does what is about a whole file, such as a copy that differs from its source. On any other input everything counts, because no state before it is known there.

Commits that are too many or too large to hold at once come in pieces. The function `over` in `compose.py` then runs each check that says `alone` on every piece, and only afterwards lets `gate`, `first` and `when` decide which results count. So a gate saves no time there, unless it stands inside an `each`. [What a run reads](inputs.md#the-commits-of-a-push) says what becomes of the other checks.

`when` and `each` are easy to mix up. `when` decides only whether its item runs, and the item then sees the whole input. `each` hands over one part at a time, but a file that was read in more than one way comes with all its readings together.

## Built, but not used by a run yet

No run uses yet what these three parts do. But every run imports `kinds.py` and `types.py`, and packs can use what is in them:

- `read/diff.py` reads a unified diff into the parts of a change.
- `kinds.py` cuts a message into items at its headings, and gives each the kind that its tag declares.
- `types.py` says what an item of each kind must hold. The core declares no type. A pack declares its own in `types`.

## What a change to the core must keep

`tests/test_layers.py` tests these rules:

- Each module has a place in the test's table of layers, and imports only from the layers below its own.
- `model`, `match`, `shell`, `read`, `kinds`, `types`, `check` and `compose` do no input or output.
- Nothing outside of Python's standard library is imported.
- No module names a team, a code host, an agent product or an area to check.

For the second and the last of these, the test knows only a list of modules, calls and words. The words, such as `github` and `licence`, cannot stand in a module at all, not even in a comment. What is not on a list passes, so a pass does not prove that these two are kept. Look for the rest yourself.

The interface for packs has its own version, `INTERFACE` in `ext.py`. A pack loads if it was written for the same major version, and for this minor version or an older one.
