# Packs: how to use one, and how to write one

The core holds no check. A pack holds checks, and runs only when a suite in `verifier.toml` names it.

## 1. Use a pack

```toml
# verifier.toml, at the top of your repository
[pack.spelling]                     # an installed pack needs no path
level = "enforce"

[pack.my-pack]                      # a pack kept in this repository
path = "tools/my_pack"
settings = { words = ["NAME", "DATE"] }

[suite.pre-merge]
all = [
  "my-pack",
  { each = "part", run = { when = { path = "**/*.md" }, run = "spelling" } },     # the Markdown files alone
]

[suite.reply]
all = ["my-pack"]
```

`spelling` stands for any pack that you installed. This repository ships none yet. `when` alone decides only whether its pack runs, and the pack then sees everything that changed. `each = "part"` around it hands over one file at a time.

```sh
verify run pre-merge                    # what this branch adds to main
verify run pre-merge --all              # every file, without commit messages and the branch's name
verify run reply --message draft.md     # a text about to be sent
verify decide                           # one step of an agent, such as a tool call, as JSON (PROTOCOL.md)
verify test                             # the fixtures of the packs in use
verify --config ../trusted run pre-merge     # verifier.toml and its packs from another folder
```

For a suite named `pre-push`, as git's hook in `.git/hooks/pre-push`:

```sh
#!/bin/sh
exec verify run pre-push --push
```

`src/agent_verifier/config.py` describes every key at its top.

A change is read as it stands, with what is not committed yet. So commit or put aside what is not part of it, before the answer decides a push or a merge. On a build server, where HEAD is detached, give the branch's name with `--branch`.

| Exit code | Meaning |
| --- | --- |
| 0 | pass |
| 1 | a finding at the level `enforce`, or at the one that `--fail-on` gives |
| 2 | wrong use, or a configuration that cannot be used |
| 3 | could not check: a check or the verifier itself broke, or no check reads this kind of input |
| 4 | nothing was checked, because nothing is configured or the input is empty |

`verify decide` ends with 0 whenever it gives a decision, and that may be `deny`. Read the decision, not the code.

Whatever holds a merge or a push back must accept 0 alone. What an agent's harness does without a decision is in [`PROTOCOL.md`](PROTOCOL.md), section 3.

An empty input is never a pass, because whatever was to write it may have failed: a text without a word, a branch that adds nothing, a push that names no ref. Git makes such a push when all is up to date, and with this hook it then says that the push failed, though there was nothing to push.

A file that is not UTF-8 text, is larger than 4 MB or is kept by Git LFS, a link and a submodule are not checked. The output names each one, and the run can still pass.

## 2. Write a pack

1. Copy `templates/pack/`, and put your pack's name in place of `my-pack` and `my_pack`.
2. Write the checks. A check is a function from an `Input` to its `Finding`s. It reads no file and runs no command: what it needs is in the input. `src/agent_verifier/model.py` describes the records.
3. Name each check `<pack>.<rule>`, and give it:
   - the surfaces it reads: `change`, `push`, `message` or `tool`, which is a tool call of an agent ([`PROTOCOL.md`](PROTOCOL.md) shows what it holds);
   - its level: a new rule starts at `SHADOW` or `WARN`, until its false alarms are known;
   - `needs`, if it must see files that a change leaves alone. The check then gets them as parts whose `before` equals their text, and no other check gets them.

   A file that could not be read is named in the input's `unread`, and not among its parts. A check that is about such a file finds nothing in it, so it should say so, with a finding or an exception.
4. List every setting with its default. A value must have the type of its default, and an unknown setting is refused.
5. Give every check a fixture that it must find something in, and one that it must not. `verify test` fails on a check that lacks either one.
6. Keep the pack in your repository with `path = "..."` under `[pack.<name>]`, or install it: the entry point in `pyproject.toml` makes it known.

A check that cannot do its work raises an exception. The run then ends as "could not check", which is never a pass.

**Versions.** A pack states the version of the interface it was written for, now `(1, 1)`, which added the surface `tool`. It loads on the same major version, from that minor version on. While the core is at 0.x the interface may still change, above all when the rule language (V4) arrives.
