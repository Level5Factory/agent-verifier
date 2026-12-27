# Packs: how to use one, and how to write one

The core holds no check. A pack holds checks, and runs only when a suite in `verifier.toml` names it.

## 1. Use a pack

```toml
# verifier.toml, at the top of your repository
[pack.guidance]                     # an installed pack needs no path
level = "enforce"

[pack.my-pack]                      # a pack kept in this repository
path = "tools/my_pack"
settings = { words = ["NAME", "DATE"] }

[suite.pre-merge]
all = [
  { only = "new", run = "guidance" },                                            # without what main has too
  { each = "part", run = { when = { path = "**/*.md" }, run = "my-pack" } },     # the Markdown files alone
]

[suite.reply]
all = ["my-pack"]
```

`when` alone decides only whether its pack runs, and the pack then sees everything that changed. `each = "part"` around it hands over one file at a time. A check that compares files, as `guidance.losses` does, needs them together.

`only = "new"` is for a pack that finds much in what is there already. When one of its checks finds something in a change, it looks once more, at the files as they were where the branch left `main`. What it also said there is left out: the same words about the same text of the same file, at a line with the same text. The last line counts how much that is, and `--format json` lists it under `known`.

- A line can move. Once it is edited, or its file renamed, its old fault counts again. A finding that names no line always counts.
- What is about a commit, the branch, a folder or a file that `main` does not have always counts, and a check that could not finish still ends as "could not check". So does one that could not finish on the old files: then all that it finds counts.
- It works on a change alone: with `--all`, on a push and on a message, everything counts.
- Only a finding of which its check names the line and all of the text that it is about can be an old one (section 2). Here that is a path that leads nowhere and a long sentence (`guidance`), a total and a number of a series (`records`), and a package, an import and a licence tag (`licences`). For each package or module, `licences` has one finding in a file, however often the file names it.
- All else counts each time: what is about a whole file or compares two, what names the first of several, and a file that nobody can read. A new fault could hide behind such an old one.

```sh
pip install ./agent-verifier ./agent-verifier/packs/guidance     # until the first release, from a clone
verify run pre-merge                    # what this branch adds to main
verify run pre-merge --all              # every file, without commit messages and the branch's name
verify run reply --message draft.md     # a text about to be sent
verify run pre-push --history           # every commit of the branches and tags that this clone has
verify decide                           # one step of an agent, such as a tool call, as JSON (PROTOCOL.md)
verify serve                            # the same for one step after another, without a start for each
verify test                             # the fixtures of the packs in use
verify test my-pack --damaged           # the same fixtures, and damaged ones (section 2)
verify --config ../trusted run pre-merge     # verifier.toml and its packs from another folder
```

For a suite named `pre-push`, as git's hook in `.git/hooks/pre-push`:

```sh
#!/bin/sh
exec verify run pre-push --quiet --push "$@"
```

A check that reads the surface `push` gets what the push does to each branch and tag. One that reads `commits` gets what the push sends, each commit by itself: what one commit adds counts even where a later one takes it out, because git keeps it. For that, the verifier asks the destination which commits it has. If others have pushed there since your last `git fetch`, it can take some of theirs for yours, and says so beside what it finds. Git tells a hook nothing about the options of a push (`-o`), nor about a branch that the destination refuses while another goes out, though it sends the commits of that one too, unless it goes over http or https. So the run looks at the `git push` that it runs under, and at `push.pushOption`. Each option comes as a part of the kind `header`, and those commits come with the others. Where the run does not know what the command sends, as with an alias of `git push`, that is each branch and tag that has gone another way than the one there, also one that git leaves alone. Where the system gives the command as one line, as macOS does, all that follows `-o` counts as the text of the option. Windows does not tell the command, so there only the options in git's settings are seen, and nothing of a branch that the destination refuses. Before you make a repository public, use `--history` in a clone that has everything, also the commits of closed pull requests: `git clone --mirror ADDRESS`. Such a clone shows no files, so name the folder of a `verifier.toml` with `verify --config FOLDER`. A push can take the commits of a submodule along (`submodule.recurse`, `push.recurseSubmodules`). It looks at none of those, so give each submodule a hook of its own.

`src/agent_verifier/config.py` describes every key at its top.

A change is read as it stands, with what is not committed yet. So commit or put aside what is not part of it, before the answer decides a push or a merge. On a build server, where HEAD is detached, give the branch's name with `--branch`.

| Exit code | Meaning |
| --- | --- |
| 0 | pass |
| 1 | a finding at the level `enforce`, or at the one that `--fail-on` gives |
| 2 | wrong use, or a configuration that cannot be used |
| 3 | could not check: a check or the verifier itself broke, or no check reads this kind of input |
| 4 | nothing was checked, because nothing is configured or the input is empty. A hook in which git names nothing to push ends with 0 where the destination has all that the command of the push names |

`verify decide` ends with 0 whenever it gives a decision, and that may be `deny`. Read the decision, not the code.

Whatever holds a merge or a push back must accept 0 alone. What an agent's harness does without a decision is in [`PROTOCOL.md`](PROTOCOL.md), section 3.

An empty input is never a pass, because whatever was to write it may have failed: a text without a word, or a branch that adds nothing. A hook is the one exception. Git names no ref there when all is up to date, and it takes any code but 0 for a failure. But a hook gets no line either when another of its commands has read git's lines before. So the run looks at the `git push` that it runs under, with the settings that say what goes out where the command does not, and asks the destination. Where that has all of it, the run ends with 0. It says that nothing was checked, also with `--quiet`.

In any other case it ends with 4: something is missing there or is another commit, the command deletes a ref, nothing here knows what it means, or there is no such command, as in a script of your own. The same holds where git may send a branch to another name than the command gives it, as it does with `remote.<name>.push`, or with `upstream` in `push.default`. Name both there, as in `main:main`. It ends with 2 where the destination does not answer. Windows does not tell the command, so there a push of nothing is refused.

Git's lines can be read only once, so a hook that calls two commands has to hand them to both. One that sends something itself, as Git LFS does, comes last, or it has sent the file before the push is refused:

```sh
#!/bin/sh
lines=$(cat)
printf '%s\n' "$lines" | verify run pre-push --quiet --push "$@" || exit
printf '%s\n' "$lines" | git lfs pre-push "$@"
```

A hook that forgets this is refused at the first push that brings something new. One that takes only some of the lines, as `read` does, is not noticed: the run looks at the refs in those that are left. So call it once, with all of them, and not in a loop over them.

A file that is not UTF-8 text, is larger than 4 MB or is kept by Git LFS, a link and a submodule are not checked. The output counts them and names some, with `--full` it names each one, and the run can still pass. Among the commits of a push or of `--history`, only a file of Git LFS, one larger than 64 MB, a message in an encoding that Python does not know, and a tag's file or folder that no commit holds are left out. A link counts as the path that it holds.

Among those commits, an archive is opened: zip, and so office documents, wheels and the like, tar, gzip, bzip2 and xz, and an archive in an archive four times over. In a zip, a file can be packed with deflate or bzip2. Each file in it comes as a part of its own, such as `menu.zip/soup.md`. What it says beside them, such as a comment or an owner, comes with the archive itself. One that cannot be read to its end, that holds more than it lists or gives a file two names, that keeps data beside its files, whose names or comments are not in UTF-8, or out of which too much comes (more than 10,000 files, more than 64 MB, or more than 4 MB and 50 times its size), comes as `data`, as does any other file that is no text: once for each way to read it, and once with the compressed pieces in it, such as a note in a picture. A word can be found there, though not every one.

A text that a few signs spoil, such as a zero between two names, comes as a text. So does one in another encoding than UTF-8 whose other letters are Latin ones. Nothing says which encoding that is, so the lines with such letters come as `data` too, with the ones beside them, once for each of about 40 that it can be in. Of a very long line, that is only what stands near such a letter. It is no text here where that is too much of a guess: with a word in another script, such as Cyrillic in cp1251, with three or four such letters side by side, with many of them close together in an encoding of DOS or of an old Mac, or with more than 100 KB of such lines. So many readings take time: 300 files of 4 KB in such an encoding, which a push brings for the first time, take about 20 seconds. In a message, and in the name of a file or a branch, each byte that is no UTF-8 comes as the letter that it stands for in Latin-1. Git itself writes the message of a commit so. `disclosure` looks for its terms there too (section 3). A file whose content the destination has already, such as one that was only moved, comes with its new name and no text.

The output is short, because agents read it, and it says what it leaves out. [`COST.md`](COST.md) has the details, and `--quiet` for hooks.

## 2. Write a pack

1. Copy `templates/pack/`, and put your pack's name in place of `my-pack` and `my_pack`.
2. Write the checks. A check is a function from an `Input` to its `Finding`s. It reads no file and runs no command: what it needs is in the input. `src/agent_verifier/model.py` describes the records.
3. Name each check `<pack>.<rule>`, and give it:
   - the surfaces it reads: `change`, `push`, `commits`, `message` or `tool`, which is a tool call of an agent ([`PROTOCOL.md`](PROTOCOL.md) shows what it holds);
   - its level: a new rule starts at `SHADOW` or `WARN`, until its false alarms are known;
   - `needs`, if it must see files that a change leaves alone. The check then gets them as parts whose `before` equals their text, and no other check gets them;
   - `alone=True`, if it judges each part by itself. A push of more than 5,000 commits or 16 MB of files, or with archives that hold very much, comes in pieces, and only such a check gets them. Any other then ends as "could not check", because what it compares could lie in another piece;
   - `notes`, if it looks at notes of git: `leaks/reader` stands for `refs/notes/leaks/reader`. It gets them in `i.notes`;
   - `hide`, if its rule is about words that no log may show. This function takes a list of texts and gives them back with `(hidden)` in the place of such words. What other packs say goes through it before it is printed.

   If a finding can be an old one, which `only = "new"` leaves out, give it its line and `about`: all of the text that it is about, such as the whole sentence and not only its first words. One without them always counts. Leave `about` out where one of these is so:
   - it is about what the change does, and not about the files as they stand. A check that looks at `before`, that asks which files the change touches, or that wants a new line in a changelog says of an untouched file what it would have said of it before;
   - another fault could hide behind it, because the check could not read or understand a file, stops at its first finding, or names one of several.

   To tell which ones are old, a check that found such a one runs a second time, on the files as they were, without commits and a branch. So it must judge by its input alone.

   A file that could not be read is named in the input's `unread`, and not among its parts. A check that is about such a file finds nothing in it, so it should say so, with a finding or an exception.
4. List every setting with its default. A value must have the type of its default, and an unknown setting is refused.
5. Give every check a fixture that it must find something in, and one that it must not. `verify test` fails on a check that lacks either one.
6. Keep the pack in your repository with `path = "..."` under `[pack.<name>]`, which names the folder that holds its `__init__.py`, or install it: the entry point in `pyproject.toml` makes it known.

7. If your checks look at the items of a message, declare the types of their kinds in `types`: `Type('booking', (Field('date', r'\d{1,2} [A-Z][a-z]+'), Field('place', r'^Place: ')))`. A type may refine another (`refines='summary'`), and then holds its parent's fields and its own; it may not declare one of its parent's again. Two packs may not declare one kind. `agent_verifier.kinds.items` cuts a message into items at its headings, each with the kind its tag declares, and the syntax of the tag is a setting (`Tagging`), so take it from your pack's settings: the core knows none, and declares no type. For now nothing in a run uses these types: a suite loads without looking at them, and a check gets only its input. `agent_verifier.ext.types_of` merges the types of the packs it is given, and refuses two that declare one kind, a refinement of a kind that no type declares, and a form that is no pattern.

A check that cannot do its work raises an exception. The run then ends as "could not check", which is never a pass.

A check that is told by a setting which files to read has looked at nothing when no such file is there, so it raises one too: `if not any(there(i, s['documents'])): raise LookupError(...)`. `there`, from `agent_verifier.match`, knows that a folder is no file, and that a file which the change deletes is gone. It takes a link or a submodule of that name for a file. This holds for the surface `change` alone, where `i.tree` names every file of the repository. On `commits` it names only what these commits change, and most pushes leave your documents alone, so raise nothing there.

**Try the fixtures damaged.** `verify test my-pack --damaged` takes the fixtures that you have, damages them, and asks three questions of each check. You declare nothing for it. Each fixture is tried with its own settings and the defaults of the pack, and not with those of your `verifier.toml`.

| What it tries | What it reports |
| --- | --- |
| A setting that names files, such as `documents`, names one that is not there, only a folder, or only a file that the change deletes. A setting names files if a text in it, however deep, fits the name of a file in the fixture | a problem, if the check then loses what it found and says nothing. It is only something to look at if the check does not read such a file in a fixture that passes: the setting may name files that should not be there at all, and then silence is right. Asked only of the surface `change` |
| A file in which the check finds something cannot be read | something to look at, if the check says nothing about it. The run names such a file itself, so this is a fault only in a check that is about that very file |
| A long run of one sign stands somewhere in a text, as it is now or as it was before the change. Tried are a space, a line's end, `x`, `A`, `0`, common punctuation, a few pairs such as `a.`, the other punctuation of the text itself, and one of its letters beyond a to z | a problem, if the check needs more than a second for it, or if a run of 3,000 signs adds eight times as much time as a quarter of it, and longer ones do so too. The cause is mostly a regular expression that begins again at each sign |

There are many slow texts, so they stop after 20 seconds for each pack, or after what `--seconds` gives. All checks get the same share of it, and the order is the same each time. A check gets no more of them after its first problem, so try again once that is repaired. The command says how many it did not try, and which questions it could not ask. No fixture leads to the first one for a check that no setting sends to a file, or for a setting that changes nothing in what the check finds. Nor can it ask that one if the pack refuses the other name, or makes no such check with it.

| Exit code | Meaning |
| --- | --- |
| 0 | no problem. Something to look at, a question that could not be asked and texts that were left over change nothing here |
| 1 | a problem, or a fixture that fails |
| 3 | no problem, but a pack was asked nothing, or some check was tried with no slow text although its fixtures have some. That is so on Windows, where nothing can stop a check |

Without a problem a check can still be wrong. The command tries only what your fixtures lead to, and it doesn't know what the check should find. It sees no slowness that begins only beyond a few thousand signs, that needs another sign or word than those above, or two runs at once. A check that works in a thread of its own, or that catches every exception for ever, can't be stopped, and the command then hangs with it.

**Versions.** A pack states the version of the interface it was written for, now `(1, 5)`. `(1, 1)` added the surface `tool`, `(1, 2)` the surface `commits` and the notes of git, `(1, 3)` the types that a pack declares (`Pack.types`, section 2), `(1, 4)` the text that a finding is about (`about`) and `match.there`, and `(1, 5)` the reader of shell commands, `agent_verifier.shell`. It loads on the same major version, from that minor version on. While the core is at 0.x the interface may still change, above all when the rule language (V4) arrives.

## 3. The packs here

Each is a distribution of its own under `packs/`. The top of its module says what each check does. Of these, only `disclosure` reads an agent's tool calls, so for any other rule on them you need a pack of your own.

| Pack | Checks | Settings | Where it comes from |
| --- | --- | --- | --- |
| `licences` | `licences.dependencies`, `licences.imports`, `licences.notices`, `licences.versions` | `allowed`, `packages`, `versions`, `modules`, `own`, `roots`, `sources`, `exclude` | the maintainers' own check, rewritten |
| `disclosure` | `disclosure.terms`, `disclosure.keys`, `disclosure.people` | `terms`, `required`, `seen`, `samples`, `show`; the private terms come from lists that `AGENT_VERIFIER_DISCLOSURE` names | the maintainers' own check, rewritten; the form of the lists and how words are matched: [common-agent-infrastructure-operations](https://github.com/Level5Factory/common-agent-infrastructure-operations) at `d2ed3c3`, `tools/leaks.py` |
| `git-safety` | `git-safety.branches`, `git-safety.history` | `protected`, `protected_tags`, `direct`, `roots` | the maintainers' own check, rewritten |
| `readings` | `readings.done` | `by`, `says` | the maintainers' own rule, written new |
| `plans` | `plans.needs`, `plans.goals`, `plans.issues` | `files`, `documents`, `goal`, `outside` | the maintainers' own check, rewritten |
| `guidance` | `guidance.references`, `guidance.losses`, `guidance.prose` | `documents`, `past`, `shortest`, `intended`, `sentence`, `passage`, `words` | [prompt-engineering](https://github.com/Level5Factory/prompt-engineering) at `61382a2`: `verify.py`, `probe.py` and `prose_scan.py`, rewritten |
| `records` | `records.totals`, `records.numbering`, `records.copies` | `documents`, `totals`, `series`, `copies` | the same, `verify.py`, rewritten |
| `test-reports` | `test-reports.counts` | `skipped`, `least` | the maintainers' own rule, written new |
| `lifecycle-definition` | `lifecycle-definition.steps`, `lifecycle-definition.flow`, `lifecycle-definition.core-rules`, `lifecycle-definition.artifacts`, `lifecycle-definition.permissions`, `lifecycle-definition.policy`, `lifecycle-definition.references`, `lifecycle-definition.practices`, `lifecycle-definition.prompts`, `lifecycle-definition.adoption` | `files`, `adoption` | [agentic-lifecycle](https://github.com/Level5Factory/agentic-lifecycle) at `a07e4d3`, `ca3f4dd` and `cefe22d`, `MIT OR Apache-2.0`: `validate_lifecycle.py`, ported |

The three files that `guidance` and `records` come from left prompt-engineering shortly before it took its licences, in `3a9c081`. What is taken from them, and the maintainers' own checks behind `licences`, `disclosure`, `git-safety` and `plans`, are published here under `MIT OR Apache-2.0` with the permission of their owner (#45). common-agent-infrastructure-operations is a public repository under the same licences. The tests of `lifecycle-definition` use the structure of agentic-lifecycle's own life cycle, which is public under the same licences, rather than an invented one, because the planted faults were written for it.

**A list for `disclosure`.** Keep it in a private repository, as a text file with one term on each line, and name it in the hook. Whoever has no list gets "could not check" and never a pass, unless `required` is off, whatever `terms` holds.

```sh
#!/bin/sh
AGENT_VERIFIER_DISCLOSURE=/path/to/private-terms.txt exec verify run leaks --push "$@"
```

`leaks` is a suite of its own here, because whoever has no list could not push with it. The hook looks for terms only if the suite that it names holds `disclosure`:

```toml
[suite.leaks]
all = ["disclosure"]
```

This is a list:

```text
# a comment, on a line of its own
Blue Heron
re:\bhx-\d+
zone:+0000
author:.* <.*@kitchen\.example>
private:kitchen/recipes
owner:kitchen
public:kitchen/menu
```

The second term is a regular expression. `zone:` and `author:` say who may make a commit or a tag, as its author, committer or tagger. They do not look at a `Co-authored-by:` in the message. `private:` names a repository that may hold the terms. `owner:` stands for each repository of that owner, also one that is newer than the list, but for those that a line with `public:` names. It is found in a text, also in a path such as `kitchen/soup.md`, but not as `@kitchen/soup`, not in the names of files and branches, not in what git writes for a merge, such as `from kitchen/add-bread`, and not in a home folder such as `/home/kitchen/soup` or a version such as `Kitchen/2.0`. A line can start as in a list, with `- `, and stand in quotes, but it holds one term only: a line with `; ` or a tab in it is refused. A finding says "list 1, line 2" and not the term, as a log may be public. What other packs say is searched for the terms and for keys as well, and shows `(hidden)` in their place. In a suite of the event `before-tool`, the same check reads what an agent gives to a tool, such as a post: name the tools with a guard ([`PROTOCOL.md`](PROTOCOL.md)), or it also stops work that stays inside.

A term stands for more than its own letters, and so does a text:

- **Other spellings.** `Blue Heron` is also `blue-heron`, `getBlueHeron`, `B l u e  H e r o n`, a word that a hyphen or a quote divides at the end of a line, the same with accents, invisible signs or letters of another script that look alike, `B1ue Her0n` and `Heron, Blue`. A term such as `kitchen/recipes` is also found where a setting or a command names the two apart, one right after the other, as in `--owner kitchen --repo recipes` or `{"name": "recipes", "owner": "kitchen"}`. `Grüne Äpfel` is also `gruene aepfel`. Up to 60 signs that are no letters can stand between two of its words, a row of spaces being one of them, but no end of a sentence, unless a word before the last one is short, as in `Sea Heron`. It is not found as a part of a longer word, so `Blue Herons` needs a line of its own.
- **Short terms.** They get fewer spellings, because more would fit too much: digits for letters from eight letters on, or from four where it stands alone and none of its words is a hexadecimal number or one such as `sha1` and `l10n`, a name such as `getOsprey` from five, and one such as `myWrenPlan` or `wren12` from four, if the term is one word in plain letters and no hexadecimal number, and a small letter follows the next capital, unlike in `WrenAPI`, a word spelled out or put together from four, or from five where the end of a line cut it. In a term of three letters or fewer, each sign counts.
- **Encoded text.** Each text is read once more without the marks of pages, office documents, TeX and RTF, and with the escapes of addresses, pages, mails, terminals and code as what they stand for. A word is put together again where a mark stands in it, as in `Blue He**ron**`, where a program joins it from two strings, where a log, a listing or a patch divides it, and where a line ends in it that has 60 signs or more and is as long as the ones beside it. What is written in it in base64 or as a row of bytes, on the base 16 or 10, is read too, as are the dump of a file as `xxd`, `hexdump` and `od`, with a place in each row, print it on the base 16, a file in a patch of git and a drawing in a link to PlantUML, also where gzip, zlib or deflate made it smaller. A text can be packed in another one nine times. Where it goes deeper, or more than 1 MB comes out, and more than ten times the text, the rest is not read: a push is refused for it, and anything else ends as "could not check".
- **Other encodings.** In a message, in the name of a file or a branch and in who made a commit, a term with other letters than those of ASCII is also found as 64 encodings write it, such as GBK, EUC-KR and KOI8-R: as it stands in the list, or in small letters, in large ones or with capitals. `codes.py` names them. That is not so for a regular expression, nor for a term so short that it can come together by accident or be a word of another language in UTF-8: one that takes fewer than three bytes there, one of three with a letter of ASCII among them, mostly one of four with three such letters, as `Łaba` has, and a few whose bytes are letters of one script in UTF-8.
- **Every place that goes out.** That is a file and its name, also in an archive, the name of a branch or tag, a message, and who made a commit.
- **Keys.** `disclosure.keys` needs no list. It finds keys and tokens by the form that well-known services give them, private keys, and addresses with a password in them. `keys.py` has a row for each. It leaves alone a password that says it is one, such as `my-secret-pw`, that starts with `$`, or that holds a sign such as `/`, `:` or `(` as it is. The same goes for one of fewer than 8 signs, with fewer than 6 different ones, or of only small letters, only capitals or only digits, whether or not `-` or `_` stands between them. But at a server that is not on this computer or beside it, such as `db.kitchen.dev`, each one with 8 signs and 6 different ones counts, `postgres` too, unless it is a word in the place of one, such as `password` or `GITLAB_TOKEN`, ends like one, as `soup-key` does, or holds a word such as `your`, `change`, `mask` or `example`. Name any other invented one, as in a guide, under `samples`: the password or key alone, or the text that holds it. Of a private key, that is all of it, as many begin with the same line.
- **What nobody could read.** A push is refused for a file that is neither text nor an archive that opens, such as a picture, and for a text that holds a picture, a sound, a PDF, a font, a program or an archive in base64. `disclosure.terms` and `disclosure.keys` both say so, as `disclosure.unread`, and a run names each file once. Where a list says that the destination may hold its terms, it is a warning. Look at the file yourself, what it says of its place and author too, and name it under `seen`:

```toml
[pack.disclosure.settings]
seen = ["assets/**", "report.docx/word/media/*"]        # the second is in an archive
```

**As plain files.** But for `lifecycle-definition`, which needs PyYAML, no part here needs anything but Python 3.11 or newer. So a hook or a workflow can also run a copy at a commit that you know, with nothing installed. Copy the folder `src/agent_verifier` and the inner folder of each pack beside a `verifier.toml` that names it:

```toml
[pack.disclosure]
path = "agent_verifier_disclosure"      # beside this file

[suite.leaks]
all = ["disclosure"]
```

```sh
PYTHONPATH=/path/to/copy python3 -P -S -m agent_verifier --config /path/to/copy run leaks --push "$@"
```

Keep `LICENSE-MIT` or `LICENSE-APACHE` with it. `-P` and `--config` take the verifier and its packs from the copy and not from the folder that is checked, so a change cannot loosen its own check.

**The proof that somebody read it.** A program finds the terms on a list, and only a reader sees that a text gives something away. `readings` holds a push until each reader that `by` names has left a note on each commit, in git itself:

```toml
[pack.readings]
settings = { by = ["leaks/author", "leaks/reader"] }

[suite.going-out]
gate = ["disclosure", "readings"]
```

```sh
# after one reading of all that goes out
for commit in $(git rev-list origin/main..HEAD); do
  git notes --ref=leaks/reader add -m "nothing found, claude/soup too" "$commit"        # with -f it replaces one that is there
done
```

- Each line of a note is "nothing found", alone or with the names of branches and tags, as in "nothing found, claude/soup, v1 too". Any other word may tell of a fault, so with it the note no longer counts.
- A note belongs to one commit. Whatever changes the commit takes the note away, so only what is new is read again. After a rebase that changed nothing, as `git range-diff` shows, `git notes --ref=leaks/reader copy OLD NEW` is enough. Git can copy such notes by itself, also to a commit that says something else: no run passes while the setting `notes.rewriteRef` or the variable `GIT_NOTES_REWRITE_REF` says so.
- The name of a branch or tag goes out too, so the note on its last commit has to name it. A tag with a message is an object of its own, so it needs its own note: `git notes --ref=leaks/reader add -m "nothing found, v1 too" v1`.
- A text goes by its own id: `git notes --ref=leaks/reader add -m "nothing found" "$(git hash-object draft.md)"`, then `verify run going-out --message draft.md`. Where the file has the line ends of Windows, the finding names the id to use.
- In a `gate` nobody is asked to read what the first pack refuses anyway.
- Git keeps notes in the clone, and a push takes them along only if it is told to. With `--history`, a suite with `readings` leaves the readers' notes out for all its packs, and `verify run leaks --history` looks through them too.

**The version that a licence was read at.** A new version can come under another licence. With `versions = true`, `licences` asks again at each new version, and it also asks for the packages that only a lock file names:

```toml
[pack.licences.settings]
versions = true

[pack.licences.settings.packages]
soup = { licence = "MIT", version = "1.2.0" }
"npm:tidy" = { licence = "ISC", version = ["1.0.0", "2.1.3"] }
"https://git.example/stew" = { licence = "MIT", version = "9f2c0e1d5b7a4c3e8f6071829304a5b6c7d8e9f0" }
salt = { licence = "MIT", version = "*" }
pepper = { licence = "MIT", version = ">=1.2, <2" }
```

- The version in use is the one in `uv.lock`, `poetry.lock`, `Cargo.lock`, `package-lock.json` or `npm-shrinkwrap.json`, or a pin in a Python manifest: `soup==1.2.0`, or in Poetry's own tables also `soup = "1.2.0"`. Without a lock file, a manifest that asks for the package more than once has to pin it each time.
- A lock file counts for the manifests in its own folder and in those below it, but not for a requirements file, because pip reads no lock file: pin the versions there. One that covers a project outside its folder does not count for that one.
- Nothing here compares a lock file with its manifest. After a change of the manifest, have the tool write the lock file again.
- These lock files are refused, as nothing here reads them: `pdm.lock`, `Pipfile.lock`, `pylock.toml`, `pylock.*.toml`, `*.py.lock`, `yarn.lock`, `pnpm-lock.yaml`, `bun.lock` and `bun.lockb`. No other kind is noticed.
- A package that comes from a git repository or another address goes by the address in the lock file. The version of one from git is the commit. An address in a manifest that names its commit or its file is recorded with `version = "*"`, as another commit or file is another address.
- A folder in the repository that is a package too is compared only if `packages` names it.
- `"*"` stands for any version. A library that takes a range of versions and keeps no lock file has to say so.
- A range is a decision for each version in it, also for those to come, such as all versions before the one with another licence. Its bounds are `<`, `<=`, `>` and `>=`, each with numbers and dots alone. Whatever else is not one version, such as `^1.2`, `1.*` or `1.x`, is refused as a setting, also without `versions`. A version outside the range asks for a new reading, and so does one that is not of numbers and dots alone, such as `1.5rc1`: write that one beside the range, in a list. A range still needs a lock file or a pin, which say the version in use, and a package from an address takes none.

**How many tests were skipped.** A run of tests can be green although most of them were skipped. `test-reports` counts them in the report that the test runner writes:

```toml
[pack.test-reports]
settings = { skipped = 5, least = 300 }        # at most 5 skipped, and at least 300 that ran

[suite.tests]
all = ["test-reports"]
```

```sh
pytest --junitxml=report.xml
verify run tests --message report.xml          # several reports count together
```

It reads JUnit XML, which most test runners can write. Whatever is no such report ends as "could not check", so give it a suite of its own.

A check that is told nothing to look for never passes for one that looked:
- `records.numbering`, `records.copies` and `git-safety.history` exist only where `series`, `copies` and `roots` say what to look at, `licences.versions` only with `versions`, and `git-safety.branches` only where something is protected. `lifecycle-definition.adoption` exists only where `adoption` names the project's adoption record.
- A setting that can match nothing is refused, such as `./docs/*.md` for a file or `refs/heads/main` for a branch.
- A run ends as "could not check" when `disclosure` has no list of private terms, when a file that `files` or `adoption` names for `lifecycle-definition` is not there or the life cycle has a core rule that the pack does not know, when `by` names no reader for `readings`, when `guidance` finds no file named as `documents` says and `records` none that it can read, when `licences.notices` finds none named as your own `sources` say, unless these hold all the usual patterns too, which are meant for every project, and when `plans` has no `files`, a pattern that matches none, documents in which no row is a goal, or a plan with no goals at all. For such a plan, name `plans.needs` and `plans.issues` in the suite.

Known limits:
- `licences` reads no licence itself. It holds a project to the licences that someone read and wrote down, and it notices a new version only with `versions`. It reads the manifests that the top of its module names, and no other kind. In `pyproject.toml` it reads the standard tables, the files that setuptools takes a list from, and each list or table under `tool` whose name ends in `dependencies`, as those of poetry, pdm, uv and hatch do, but none for constraints. It sees what a dependency itself depends on only with `versions`, in a lock file. Where npm's `overrides` send a package to a file at another address, only `licences.dependencies` tells you, so do not run `licences.versions` alone. No manifest tells the version of a module that is imported and named nowhere, so nothing asks again for that one. A package that is taken from an address, such as a git repository, is judged by that address, so `packages` has to name it so. Any other name stands for the package of that name on the usual index: `licences` does not see an option or another file that says otherwise, such as `--index-url`, `.npmrc` or a catalogue of pnpm. It also does not look at a constraint file (`-c`), which installs nothing, though it can change where a package comes from.
- `licences.imports` reads import statements only. It takes a module for the project's own when Python could find it from a folder above the file that imports it, or from the folders that `roots` names there. It cannot see into a link or a submodule of the module's name, and takes it for the project's own too. It reads a file with Python's own parser, which is slow on a name of many thousand parts (`a.a.a.` and so on), so it reads a file with a name of a thousand parts line by line.
- `plans` holds each plan on its own, so keep a plan in one file. Two that divide the goals of one document between them are each told of the goals that the other covers.
- `records.totals` knows lines such as "12 tests: 9 passed, 1 failed, 2 skipped". It leaves a line alone that goes on with a part of a kind it does not know. Neither `totals` nor `series` tells you that its pattern fits no line.
- `licences.notices` finds a notice by the full name of its licence, such as "GNU General Public License", and not by "GPL" alone. It reads a licence tag to the end of its line or its comment, as SPDX does, so the tag holds the expression and nothing else. For a source file that cannot be read, `licences.notices` and `licences.imports` leave it to the run to name it.
- `disclosure` finds the terms it is given, and cannot see that a text resembles something private. It does not read what a picture shows, another spelling of a term in a message or a name that is in another encoding, a PDF whose fonts number their own letters, nor other ways to encode a text, such as base32, UTF-7, uuencode, a cipher or letters in reverse. In base64 it takes a text of six letters or more, and four with a `=` at the end, on the base 16 four letters, and else a row of at least six bytes. What deflate alone packed bears no mark, so that is read from 21 bytes on, and only where no word stands right before it. Data in base64 that is no text counts as something that nobody could read only where it follows `base64,`, as in an address that holds a picture, or starts like a kind that `reading.py` lists (`SEALED`), and not where it is as small as the dot of a page. Of a dump, that takes more than 256 bytes, because a guide shows how a file starts. `disclosure.keys` knows a password only in an address, before its `@`, and no key without a form of its own. It leaves out what starts like a key right behind a letter where many words end so, such as `sk-` in `task-`. On a change it leaves a file that is no text to the run, which names it and opens no archive, so only a push looks at everything. `seen` tells you nothing when such a file changes later: name single files where you can. It hides the name of a file or a branch in which it finds a term or a key, in all that the command prints. With `show` it hides only those with a key. A file that had such a name before the change is not found, so another check may name it. An issue or a comment that was edited keeps its old text where it is hosted. Nothing here looks there, so give such a text to `--message`.
- `lifecycle-definition` refuses a file that could crash the run or stall it. It can be nested 50 deep and hold 250,000 signs once its aliases are written out, with 500 names in a mapping, 200 signs in a name and 20 in a number. A life cycle can have 200 steps, 1,000 transitions and 20 profiles. agentic-lifecycle itself needs little more than half of the signs, and far less of the rest. It also refuses a mapping that takes in another with `<<`, and a `%TAG` directive. Each check names the first 100 problems of a file, and says when there are more. It reads versions 2 to 4 of agentic-lifecycle's format, and goes by what a life cycle holds, because a team can number its own as it likes. The core rules on merging, `CR-09` to `CR-11`, came with version 3. With version 4 came `CR-12`, `flow_rules.going_public` and the sections `backlog_policy`, `branch_cleanup`, `review_standard`, `improvement` and `contexts`. A life cycle that has a part of what one version brought needs all of it, so `lifecycle-definition.practices` and `lifecycle-definition.prompts` say nothing about an older one. It knows the sign-off (0.3), the review and the merge (2.3.2 and 2.3.3, since version 3), the verification (2.4.1), the steps of a release (2.4.2, 3.1.1 and 3.1.2) and the watch (3.2.1 and 3.2.2) by the ids that the format gives them. In a text it takes only an id of three parts or more for a step, because 4.2 can be any number. From version 4 on it also follows names such as `flow_rules.start`. It leaves one alone whose first part is no section and resembles none. It does not know which step was interrupted, so it follows no way past `RESUME`.
- `git-safety` runs in the clone that pushes, so whoever skips the hook skips the check. It does not read an agent's shell commands yet (V6).
- `readings` sees that a note is there, and not who left it or how well they read. `verify decide` looks for no notes, so `readings` ends there as "could not check": leave it out of the suites for an agent's messages.
- `test-reports` counts what the runner calls skipped. pytest also counts a test there that was expected to fail, or of which a part was skipped. It names no test that a filter such as `-k` left out, so `least` is what tells you of those. A test in the list counts once, whatever number of tests the report gives; that number counts only where the report lists none. A failed test is no finding, because the runner itself fails on it.
