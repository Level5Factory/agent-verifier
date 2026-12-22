# Packs: the ones here, and how to write one

The core holds no check. A pack holds checks, and runs only when a suite in `verifier.toml` names it.

## 1. Use a pack

```toml
# verifier.toml, at the top of your repository
[pack.licences.settings]
packages = { PyYAML = "MIT", "npm:react" = "MIT" }
modules = { yaml = "PyYAML" }

[pack.guidance]
level = "enforce"

[suite.pre-merge]
all = ["licences", { when = { path = "**/*.md" }, run = "guidance" }]

[suite.pre-push]
all = ["git-safety"]
```

```sh
pip install ./agent-verifier ./agent-verifier/packs/licences     # until the first release, from a clone
verify run pre-merge                    # what this branch adds to main
verify run pre-merge --all              # every file
verify run reply --message draft.md     # a text about to be sent
verify test                             # the fixtures of the packs in use
```

As git's pre-push hook, in `.git/hooks/pre-push`:

```sh
#!/bin/sh
exec verify run pre-push --push
```

`src/agent_verifier/config.py` describes every key at its top.

| Exit code | Meaning |
| --- | --- |
| 0 | pass |
| 1 | a finding at the level `enforce`, or at the one that `--fail-on` gives |
| 2 | wrong use, or a configuration that cannot be used |
| 3 | could not check: a check broke, or none of them reads this kind of input |
| 4 | nothing is configured, so nothing was checked |

Whatever holds a merge or a push back must accept 0 alone. An agent's hook may let work go on after 3 and 4, and must say so.

## 2. The packs here

Each is a distribution of its own under `packs/`. The top of its module says what each check does.

| Pack | Checks | Settings | Where it comes from |
| --- | --- | --- | --- |
| `licences` | `licences.dependencies`, `licences.imports`, `licences.notices` | `allowed`, `packages`, `modules`, `own`, `sources`, `exclude` | the maintainers' own check, rewritten |
| `disclosure` | `disclosure.terms` | `terms`, `required`, `show`; the private terms come from files that `AGENT_VERIFIER_DISCLOSURE` names | the maintainers' own check, rewritten |
| `git-safety` | `git-safety.branches`, `git-safety.history` | `protected`, `protected_tags`, `direct`, `roots` | the maintainers' own check, rewritten |
| `plans` | `plans.needs`, `plans.goals`, `plans.issues` | `files`, `documents`, `goal`, `outside` | the maintainers' own check, rewritten |
| `guidance` | `guidance.references`, `guidance.losses`, `guidance.prose` | `documents`, `past`, `shortest`, `intended`, `sentence`, `passage`, `words` | [prompt-engineering](https://github.com/Level5Factory/prompt-engineering) at `61382a2`: `verify.py`, `probe.py` and `prose_scan.py`, rewritten |
| `records` | `records.totals`, `records.numbering`, `records.copies` | `documents`, `totals`, `series`, `copies` | the same, `verify.py`, rewritten |
| `lifecycle-definition` | `lifecycle-definition.steps`, `lifecycle-definition.flow`, `lifecycle-definition.core-rules`, `lifecycle-definition.artifacts`, `lifecycle-definition.permissions`, `lifecycle-definition.policy`, `lifecycle-definition.references`, `lifecycle-definition.adoption` | `files`, `adoption` | [agentic-lifecycle](https://github.com/Level5Factory/agentic-lifecycle) at `54e1283`: `validate_lifecycle.py`, ported |

Known limits:
- `licences` reads no licence itself. It holds a project to the licences that someone read and wrote down, and it does not notice when a new version changes its licence.
- `disclosure` finds the terms it is given. It cannot see that a text resembles something private.
- `git-safety` runs in the clone that pushes, so whoever skips the hook skips the check. It does not read an agent's shell commands yet (V6).

## 3. Write a pack

1. Copy `templates/pack/`, and put your pack's name in place of `my-pack` and `my_pack`.
2. Write the checks. A check is a function from an `Input` to its `Finding`s. It reads no file and runs no command: what it needs is in the input. `src/agent_verifier/model.py` describes the records.
3. Name each check `<pack>.<rule>`, and give it:
   - the surfaces it reads: `change`, `push` or `message`;
   - its level: a new rule starts at `SHADOW` or `WARN`, until its false alarms are known;
   - `needs`, if it must see files that a change leaves alone.
4. List every setting with its default. A value must have the type of its default, and an unknown setting is refused.
5. Give every check a fixture that it must find something in, and one that it must not. `verify test` fails on a check that no fixture makes fail.
6. Keep the pack in your repository with `path = "..."` under `[pack.<name>]`, or install it: the entry point in `pyproject.toml` makes it known.

A check that cannot do its work raises an exception. The run then ends as "could not check", which is never a pass.

**Versions.** A pack states the version of the interface it was written for, now `(1, 0)`. It loads on the same major version, from that minor version on. While the core is at 0.x the interface may still change, above all when the rule language (V4) arrives.
