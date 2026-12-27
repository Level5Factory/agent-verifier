# One connection for the programs that run an agent

Many programs that run an agent can start a command at each of its steps. The command here, `verify-hook`, has the step checked by the packs that your `verifier.toml` names, whichever program it is and whichever model it uses. It holds no check of its own.

| Name | Program | How we know that it works |
| --- | --- | --- |
| `claude-code` | [Claude Code](https://code.claude.com/docs/en/hooks) | tried in version 2.1.358 |
| `codex` | [Codex](https://github.com/openai/codex) | tried in version 0.180.0 |
| `gemini-cli` | [Gemini CLI](https://github.com/google-gemini/gemini-cli) | tried in version 0.74.1 |
| `qwen-code` | [Qwen Code](https://github.com/QwenLM/qwen-code) | tried in version 0.32.0 |
| `grok-build` | [Grok Build](https://docs.grok.com/build/features/hooks.md) in the terminal | tried in version 1.0.116 |
| `agent-plugin` | every program that takes the hooks of [Agent Plugins 1.1](https://github.com/agentplugins/agent-plugins-spec), a format that several makers share | tried in Qwen Code, for others only read in their documentation |

Tried means: the real program, with a stand-in for the model that plays a script. For other programs, and for one without hooks, see [the ways to connect](../../docs/CONNECTIONS.md).

## 1. Set it up

```sh
pip install ./agent-verifier ./agent-verifier/adapters/hooks     # until the first release, from a clone
```

```toml
# verifier.toml, at the top of your project: the same for every program
[pack.my-pack]
path = "tools/my_pack"

[suite.before-tool]
all = [{ when = { profile = "shell" }, run = "my-pack" }]

[suite.turn-end]
all = ["my-pack"]
```

Then name the hooks that you have a suite for. Each step of theirs takes about 0.1 s longer. Start the program at the top of your project, where `verifier.toml` is: in a folder below it, Claude Code for one runs no hook of the project.

**Claude Code**, in `.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "verify-hook claude-code", "timeout": 10}]}],
    "PreSkillShellCommand": [{"hooks": [{"type": "command", "command": "verify-hook claude-code", "timeout": 10}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "verify-hook claude-code", "timeout": 10}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "verify-hook claude-code", "timeout": 10}]}]
  }
}
```

**Codex**, in `.codex/hooks.json`. It runs a new or changed hook only after you have agreed to it in `/hooks`:

```json
{
  "hooks": {
    "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "verify-hook codex", "timeout": 10}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "verify-hook codex", "timeout": 10}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "verify-hook codex", "timeout": 10}]}]
  }
}
```

**Gemini CLI**, in `.gemini/settings.json`. It counts the time in milliseconds, and runs no hook in a folder that you have not trusted:

```json
{
  "hooks": {
    "BeforeTool": [{"matcher": "*", "hooks": [{"type": "command", "command": "verify-hook gemini-cli", "timeout": 10000}]}],
    "AfterAgent": [{"hooks": [{"type": "command", "command": "verify-hook gemini-cli", "timeout": 10000}]}]
  }
}
```

**Qwen Code**, in `.qwen/settings.json`. Start `qwen` once without `--yolo` and agree to the hooks. It asks again after each change of the hooks or of a `.env` file. Until you agree, `qwen --yolo` and `qwen -p` leave the hooks out:

```json
{
  "hooks": {
    "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "verify-hook qwen-code", "timeout": 10}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "verify-hook qwen-code", "timeout": 10}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "verify-hook qwen-code", "timeout": 10}]}]
  }
}
```

**Grok Build**, in `.grok/hooks/verifier.json`. It runs a project's hooks only in a folder that you have trusted, and asks about that when it starts in the terminal. `grok -p` does not ask. In a folder that nobody has trusted yet it leaves the hooks out and says nothing, unless you start it with `--trust`. It also runs the hooks in `.claude/settings.json`. If you have them there, leave this file out:

```json
{
  "hooks": {
    "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "verify-hook grok-build", "timeout": 10}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "verify-hook grok-build", "timeout": 10}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "verify-hook grok-build", "timeout": 10}]}]
  }
}
```

**Agent Plugins.** The folder [`plugin`](plugin) is such a plugin. Install it the way your program installs plugins, for example with `qwen extensions install ./agent-verifier/adapters/hooks/plugin`. Use it where the program has no name of its own above: that format cannot ask the person, tell the person something, or say what the agent wrote at the end of a turn.

## 2. Which hook asks which suite

| Suite | Claude Code | Codex | Gemini CLI | Qwen Code | Grok Build | Agent Plugins |
| --- | --- | --- | --- | --- | --- | --- |
| `message` | `UserPromptSubmit` | `UserPromptSubmit` | `BeforeAgent` | `UserPromptSubmit` | `UserPromptSubmit` | `UserPromptSubmit` |
| `before-tool` | `PreToolUse`, `PreSkillShellCommand` | `PreToolUse` | `BeforeTool` | `PreToolUse` | `PreToolUse` | `PreToolUse` |
| `after-tool` | `PostToolUse`, `PostToolUseFailure` | `PostToolUse` | `AfterTool` | `PostToolUse`, `PostToolUseFailure` | `PostToolUse`, `PostToolUseFailure` | `PostToolUse` |
| `turn-end` | `Stop`, `SubagentStop` | `Stop`, `SubagentStop` | `AfterAgent` | `Stop`, `SubagentStop` | `Stop`, `SubagentStop` | none has the text |

**Write a rule for what a tool does, not for its name.** The same shell is `Bash` in one program and `run_shell_command` in another, so `when = { tool = "Bash" }` would pass over it in the second, and nobody would notice. `when = { profile = "shell" }` holds in all of them. The kinds are `shell`, `file.read`, `file.modify`, `web.fetch`, `web.search`, `mcp` and `other`: [the harness protocol](../../docs/PROTOCOL.md#what-kind-of-tool-it-is) says what each holds. For a tool that is not known here, a rule of this kind says that it could not check. If you do not want that for a tool of yours, leave it out with `matcher`, in the form that your program's guide gives. Of some steps on the web only the kind is known, such as when Codex opens the result of a search. Then only a rule that reads the address could not check.

**Paths come as the program will use them**, whole and without `..`. So `~/x` is in your home folder for Grok Build, and in a folder named `~` for Gemini CLI. No symbolic link is followed.

[The guide to packs](../../docs/PACKS.md) says how to write a check.

## 3. What happens then

| Decision | Before a tool | A person's message | After a tool | At the end of a turn |
| --- | --- | --- | --- | --- |
| `allow` | nothing. The program's own permissions decide, as they do without the hook | nothing | nothing | nothing |
| `warn` | it runs, and the agent reads the findings. In Gemini CLI the person reads them, and with Agent Plugins nobody does | the agent reads the findings with it. In Grok Build the person reads them | the agent reads the findings | the person reads them |
| `ask` | Claude Code, Qwen Code and Grok Build ask the person. In the others it does not run, and the agent is told why | it does not reach the agent, and the person is told why | the agent reads the findings | the agent gets one more round to put it right, unless a hook has already given it one. After that, the person reads what is left |
| `deny` | it does not run, and the agent is told why | as for `ask` | as for `ask` | as for `ask` |
| not checked | it runs, and the person is told | it is sent, and the person is told | the person is told | the person is told |

**Where nobody can be asked**, as in `claude -p`, `ask` holds the step too. So it does in Grok Build in the mode that agrees to everything, also in the terminal. In `grok -p` without that mode, `ask` ends the whole run, as every question there does. The exit code is 0 then, and only a line on standard error says it. So let a rule say `deny` there. In Claude Code, `ask` is `deny` for a command that the text of a skill runs, and the person reads a `warn`. Gemini CLI has an answer that asks the person, but its guide does not name it, and without a terminal the program then waits for ever.

**Where the person reads it.** In the conversation in the terminal, for a subagent of Grok Build in the view of that one. Some programs do not show it when they run without one: `codex exec`, `qwen -p` and `grok -p` said nothing of a check that broke, `gemini -p` did, and `claude -p` does with `--output-format stream-json`. Agent Plugins have no words for the person at all. So hold what could not be checked where nobody watches.

**What it costs the agent.** Nothing while all is well. A finding takes about 100 characters. Grok Build cuts a denial after 256, so there the agent can miss the end of several findings. Claude Code and Codex write down what an agent was given, so there it reads the same warning only once after each message of the person. In the others the agent reads it at every step that the warning is about. What could not be checked is told to the person alone.

## 4. Good to know

- **The checks have 8 seconds**, or what you give with `--limit SECONDS`. After that the step counts as not checked. Keep the program's own time for the hook longer than that: when it ends first, the program goes on and tells nobody.
- **To hold what could not be checked,** start it with `--hold`. The person is then asked before a tool call whose check broke or took too long, and where nobody can be asked it does not run. For the case that the command itself fails, Claude Code, Codex, Qwen Code and Grok Build have a setting of their own. Give it to the hook before a tool, and never to the one at the end of a turn, where Codex would start round after round:

  ```json
  {
    "hooks": {
      "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "verify-hook codex --hold", "timeout": 10, "onFailure": "block"}]}]
    }
  }
  ```

  Gemini CLI has no such setting. There a step is held when `verify-hook` is not found, so an agent stands still where it is not installed, and goes on when it takes too long. For Agent Plugins the program decides, and most let the step go on.
- **A hook sees what its program shows it.** Codex shows no text that the agent types into a command that already runs. Grok Build hands on only a part of a file of more than 128 KiB that the agent writes, and of a last message of more than 32,768 characters. Both count as not checked. It also asks the suite `message` about words that no person wrote, such as the task of a subagent, and there a denial holds nothing. None of them shows what a tool does later, or what a server of the model's maker runs. If another hook changes the input of a tool, only the suite `after-tool` is sure to see the new one.
- **An agent that can write to `verifier.toml`, to a pack or to the program's settings can loosen its own checks.** Keep the first two in a folder out of its reach, and name that with `verify-hook AGENT --config FOLDER`. Put the hooks into your user settings then. A project's settings can still switch off all hooks: `disableAllHooks` in Claude Code and Qwen Code, `[features] hooks = false` in `.codex/config.toml`, and `hooksConfig.enabled` in `.gemini/settings.json`. So keep these files out of its reach too, or use the managed settings of the program.
- **In your user settings, always name a folder with `--config`.** Without it, each project that you open brings its own `verifier.toml`, and its packs are programs that run. The same holds for the plugin.
- **Where the project has no `verifier.toml`, nothing is checked, and nothing is said.** The same holds for a hook whose suite you have not written. Try each check once with a step that has to be denied.
- **On Windows the shell of an agent can be PowerShell.** Then a rule for `shell` still gets the command, but `agent_verifier.shell` reads only what is written for `bash` and `sh`.
- **What a check prints is not shown**, because a program could take it for the answer. To see it, give the step to [`verify decide`](../../docs/PROTOCOL.md).
- **`verifier.toml` is looked for** in the folder where the program was started, and above it up to the top of the same git repository.
- **A subagent of Grok Build can get a folder of its own**, and then the `verifier.toml` of that one counts. If there is none, the person is told when the subagent is started, and with `--hold` it does not start. To check it like the others, give the hook `--config` with the whole path of your project.
- **Register one program for each step.** If another one asks the verifier about it too, it is checked twice.
