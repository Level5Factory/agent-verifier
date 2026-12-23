# Changelog

Versions follow [Semantic Versioning](https://semver.org). While the version is 0.x, any interface may change.

## 0.1.0a1, not released yet

- Reading, kinds and types (V3). `agent_verifier.read` reads a unified diff into the parts of a change, each line at its own number. Lines end at a newline alone; renames, copies, mode changes and binary patches whose content the diff does not show are named as unread, the signature of `git format-patch` is read, and text that holds no unified diff is refused, as are a diff cut short, a file changed twice (a series of patches), hunks that overlap, what `diff -r` says of a file without showing it, and a `Binary files differ` line that names no file; paths with no prefix or another one (`--no-prefix`, `diff.mnemonicPrefix`, the reversed prefixes of `git diff -R`, a quoted name after a rename) are read. A copy's source may be changed in the same diff (`git diff -C`), the files that `diff -ruN` adds or deletes are read as added or deleted, and a patch's message is not read as a diff. The tree of a change read from a diff holds only the files that exist after it. A message cut into more than 2,000 items is refused rather than cut short, and nothing in a run uses the types yet. `agent_verifier.kinds` cuts a message into items at its headings, each with the kind its tag declares, in a syntax that is a setting: with none set, no kind is declared. Packs declare the types of kinds (`Pack.types`, interface 1.3), and a type that refines another keeps its fields. The core declares no type and no tag syntax. A synthetic corpus of recorded inputs is read into the model in the tests.
- A survey of comparable tools, standards and harnesses' hook points (V19, `docs/SURVEY.md`), each with its licence read at a named commit, except Cursor and GitHub Copilot (not read) and Claude Code's hook points (from its documentation). It sets the order of V16's adapters.
- The core: the check interface, the combinators and their laws, suites from `verifier.toml`, packs found by path or by entry point, and the command `verify`.
- The harness protocol and the command `verify decide`: an agent's messages and tool calls are judged before and after they happen.
- `verify serve` stays running and answers one event after another, a tool call in about a millisecond. A check that crashes or never ends costs one answer.
- Checks can read the surface `tool`, and `when = { tool = ... }` is a guard by the tool's name. A pack that states 1.0 still loads.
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
- `disclosure` finds a term in many more spellings, in encoded text and in archives, and the new check `disclosure.keys` finds keys and tokens of well-known services. A push with a file that nobody could read, such as a picture, is now refused until `seen` names it: before, that was a warning. So is a text that holds a picture or an archive in base64. What other packs say shows `(hidden)` in the place of a term or a key: a check can say what no log may show (`hide`).
- `disclosure` puts a word together again that a mark, a program, a log or a patch divides, and knows the keys of about 30 more services. In a list, `owner:` stands for each repository of an owner, but for those that a line with `public:` names. The verifier also runs as plain files, with Python alone.
- A push also shows its options, the commits of a branch that the destination refuses while another goes out, the new name of a file that only moved, and a text in about 40 other encodings.
- A pre-push hook in which git names nothing to push ends with 0, and no longer with 4, where the destination has all that the command of the push names.
- A requirements file is no longer covered by a lock file beside it in `licences.versions`, because pip does not read that lock file.
- `only = "new"` in a suite leaves out what its checks would also have said before the change, and counts it. In Python it is the combinator `new`.
