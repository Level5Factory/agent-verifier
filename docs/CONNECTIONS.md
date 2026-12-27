# How to connect an agent

The verifier works for any agent, whoever made its model and the program that runs it. Its core knows no agent by name, and a test keeps it so. There are three ways, and they go together:

| Way | What it can hold | For |
| --- | --- | --- |
| [1. A hook of the program](#1-a-hook-of-the-program) | a step before it runs, a message, the end of a turn | programs that call a command at each step |
| [2. Your own loop, or a framework](#2-your-own-loop-or-a-framework) | the same | an agent that you built, on the model of any maker |
| [3. Without hooks](#3-without-hooks) | what leaves the machine: a commit, a push, a change that is to be merged. Not a step before it runs | all others, and as a second line behind the other two |

**Where these facts are from.** *Tried* means that we ran the real program, with a stand-in for the model that plays a script. *Read* means its documentation or its source, on 27 December 2026, and nothing more. Such facts change within weeks, so try a connection once with a step that has to be denied.

## 1. A hook of the program

One command, [`verify-hook`](../adapters/hooks/README.md), serves them all, and the same `verifier.toml` holds for all:

| Program | A step can be held before it runs | State |
| --- | --- | --- |
| Claude Code, Codex, Gemini CLI, Qwen Code, [Grok Build](https://docs.grok.com/build/features/hooks.md) in the terminal | yes, but in Codex not the text that is typed into a command that already runs | tried: `verify-hook` with the name of the program |
| Programs that take the hooks of [Agent Plugins 1.1](https://github.com/agentplugins/agent-plugins-spec) | yes | tried in Qwen Code: `verify-hook agent-plugin`. Its site [lists](https://agent-plugins.org/compatible-clients) Cursor, GitHub Copilot, Codex, Kiro and Antigravity too. We have not tried those |
| [GitHub Copilot](https://docs.github.com/en/copilot/reference/hooks-reference): the command line, the cloud agent, and in VS Code | yes | read |
| The [Agents Window](https://docs.grok.com/build/agents-window/hooks.md) of Grok Build, which was Cursor | yes. Its hooks are others than those in the terminal, in files and words of their own | read |
| [Antigravity](https://antigravity.google/docs/hooks), which follows Gemini CLI for some accounts | yes. The shared format works only in its app and does not say there what a tool is, so a rule by `profile` cannot check. Its own hooks work in all its forms | read |
| [Devin](https://docs.devin.ai/cli/extensibility/hooks/overview.md) (once Windsurf), [Factory Droid](https://docs.factory.com/harness/hooks.md), [Junie](https://junie.jetbrains.com/docs/junie-cli-hooks.html), [Kiro](https://kiro.dev/docs/hooks/), [Kimi Code](https://www.kimi.com/code/docs/en/kimi-code-cli/customization/hooks.html), [Auggie](https://docs.augmentcode.com/cli/hooks.md), [Crush](https://crush.charm.land/integrations/hooks/index), [Goose](https://goose-docs.ai/docs/guides/context-engineering/hooks/), [OpenHands](https://github.com/OpenHands/software-agent-sdk) | yes | read. Each starts a command with JSON, much as the five that we tried do |
| [opencode](https://opencode.ai/v2/docs/build/plugins/server/), [Kilo Code](https://kilo.ai/docs/automate/extending/plugins), [Cline](https://docs.cline.bot/sdk/plugins.md), [Amp](https://ampcode.com/manual/plugin-api) | yes, from a plugin in TypeScript, which can ask `verify serve`. In Amp not for tools on its servers | read |
| [Aider](https://aider.chat), Continue's CLI, Roo Code, Zed's own agent | we found no hook that works | read: use [the third way](#3-without-hooks) |

**In most of them a hook that breaks lets the step go on.** The program goes on when a hook cannot start, takes too long, or answers with something that it does not understand. A few hold the step in some of these cases, such as GitHub Copilot and Gemini CLI when the command is not found, and some have a setting for it, such as `onFailure` in Claude Code, Codex, Qwen Code and Grok Build. Use that for the hook before a tool alone: at the end of a turn it can start round after round. So set up both: the hook, and one of the checks of the third way.

**Some programs read the hooks of others.** Grok Build in the terminal also runs the hooks in a project's `.claude/settings.json`, and `verify-hook` then knows that it is not Claude Code that asks (tried). By their documentation, GitHub Copilot, Devin and the Agents Window of Grok Build run them too. Do not count on that. Copilot gives its tools the names of Claude Code there, so a rule by `profile` should work. Devin uses names of its own, so such a rule can only say that it could not check. In the Agents Window the hooks have other names as well, so `verify-hook claude-code` fails and the step goes on. With `--hold` a tool is held in all of these cases.

## 2. Your own loop, or a framework

Start `verify serve` once, and ask it before and after each tool. This works with every model, because the check stands between the model's wish and your code:

```python
import json
import subprocess

verifier = subprocess.Popen(['verify', 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding='utf-8')

def judged(event, **tool):
    try:
        verifier.stdin.write(json.dumps({'event': event, 'tool': tool}) + '\n')
        verifier.stdin.flush()
        return json.loads(verifier.stdout.readline())
    except (OSError, ValueError):                       # it has ended
        return {'decision': None, 'outcome': 'unchecked', 'why': 'the verifier has ended', 'text': '', 'errors': []}

def words(answer):
    """What the checks found, and what they could not check."""
    broken = ['%(check)s could not finish: %(error)s' % x for x in answer['errors']]
    if answer['outcome'] == 'unchecked' and not broken:
        broken = [answer['why']]
    return '\n'.join(x for x in (answer['text'], *('not checked: ' + x for x in broken)) if x)

def use(run, agreed, **tool):
    """Run a tool with `run(**input)` if the checks let it, and give the model its output with what they found.
    `agreed(text)` asks a person. If there is nobody, let it return False."""
    before = judged('before-tool', **tool)
    goes_on = before['decision'] in ('allow', 'warn') or before['outcome'] == 'nothing'
    if not goes_on and not (before['decision'] == 'ask' and agreed(words(before))):
        return 'this did not run: ' + words(before)
    output = run(**tool['input'])
    after = judged('after-tool', **tool, output=output)
    return '\n'.join(x for x in (output, words(before), words(after)) if x)
```

Say what each of your tools does, so that the rules for other agents hold for yours: `use(run, agreed, name='terminal', input={'line': line}, profile={'name': 'shell', 'input': {'command': line}})`. For what the model says at the end of a turn, send `{"event": "turn-end", "text": ...}`. [The harness protocol](PROTOCOL.md) has all fields. Here a step that nobody could check does not run. That is your choice to make, and the safer one.

A framework has a place for such a function. These are read, not tried:

| Framework | The place |
| --- | --- |
| [LangChain and LangGraph](https://docs.langchain.com/oss/python/langchain/middleware/custom) | the middleware `wrap_tool_call` |
| [Google ADK](https://adk.dev/callbacks/types-of-callbacks/) | `before_tool_callback`, best in a plugin of the runner |
| [Pydantic AI](https://pydantic.dev/docs/ai/core-concepts/hooks/) | the hook `before_tool_execute` |
| [Vercel AI SDK](https://github.com/vercel/ai) | the option `toolApproval` |
| [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/agents/agent-hooks) | function middleware |
| [Mastra](https://github.com/mastra-ai/mastra) | `hooks.beforeToolCall` |
| [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/hooks) | a callback for `PreToolUse` with `on_failure='block'`, or `verify-hook claude-code` in the settings |
| [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/guardrails/) | `tool_input_guardrails` of a function tool. Its own tools, such as the shell, do not go through it, so put the check into the function that runs them |
| [CrewAI](https://docs.crewai.com/en/learn/execution-hooks) | `before_tool_call`. Any error in it lets the tool run, so catch them all and hold the step |

**What a model's maker runs on its own servers**, such as a web search or a code interpreter, never comes through your loop. Nobody can hold it from here. Leave such tools off, or check what comes back.

## 3. Without hooks

Nothing here holds a step before it runs. It keeps bad work from going further, for every agent and for people too:

- **A git hook** checks what is about to be pushed. [The guide to packs](PACKS.md) has the file for `.git/hooks/pre-push`. Git lets anybody skip it with `--no-verify`.
- **CI** checks what is to be merged, and an agent cannot skip it from its machine: `verify run pre-merge --base origin/main`. This is the one to have if you have only one.
- **The command line**, which the agent calls itself. Say so where it reads its instructions, such as `AGENTS.md`: "Before you say that you are done, run `verify run pre-merge --quiet` and put right what it finds." An agent can forget that, so it is a help and no guard.

For an agent that calls tools through [MCP](https://modelcontextprotocol.io) and has no hooks, a gateway that checks each call on its way is planned ([V16](ROADMAP.md)). It will see only those calls, and not the program's own shell.

And whatever the way: a check is no wall. Give an agent no rights that it must not use.
