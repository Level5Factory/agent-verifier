# Changelog

Versions follow [Semantic Versioning](https://semver.org). While the version is 0.x, any interface may change.

## 0.1.0a1, not released yet

- The core: the check interface, the combinators and their laws, suites from `verifier.toml`, packs found by path or by entry point, and the command `verify`.
- The harness protocol and the command `verify decide`: an agent's messages and tool calls are judged before and after they happen.
- `verify serve` stays running and answers one event after another, a tool call in about a millisecond. A check that crashes or never ends costs one answer.
- Checks can read the surface `tool`, and `when = { tool = ... }` is a guard by the tool's name. A pack that states 1.0 still loads.
- `agent_verifier.shell` finds the commands that a line for the shell runs, also behind `sudo`, `find -exec`, `$(...)` or `sh -c`. What it does not follow is in [the guide](docs/PROTOCOL.md).
- What `verify run` does too: a check that breaks keeps the findings that it already gave, a finding that is not made as it should be is a fault of its check, and a guard is not asked when no check under it reads the input.
- The level `ask` means that a person must agree. The design said before that the agent must confirm.
- A third outcome beside pass and fail: "could not check". It is never a pass.
- The packs `licences`, `disclosure`, `git-safety`, `plans`, `guidance`, `records` and `lifecycle-definition`. Like every pack, each is off until a suite names it. `lifecycle-definition` reads versions 2 and 3 of agentic-lifecycle's format.
- Short answers for agents: `verify run` limits its text and counts what it leaves out, `--quiet` says nothing when all is well, and `--full` prints everything. A test holds the length of each answer.
- The benchmarks, with the architecture's bounds as gates.
- The pack author's guide and a template.
- The pack interface is 1.2, with the surface `commits`: what a push sends, commit by commit, and with `--history` every commit that the clone has. `--push` takes the remote and its address, so the event comes before it. No run follows git's replace refs and grafts any more, as they show another history than the one that is sent.
- `disclosure` looks through all that a push sends, reads its private terms from plain lists, and holds commits to the names and time zones that a list allows. A regular expression among the terms now starts with `re:`. A finding can name what the command must not print (`hides`).
- The pack `readings`: a push waits until each reader that a team names has left a note of git on each commit. No run passes where git copies such notes to changed commits by itself. A check of any pack can see the notes that it names.
- `licences` can ask for the version at which each licence was read (`versions`), and then reads lock files too.
- The pack `test-reports`: a report of tests shows no more skipped tests, and no fewer that ran, than a team allows.
