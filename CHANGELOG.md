# Changelog

Versions follow [Semantic Versioning](https://semver.org). While the version is 0.x, any interface may change.

## 0.1.0a1, not released yet

- The core: the check interface, the combinators and their laws, suites from `verifier.toml`, packs found by path or by entry point, and the command `verify`.
- The harness protocol and the command `verify decide`: an agent's messages and tool calls are judged before and after they happen.
- `verify serve` stays running and answers one event after another, a tool call in about a millisecond. A check that crashes or never ends costs one answer.
- The pack interface is 1.1: checks can read the surface `tool`, and `when = { tool = ... }` is a guard by the tool's name. A pack that states 1.0 still loads.
- The pack interface is 1.2: `agent_verifier.shell` finds every command that a line for the shell can run, also behind `sudo`, `find -exec`, `$(...)` or `sh -c`.
- What `verify run` does too: a check that breaks keeps the findings that it already gave, a finding that is not made as it should be is a fault of its check, and a guard is not asked when no check under it reads the input.
- The level `ask` means that a person must agree. The design said before that the agent must confirm.
- A third outcome beside pass and fail: "could not check". It is never a pass.
- Six packs: `licences`, `disclosure`, `git-safety`, `plans`, `guidance` and `records`. Each is off until a suite names it.
- Short answers for agents: `verify run` limits its text and counts what it leaves out, `--quiet` says nothing when all is well, and `--full` prints everything. A test holds the length of each answer.
- The benchmarks, with the architecture's bounds as gates.
- The pack author's guide and a template.
