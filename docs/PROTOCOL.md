# The harness protocol: judge an agent's steps

A harness is the program that runs an agent. It tells the verifier what the agent is about to do or has done, and gets a decision back: `allow`, `warn`, `ask` or `deny`. Both are JSON, and the names belong to no harness.

**What works today:** the command `verify decide`, which reads one event and answers it, and `verify serve`, which stays running and answers one after another. [One command](../adapters/hooks/README.md) has the steps of Claude Code, Codex, Gemini CLI, Qwen Code and others judged from their hooks. [How to connect an agent](CONNECTIONS.md) says what there is for all the rest.

## 1. Try it

```toml
# verifier.toml: one suite for each event that you want checked
[pack.my-pack]
path = "my_pack"

[suite.before-tool]
all = [{ when = { profile = "shell" }, run = "my-pack" }]     # only for the tools that run a line for the shell

[suite.turn-end]
all = ["my-pack"]
```

```sh
echo '{"event": "turn-end", "text": "Dear NAME,"}' | verify decide
```

`my_pack` is a copy of the folder [`agent_verifier_my_pack`](../templates/pack/agent_verifier_my_pack) inside the template, whose one check looks for placeholders. `verifier.toml` is read from the folder that the command starts in, and from no folder above it. To start it elsewhere, name the folder: `verify --config FOLDER decide`.

## 2. The event

```json
{
  "version": 1,
  "event": "after-tool",
  "tool": {
    "name": "mail_send",
    "input": {"to": ["ana@example.com"], "text": "Dear Ana, your table is booked."},
    "output": "sent",
    "failed": false,
    "profile": {"name": "other"}
  },
  "session": "a name for the conversation",
  "time_ns": 1797932911000000000,
  "context": {"stage": ["booking"], "role": ["host"]},
  "prompts": [{"id": "handbook/bookings", "text": "Give the date and the place.", "source": "handbook.md", "lines": [12, 12], "rule": "my-pack.bookings"}]
}
```

| `event` | When | What it needs |
| --- | --- | --- |
| `message` | a message is on its way to its reader, such as a person's to the agent | `role`, which says who wrote it: `user` or `agent`; `text` |
| `before-tool` | the agent wants to use a tool | `tool` with `name` and `input`, and `profile`, [the kind of tool](#what-kind-of-tool-it-is), if the harness knows it |
| `after-tool` | the tool has run | `tool` with `name`, `input` and `output`, and `failed` and `profile` if the harness knows them |
| `turn-end` | the agent has finished its response | `text`; `role` is `agent` unless given |

These fields are for every event, and none has to be there:

| Field | What it holds |
| --- | --- |
| `version` | the version of this format, now `1`; without it, `1` |
| `session` | a name for the conversation, the same for all of its events |
| `time_ns` | when it happened, in nanoseconds since 1970; without it, the time at which the verifier reads the event |
| `context` | what the agent works on: names of your own, each with a list of values |
| `prompts` | the instructions that the agent was given and that are in force. Each needs an `id`, and may have `text`, `title`, `source`, `lines` (its first and last line in the source, counted from 1), `digest` (a mark that changes with the text), `for` (the context it is for, in the form of `context`), `kind` (a word of your own) and `rule` (the check that enforces it) |

- **Give the tool's input and output as they are**, parsed and whole. A text that holds JSON is checked as text, so what is escaped in it stays hidden. If the output is not known, do not send the event: a check that saw no output would find nothing in it.
- **An unknown field is no fault.** The answer names it under `ignored`, such as `sesion` or `tool.output`, so that a slip is seen. A field of the wrong form is a fault, and so is a name that comes twice in one object. The event then gets no decision, and `ignored` is empty.
- **`context` and `prompts` are for the checks.** The verifier itself draws nothing from them. That a prompt names a `rule` does not mean that the rule was checked: only a suite decides that.

### What kind of tool it is

Every program names its tools in its own way. The shell is `Bash` in one and `run_shell_command` in another, and its line stands under `command` here and under `cmd` there. `tool.profile` says the same thing for all of them, so that one rule holds for every agent:

| `name` | `input` |
| --- | --- |
| `shell` | `command`: the line |
| `file.read` | `path`: the whole path, without `..` |
| `file.modify` | `operations`: a list. Each has a `kind`, which is `edit`, `write` or `delete` with a `path`, or `move` with `from` and `to` |
| `web.fetch` | `url` |
| `web.search` | `queries`: a list |
| `mcp` | `name` of the tool, as its server writes it if you know that, and `arguments` |
| `other` | nothing. The harness knows the tool, and it is none of these |

So the shell of any agent comes as `"profile": {"name": "shell", "input": {"command": "ls"}}`. All but `other` are the words of [Agent Plugins 1.1](https://github.com/agentplugins/agent-plugins-spec), a format that several makers share.

- **Leave it out where you do not know.** A guard by `profile` then says that it could not check. It never takes the tool for another kind, because then nobody would notice that a rule was passed over.
- **Leave only `input` out where you know the kind and not what the tool is to do**, such as a page that is opened by its number. A guard by `profile` works then, and only a check that reads what the tool is to do could not finish.
- **A name or a form that is not in the table is a fault** and gives no decision, for the same reason. So is a path such as `../a`, which is another file in each folder.
- **A path is the one that the agent wrote.** If it is a symbolic link, the file can be elsewhere. A check that must know follows it itself.
- **Compare a tool of an MCP server with `i.tool.mcp('send.mail')`.** It gives the arguments if the tool is that one, and `None` if not. Some programs write `_` for the dot, cut a long name, or put the name of the server or a sum beside it, so `name` alone can differ from one agent to the next.
- **`input` stays whole beside it.** The checks see each of its values as a part. The profile adds what they are for.

## 3. The decision

```json
{
  "version": 1,
  "decision": "deny",
  "outcome": "fail",
  "why": "",
  "text": "tool/input/text:1: enforce: the message gives no date [my-pack.bookings]\n    fix: say the day and the time",
  "findings": [{"rule": "my-pack.bookings", "level": "enforce", "where": "tool/input/text", "line": 1, "why": "the message gives no date", "fix": "say the day and the time"}],
  "shadow": [],
  "errors": [],
  "ran": 1,
  "skipped": 0,
  "other": 0,
  "ignored": []
}
```

The answer is one line, and every field is always there. A later release may add fields without a new `version`, so ignore those that you do not know.

| `decision` | The gravest finding | What the harness does |
| --- | --- | --- |
| `allow` | none. When `ran` is 0, guards kept every check from this step, and nothing looked at it | goes on. This is no approval: the harness's own permissions still apply |
| `warn` | at the level `warn` | goes on, and shows the agent the findings |
| `ask` | at the level `ask` | holds the step until a person agrees |
| `deny` | at the level `enforce` | does not take the step, and tells the agent why |
| `null`, with the outcome `unchecked` | | nobody knows. The harness goes on or holds the step, as its user has set, and says that the step was not checked |
| `null`, with the outcome `nothing` | | goes on, and need not say so: there is no suite for this event, or no text to look at. `why` tells which. If your harness did not expect an empty text, report that |

Where a step cannot be held:
- **After a tool** the findings go to the agent, for `ask` as for `deny`. What has run cannot be undone.
- **At a turn's end** the agent gets the findings and puts it right, for `ask` as for `deny`. Set a limit, such as one more round, and then tell the person.
- **A message from a person** that is denied does not reach the agent, so tell the person why, and not the agent.
- **With nobody to ask**, treat `ask` as `deny`.

| Field | What it holds |
| --- | --- |
| `outcome` | `pass` (`allow` and `warn`), `fail` (`ask` and `deny`), `unchecked` (the event or the configuration cannot be used, something could not finish, or no check reads this kind of event) or `nothing` (there is no `verifier.toml`, no suite for this event, or the text is empty) |
| `why` | why there is no decision |
| `text` | the findings as short text, ready for the agent. It is empty when there are none |
| `findings` | what is wrong: the `rule`, its `level`, `where` it is in the event and on which `line` (0 when it is about no line), `why`, and the `fix` |
| `shadow` | findings of rules on trial. Log them, and do not show them to the agent |
| `errors` | each `check` that could not finish, with its `error` |
| `ran`, `skipped`, `other` | how often a check ran, was kept from running by a guard or a gate, and was for another kind of input |

**What the agent reads.** The JSON is for the harness, and an agent pays for each word that it is given. Some programs put what a hook prints straight before the agent, so call `verify decide` there from a script that hands on only this:
- `text`, and nothing when it is empty. It holds the gravest findings first, each with its fix, stays under 10,000 characters, and counts what it leaves out;
- a `warn` that it was already given word for word in this conversation, not again. Never leave out an `ask`, a `deny` or a `null`;
- nothing that changes from call to call, such as the time, and always at the end of the conversation. What the agent has read before then stays as it was, and its provider can take it from the cache.

`where` is a [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) without its first slash, such as `text` or `tool/input/to/0`.

A check that breaks gives `null`, unless a finding holds the step back anyway. That finding then stands, and `errors` names the broken check. Where `errors` is not empty beside `ask`, tell the person so, because the broken check might have denied the step. If your user holds what could not be checked, hold it.

| Exit code | Meaning |
| --- | --- |
| 0 | there is a decision, which may be `deny` |
| 2 | no decision: the event or the configuration cannot be used |
| 3 | no decision: a check or the verifier itself could not finish, or no check reads this kind of event |
| 4 | no decision: there is no `verifier.toml`, no suite for this event, or the text is empty |

With 2, 3 and 4 the last line on standard error says why. **4 is not a failure.** A harness that stops asking after several failures must not count it, or the events that have a suite are no longer checked either. A folder that does not exist is a slip, and so is one named with `--config` that holds no `verifier.toml`. Both give 2.

`verify decide` has no time limit, so set one. If no line of JSON comes in time, or none at all, whatever the exit code, treat it as `null` with the outcome `unchecked`.

## 4. Without a start for each event

```sh
verify serve
```

It reads events from standard input, one JSON object on each line, and writes the answer to each as one line, in the same order. The answers are those of `verify decide`. A tool call takes about a millisecond. It ends when its input ends.

- **Each line gets one answer**, an empty line and one that is no JSON too, so events and answers cannot get out of step. There is no exit code for an event: `decision`, `outcome` and `why` say it all.
- **An event has 10 seconds**, or what you give with `--limit SECONDS`, at most a day. After that its answer is `null` with the outcome `unchecked`. The same holds for a check that ends its process. Where the system has process groups, the commands that the check started are ended too. The next event is judged as usual.
- **The packs of a suite load with its first event**, which takes that much longer.
- **What you change counts from the next event on**: `verifier.toml`, the packs, and the files that a pack opens for reading while it loads. The packs are then loaded again, which takes about 0.1 s. A new file in a folder that a pack lists is not noticed.
- **It answers one event at a time.** For agents that work side by side, start one for each.
- **Read its standard error too**, or send it to a file. It holds what the checks print and why there is no decision. When nobody reads a pipe, it fills up, and the answers stop.
- **If it is gone**, start it again, or ask `verify decide`. A harness that gets no line must take that for `null`, never for `allow`. If you kill it while a check runs, that check still ends after its time, except on Windows. What the check started goes on.

## 5. For whoever writes a check

An event becomes an `Input` (`src/agent_verifier/model.py`), and the suite of its name runs.

| Event | `surface` | Parts |
| --- | --- | --- |
| `message`, `turn-end` | `message` | one, named `text`, of the kind `message` |
| `before-tool`, `after-tool` | `tool` | one per value in the tool's input and output, of the kind `input` or `output`. Its name is where it stands, such as `tool/input/to/0`. What is not text is written as JSON. A key is only in the name, so a check that looks for words reads the names too |

`i.tool` holds the tool's `name`, `failed` and `profile`, and `i.event`, `i.role`, `i.context` and `i.prompts` the rest. `i.tool.given('shell')` is what a tool of that kind is to do, `{'command': ...}`, and `None` for another kind. If the harness did not say what kind of tool it is, or not what it is to do, that is an error, and the step counts as not checked. A pack that reads the surface `tool` states the interface `(1, 1)` or a later one, and `(1, 6)` if it reads the `profile`.

```python
from email.utils import getaddresses

def recipients(i):
    for part in i.parts:
        if (part.name + '/').startswith('tool/input/to/'):          # `to` may be a list, or a text with several addresses
            if any(not address.endswith('@example.com') for _, address in getaddresses([part.text])):
                yield Finding('my-pack.recipients', part.name, 'it is sent outside', 'ask before you send it', level=ASK)
```

`agent_verifier.protocol.as_input` makes such an input from an event, for a fixture: `as_input({...})[0]`.

### What a shell command runs

One line for a shell can run many commands, and a check that searches its text misses most of them. `agent_verifier.shell.commands` finds each one, and runs nothing. It came with the interface `(1, 5)`.

```python
from agent_verifier import shell

def no_deletions(i):
    if given := i.tool.given('shell'):                  # the shell of any agent, whatever it is called
        for command in shell.commands(given['command']):
            if command.name == 'rm' or command.words and not command.name:              # the second: only the run can tell
                yield Finding('my-pack.deletions', i.parts[0].name, 'it may delete: ' + ' '.join(command.words), 'move the files away instead', level=ASK)
```

This finds the `rm` in `ls && rm x`, `echo "$(rm x)"`, `sudo -u ana rm x`, `find . -exec rm {} +`, `sh -c 'rm x'` and `r\m x`, and none in `echo 'rm x'`. Each command has:

- **`words`**, as the program gets them, without quotes. `word.literal` is false where only the run can tell the word: a variable, `*.txt`, `~` or `$(...)`. The word then stands there as it is written.
- **`name`**, the program without its folder, or `''` where only the run can tell. A rule that must hold should ask or deny there too, because `$X y` can run anything. A command without words has no name either, so the question for that is `command.words and not command.name`.
- **`env`** and **`files`**, the variables set for it and its redirections, such as `('2>', 'log')`. `> notes.txt` alone empties a file and is a command without words, and so is `x=1`.
- **`takes`**, the places of the commands whose output can reach it. In `curl example.com | sudo sh`, `sh` takes from `curl`. Where something stays open for the lines that follow, as after `exec > >(tee log)`, it names more places than need be.
- **`by`**, the place of the command that starts it, or `None`.

What it does not do:

- **It is no wall against a line that is written to hide a command.** It finds what usual lines run, and it refuses the ways to hide a command that it knows. A shell can make commands out of texts in more ways than anybody can list, and people who looked for new ones found some each time. So give an agent no rights that it must not use. What follows says how far the reader goes.
- **It reads a line as `bash` does**, and is compared with the versions 3.2, 4.2, 4.3, 4.4, 5.0, 5.1 and 5.2. macOS comes with 3.2. Where they differ, it counts what any of them runs, with one exception: before 5.2, `bash` can end a `$(...)` too early and then runs a part of its text. That happens where a `)` or a quote without its partner stands in a text behind `<<` or in a comment, and in 3.2 also after a `case`. Before 4.4 it can end a `${...}` too early as well, at a `}` in a `$(...)` within it. The reader does not follow that. Say `commands(text, plain=True)` for a line that goes to `sh`, which is a smaller shell on some systems. A script for `zsh`, `ksh`, `csh` or `fish` is read as one for `bash`, so what only they know can be missed. It is not for PowerShell or `cmd`.
- **It never guesses.** These are a `ShellError`: a line whose brackets, quotes or words of the shell do not fit together, one that shells read in different ways, a name that the line itself gives to a text with `alias`, and a text that a shell reads once more as code, as in `let 'a[$(rm x)]'` or `PS4='$(rm x)'`. For a variable such as `PS4` or `BASH_ENV`, which a shell reads as code itself, it takes only a plain value, which may hold a variable from outside or one with a plain value of its own, as in `BASH_ENV="$HOME/x"`. A text behind `<<` or `<<<` is read as a script where one shell alone gets it, as in `sudo bash <<END`. Where more can reach it, as in `{ read x; sh; } <<END` or `for x in a b; do sh; done <<END`, the line is refused. So are some rare ways to write a line that serve best to hide a command, such as a script for `bash -i`. The last kind is a line that would take too long to read: one with more than 10,000 commands, a pipe of more than about 800, or scripts inside others that come to more than about 800,000 characters, or fewer if there are thousands of small ones. If your check lets the error pass, the decision is `null`: nobody could check.
- **It follows what starts another command only where it knows how**: a shell with `-c` or with its script behind `<<`, `eval`, `trap`, `exec`, `command`, `builtin`, `jobs -x`, `env`, `sudo`, `doas`, `su`, `runuser`, `chroot`, `xargs`, `find -exec`, `timeout`, `time`, `watch`, `nice`, `ionice`, `nohup`, `setsid`, `stdbuf`, `busybox`, and `noglob`, `nocorrect` and `repeat` of `zsh`. All other programs are taken for what they are, so it does not see what `ssh`, `docker exec`, `python -c`, `flock`, `strace` or `make` start.
- **It cannot see what only the run brings**: a script in a file, an alias from before, the text that `echo` or `cat <<END` hands to `sh` (`takes` says that `sh` gets one), what `find` puts for `{}`, the words that `xargs` adds, the program that a name stands for after a change of `PATH`, a command that a program takes from a variable such as `EDITOR` or `GIT_SSH_COMMAND`, or how a script behind `<<` goes on after a program in it has taken a part of it.
- **It does not follow the value of a variable**, not even one that the line sets. In `x=rm; $x y` it finds `x=rm` and a command without a name. A variable or `$(...)` without quotes, `"$@"`, `"${a[@]}"` or a `*` counts as one word with something in it: in `timeout $X 5 rm y` it finds a command `5`, and `rm` runs if `$X` is empty. It does follow what the line itself says for a value, as in `timeout ${X:-5} rm y` or `${SUDO:-sudo} rm y`. In a script for `eval` or `sh -c`, a value can bring more commands, so look at `literal` of its word there. A calculation reads a value as code too: `((x))`, `((a[$x]++))`, `declare -i n=$x`, `RANDOM=$x` and `${x@P}` can run a command that `$x` holds. If the line itself gives a variable or a function such a text, as in `x='a[$(rm y)]'; ((x))`, it is a `ShellError`. If the text comes from elsewhere, such as a file, the name of a file or what a program prints, it is missed.
- **All else in a usual line is found**, also what an `if` may never reach. That is the aim, and it is tested against the real shells.

## 6. Good to know

- **A guard that never fits is quiet.** With `when = { tool = "Mail" }`, a tool called `mail_send` is allowed, and only `skipped` shows that a check was kept from it. Try each guard with an event that has to be denied. `*` stands for any text, a slash included.
- **Guard by `profile` where you can**, as in `when = { profile = "file.*" }`. A guard by `tool` holds for the names of one agent alone, and serves for a tool that is yours, such as `mail_*`.
- **A guard by `path` is for files.** On a tool call it gives no decision, because it cannot tell yet which files the call is about. On a message or a turn's end it is compared with the name `text`, so `docs/**` never fits there, and the checks under it are skipped.
- **An agent that can write to `verifier.toml` or to a pack can loosen its own checks.** Keep them out of its reach, and name their folder with `verify --config FOLDER decide`.
- **`verify decide` starts a process each time**, which takes about 0.1 s. Where that is too slow, use `verify serve`.
- **Let only one program ask about each step.** If your harness and an extension both do, the step is checked twice.
