---
id: components-packs
type: component
title: The packs and their benchmarks
description: How the packs in this repository are laid out and tested, what a change to one must keep, and how the repository checks itself with them. In use today, at version 0.x.
tags: [packs, tests, benchmarks]
links:
  - rel: depends-on
    to: components-core
verified:
  - by: openwiki/0.11.0
    at: 2026-12-27T18:37:08.632Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-13628fc7aa61c30a6344335e
    resource: repo://bench/bench.py
  - id: openwiki-source-f317ee207e1653d2033c81a4
    resource: repo://CONTRIBUTING.md
  - id: openwiki-source-c100f9ad337946bf23753331
    resource: repo://docs/PACKS.md
  - id: openwiki-source-95d2d09b1c1cd8494194e779
    resource: repo://packs/disclosure/agent_verifier_disclosure/__init__.py
  - id: openwiki-source-72b5831f46a4648b88e0fa5d
    resource: repo://packs/disclosure/agent_verifier_disclosure/codes.py
  - id: openwiki-source-47d4e15126e5079b3c4a8230
    resource: repo://packs/disclosure/agent_verifier_disclosure/keys.py
  - id: openwiki-source-556dd17913fc7e8eba9c0e73
    resource: repo://packs/disclosure/agent_verifier_disclosure/terms.py
  - id: openwiki-source-bb90d229ca413d163d20cd97
    resource: repo://packs/guidance/agent_verifier_guidance/__init__.py
  - id: openwiki-source-0d201bfbb994a953251d1bb3
    resource: repo://packs/licences/agent_verifier_licences/__init__.py
  - id: openwiki-source-5e4b138228c6cab1bbc0cb87
    resource: repo://packs/lifecycle-definition/pyproject.toml
  - id: openwiki-source-ee0a13571ba4430418e5fc24
    resource: repo://packs/readings/agent_verifier_readings/__init__.py
  - id: openwiki-source-01e33904f427fb8d98074f48
    resource: repo://packs/test-reports/agent_verifier_test_reports/__init__.py
  - id: openwiki-source-05ccef8d4cf1698187f20464
    resource: repo://pyproject.toml
  - id: openwiki-source-707bd0142c80461ee6bcddb1
    resource: repo://src/agent_verifier/edge/repository.py
  - id: openwiki-source-aeac094446eee256152827da
    resource: repo://src/agent_verifier/fixtures.py
  - id: openwiki-source-d5c6576593ec5a43db7899ac
    resource: repo://src/agent_verifier/output.py
  - id: openwiki-source-a9c2240ac72de939dcb04dd6
    resource: repo://tests/test_bench.py
  - id: openwiki-source-98a76f1cabbbd811f91fe15a
    resource: repo://tests/test_packs.py
  - id: openwiki-source-0831987e736d358e6861b580
    resource: repo://tests/test_repository.py
  - id: openwiki-source-4976d49625fcdfef9250b3ce
    resource: repo://verifier.toml
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T17:22:03.048Z" }
---

# The packs and their benchmarks

This page describes what is in use today. The packs are in `packs/`. [The guide to packs](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#3-the-packs-here) lists their checks and settings, says where each pack comes from, and names the known limits. The top of a pack's module says what each check does. This page is for whoever changes a pack here, or adds one.

## How a pack is laid out

Each folder in `packs/` is a distribution of its own, so a project installs only the packs that it wants. Its module holds the checks, then the fixtures, which are inputs that a check must find something in, or nothing, and at its end the settings with their defaults. `disclosure` keeps parts of its work in four modules beside that one: how a text is read, how a term is matched, how another encoding writes it, and what a key looks like. [The core](core.md) does not know any pack. `verify run` imports only those that the event's suite names.

The core has no dependency. If a pack needs a library, its own `pyproject.toml` names it, as that of `lifecycle-definition` names PyYAML. The tests of all packs run together. So the library also goes into `dev` in the `pyproject.toml` at the top, and with its exact version under `install` in `.github/workflows/checks.yml`. `verifier.toml` tells the pack `licences` its licence.

A hook or a workflow of another project can run the core and the packs as plain files, with Python alone and nothing installed. [The guide](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#3-the-packs-here) says how. Only `lifecycle-definition` cannot do that, because of its library. A test runs `disclosure` that way, so keep it free of anything that an installation would bring.

## What the tests want of a pack

`tests/test_packs.py` finds a pack by itself if its module is named after its folder: `packs/my-pack/agent_verifier_my_pack/`. It skips any other folder without a word. Of each pack it wants:

- **Both kinds of fixture** for each check that the pack makes with its defaults or with a fixture's settings. A check that needs another setting to exist, and has no fixture with it, is not noticed.
- **Short messages.** What its fixtures find has at most 200 characters in `why` and in `fix`, because the text of a run cuts the middle out of longer ones. [The guide on cost](https://github.com/Level5Factory/agent-verifier/blob/main/docs/COST.md#3-for-whoever-writes-a-pack) says how to write them.
- **What a finding is about**, in `about`, with its line, if `only = "new"` may leave it out as an old one: all of the text, such as the whole sentence. Leave it out where a new fault could hide behind the finding. One test runs each check with other texts from before, and such a finding must stay the same. It also holds the list of the checks that have any, so add yours there.
- **Its name, licence and entry point** in `pyproject.toml`, and links to the two licence files at the top of the repository. The template has no licence and no links, so add them.
- **Its checks and settings in the guide.** The test looks for each name anywhere in the guide. So it does not notice if a pack's row lacks a setting that another pack has too.

Some tests in that file name the packs or checks that they are about. When you add one, read them all, and these first:

- `test_the_checks_that_only_warn` lists the checks at the level `warn`, and so fails when one is added or changes its level. If a check exists only with a setting, the test sees it only if you add that setting there.
- `test_no_text_takes_long` gives five of the packs together long runs of one character, or of a few, and allows a second for each run. It is there to find a regular expression that starts again at each character. Add your pack, and the texts that your expressions begin with.
- `test_a_setting_that_cannot_work_is_refused` and `test_a_repository_without_the_named_files_is_not_passed` are about the next section.

## A check that looked at nothing must not pass

The core cannot know what a setting means, so this is the pack's own work. The packs here do it in three ways:

- They refuse a setting that can match nothing, such as a path that begins with `./`.
- They raise an exception when what they should look at is not there. `guidance` does so in a repository that has no file with guidance. The run then does not pass.
- They report a file that they should read and cannot. `licences` does so for a manifest. `guidance` does too, but only at the level `warn`, so the run can still pass.

No pack does all of this for everything it reads. [The guide](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#3-the-packs-here) names cases in which one stays silent. If you find or make another, add it there.

## What some packs rely on

- **`disclosure`** ships with no private terms. They come from lists outside the repository, which the environment variable `AGENT_VERIFIER_DISCLOSURE` names. Without one, `disclosure.terms` ends as "could not check", unless the setting `required` is off. `disclosure.keys` needs no list, because it knows by their form the keys and tokens of well-known services, private keys, and a password in an address. A usual password, such as `postgres`, counts only at a server that is not on this computer or beside it.

  A line of the list can also stand for all repositories of an owner (`owner:`), but for the ones that `public:` names. A plain term that is not very short is found in more than its own spelling: joined as in a program, with digits for letters, divided by a mark or by the end of a line, in base64 or a dump, or in the patch of a file. `codes.py` writes a term with other letters than those of ASCII in 64 other encodings, and these bytes are looked for in a message, in a name and in who made a commit. [The guide](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#3-the-packs-here) lists the forms. In `tests/test_packs.py`, one test packs terms with `ENCODERS`, up to three times over, and another one builds a key of each kind from `SHAPES`. It fails when `keys.py` knows a kind that `SHAPES` lacks. A new way to pack a text belongs in the first, and an example for an encoding in `SAID`.

  On a push, both look through all that it sends, commit by commit: each file and its name, also in an archive, the messages of commits and tags, who made them, what else their headers say, the names of branches and tags, and the options of the push. They leave out lines that the file held before. A file that nobody could read, such as a picture, is a finding until the setting `seen` names it. The same checks read a change, a message and what an agent gives to a tool.
- **`readings`** looks for a note of git from each reader that `by` names, on each commit and each tag with a message that goes out, or on a text that is given with `--message`. In a push, the note on what a branch or tag leads to also has to name that branch or tag. Git ties a note to the id of its commit, so a commit that is changed needs a new one. The note must say that nothing was found, and nothing else but the names of branches and tags. The check cannot tell who wrote it.
- **`licences`** knows only the licences that somebody has read and written down. With `versions`, it also compares the version that they read with the one in a lock file or a pin, so a new version asks for a new reading, unless somebody decided for a range of versions that holds it.
- **`test-reports`** reads the JUnit XML that a test runner has written, as a message. It allows as many skipped tests as `skipped` says, and wants at least as many that ran as `least` says. A failed test is no finding there, because the runner has already said so.

[The guide](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#3-the-packs-here) shows how to set each one up.

## What a finding may say

`disclosure` looks for terms that a team keeps to itself, such as the name of a customer, and for keys. Unless `show` is set, a finding gives the place of the term in its list and not its text, such as `list 1, line 2`, because a public log would publish what the check protects. A key is never shown. The function `hide` of its checks takes keys out of what other packs say, and terms too unless `show` is set. Keep it so when you change what the pack says, also in its errors.

`licences` checks the packs' own source too. A tag or a notice of a licence that is not allowed fails the tests, even in a fixture. That is why the fixtures put such texts together with `+`.

## The benchmarks

`python3 bench/bench.py` exits with 1 when one of these bounds is broken:

- the time for a message, a small file that is written, and a push, with each pack in at least one of them. The bounds are those that [the architecture](https://github.com/Level5Factory/agent-verifier/blob/main/docs/ARCHITECTURE.md#2-principles) sets for a message and for a tool call;
- the time of a nested suite against the same checks written flat;
- the time and the memory of a start with every pack installed and none configured, against a start with none installed. No pack may be imported in it.

`tests/test_bench.py` breaks these bounds on purpose, to show that the gate notices. No workflow runs the benchmarks, so run them before you ask for a review.

## This repository checks itself

`verifier.toml` takes the packs that it names by their path, from the branch that is checked. A pack runs only in the suites that name it, and there are four:

- **`pre-merge`** looks for faults in licences, the roadmap, the guidance for agents and recorded numbers. A test runs it over the whole repository, so a finding at the level `enforce` also fails the tests on GitHub.
- **`pre-push`** looks at a push with `git-safety`.
- **`leaks`** looks through what goes out with `disclosure`, and needs a list of private terms.
- **`going-out`** runs `leaks` and then `readings`, which holds the push until two readers have each said, in a note of git on every commit and every tag with a message, that nothing was found.

The last three are for git's pre-push hook, which everybody sets up in their own clone. The guide to packs has [the hook](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#1-use-a-pack), and [the one with a list](https://github.com/Level5Factory/agent-verifier/blob/main/docs/PACKS.md#3-the-packs-here).
