# agent-verifier: a survey of comparable tools, standards and harnesses

| | |
| --- | --- |
| Issue | #19 (V19) |
| Goals | B1, X4, L1 ([`ROADMAP.md`](ROADMAP.md), section 1) |
| Read | on 23 December 2026, each at the commit named in its row; the orchestrators' and sandboxes' latest tags on 26 December 2026 (section 2), which are not necessarily the versions at the commits read |

Each entry was read at the commit named, and its licence from the licence file in that commit, not from a summary, with two exceptions: Cursor and GitHub Copilot were not read at all (section 3), and Claude Code's hook points come from its online documentation, not from its repository's commit. Only ideas are taken from what is read here. Code is taken only under a permissive licence, with its notice kept (L1), and none is taken in this survey.

**A licence that rules something out.** Two entries can lend no code: Claude Code's own repository (all rights reserved) and the Llama models in Purple Llama (a community licence that limits use). Claude Code's hook points are an interface that the verifier answers, so they are used as documented, and nothing of its code is. Of Purple Llama, Code Shield and the evals (`CybersecurityBenchmarks`) are MIT, each by its own licence file; the root and the models are under the community licence.

## 1. Comparable tools

| Tool | Read at | Licence (its own file) | What it does | What fits here |
| --- | --- | --- | --- | --- |
| [ratchet](https://github.com/itsthecsguy/ratchet) | `f05b5aa5669f` (the architecture read `36c9305`) | MIT | rules drawn from guidance files (`CLAUDE.md`, `AGENTS.md`, `SKILL.md`), linted and enforced at tool-call time in about 2 ms, across coding agents | already taken as designs (ARCHITECTURE, section 8): fixtures `ok:` and `bad:`, levels, a plan cached by its inputs' stamps, appends without locks, a breaker. Read again at its new head before V4 and V18 |
| [agentverify](https://github.com/simukappu/agentverify) | `de56f4a31e34` | MIT | a pytest plugin: an agent's runs replayed in CI, measured on the live model, and checked against rules | the replay of recorded runs as test cases, for the monitors' tests (V5) and the conformance cases of the port (V11) |
| [agentverity](https://github.com/mrwersa/agentverity) | `02e69825bd3c` | Apache-2.0 | qualifies repeated categorical evidence of an agent (a decision taken on several runs) before it becomes a regression reference | its idea that one passing run is a noisy reference: for learning (V9), a rule's false-alarm rate is judged over repeated runs, not one |
| [NeMo Guardrails](https://github.com/NVIDIA/NeMo-Guardrails) | `7b101d48becb` | Apache-2.0 (SPDX line in `LICENSE.md`) | programmable rails on the input, the output, the dialogue and the tools of a model's application | the rails as events (input, output, tool) map onto the harness protocol's events; an adapter in V16. Its rails that call a model are not for the common path (low overhead) |
| [Guardrails](https://github.com/guardrails-ai/guardrails) | `06d0ff2c5f9b` | Apache-2.0 | validators of a model's output, installed as packages, combined into a guard | the validator as a package installed by name matches a pack found by entry point (V14); its validators are designs for the evidence packs (V8) |
| [Purple Llama](https://github.com/meta-llama/PurpleLlama) | `d382f68bf10e` | Llama 3.2 Community Licence at the root and for the models; MIT for Code Shield (`CodeShield/LICENSE`) and the evals (`CybersecurityBenchmarks/LICENSE`) | safety models (Llama Guard, Prompt Guard), Code Shield (insecure code in a model's output), and evals | not used: the models' licence limits use. Code Shield's idea, a scan of code an agent writes, is a pack's job (V13), written afresh |
| [Open Policy Agent](https://github.com/open-policy-agent/opa) | `7feb3da12ae5` | Apache-2.0 | a general policy engine: policies in Rego, decisions as data, evaluated on any input | its split of a decision (allow, deny with reasons) from where it is enforced, as in `verify decide`; a pack could call OPA where a team keeps policies in Rego (a profile, V10) |
| [Cedar](https://github.com/cedar-policy/cedar) | `48982583c041` | Apache-2.0 | a language for authorisation policies (permit and forbid), with a validator and analysis | its permit and forbid with "forbid wins", and its policy analysis, for the rule language's consistency check (V4: no kind under O(p) and F(p)) |

Verifier-agent extensions: no project of that name was found to read. A later entry can add one.

## 2. Standards, for V23 to V27

| Standard | Read at | Version | Licence (its own file) | What a pack would check |
| --- | --- | --- | --- | --- |
| [OKF](https://github.com/open-knowledge-format/open-knowledge-format) (Open Knowledge Format) | `dfef2d1572ab` | v0.3 (its README) | Apache-2.0 | a bundle of Markdown files with YAML front matter in a folder tree: the front matter's required keys, links that resolve, the hierarchy (V24) |
| [OpenWiki](https://github.com/langchain-ai/openwiki) | `d73a7ef45f45` | v0.11.0 (latest tag) | MIT | a wiki generated from a codebase: pages that name files that exist, links that resolve, pages older than the code they describe (V24) |
| [AI-XF](https://github.com/DavidROliverBA/ai-xf-format) (Q8) | `2a283a0c1309` | v0.6.2 (latest tag) | MIT | a strict superset of OKF v0.3: every OKF rule, then its own additions (V24) |
| [A2A](https://github.com/a2aproject/A2A) | `bdd9c9edfaeb` | v1.0.1 (latest release tag; v1.1.0 is a candidate) | Apache-2.0 | agent cards, tasks and their states, messages and parts against the specification; a task's states in order, under a monitor (V25, V5) |
| [A2UI](https://github.com/google/A2UI) | `918498f292a1` | v0.14 (latest tags) | Apache-2.0 | the user interface that an agent sends, against its schema: components known, references that resolve (V25) |
| [MCP](https://github.com/modelcontextprotocol/modelcontextprotocol) | `fb2bcf7ed6be` | 2026-07-28 | Apache-2.0 for new code and the specification; MIT for older contributions not yet relicensed; CC-BY-4.0 for documentation | tool calls and results through a server: the call against the tool's declared input schema, before it runs; an MCP gateway is the second adapter of V16, after Codex and Gemini CLI (section 4) |
| [AG-UI](https://github.com/ag-ui-protocol/ag-ui) | `3e07a3de4f5c` | 1.0 (its README's specification link) | MIT | the stream of events between an agent and its interface: events in their allowed order, a run that starts ends (V25, V5) |

Orchestrators and sandboxes, read for V26 and V27:

| Project | Read at | Version (tags read on 26 December 2026) | Licence (its own file) | What a pack would check |
| --- | --- | --- | --- | --- |
| [LangGraph](https://github.com/langchain-ai/langgraph) | `2d0dc8c66c5b` | 1.3.6 (latest plain version tag) | MIT | a graph of steps with state and interrupts: that a step runs only after the steps it waits for, that an interrupt is answered before the graph goes on, that a handoff names a node that exists (V26, under a monitor, V5) |
| [CrewAI](https://github.com/crewAIInc/crewAI) | `c9beff7a94e9` | 1.15.54 (latest version tag) | MIT | agents with roles and tasks: that each task goes to an agent whose role allows it, and that a delegated task comes back with a result (V28) |
| [AutoGen](https://github.com/microsoft/autogen) | `8390985108cb` | python-v0.7.5 (latest Python tag) | MIT for code (`LICENSE-CODE`); CC-BY-4.0 for documentation (`LICENSE`) | conversations among agents: turns in an allowed order, a handoff to an agent that exists, a conversation that ends within its limit of turns (V26) |
| [E2B](https://github.com/e2b-dev/E2B) | `3740c6686fa2` | Python SDK 2.68.1 (latest tag) | Apache-2.0 | nothing of its own: it is a backend of the sandbox interface (V27). What runs in it is checked through the same events as anywhere, and a pack can check that a command that the rules send to a sandbox did run in one |
| [gVisor](https://github.com/google/gvisor) | `46cdbf6002d6` | release-20261225.0 (dated releases) | Apache-2.0 | nothing of its own: a second backend, on the local machine, so the interface is not shaped by one (V27); the same check as for E2B applies |

## 3. Harnesses and their hook points

| Harness | Read at | Licence | Hook points, as read | Fit with the harness protocol |
| --- | --- | --- | --- | --- |
| Claude Code ([hooks](https://code.claude.com/docs/en/hooks)) | `c0b4966359f4` (its repository) | all rights reserved; its documentation describes the interface | `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PostToolUseFailure`, `UserPromptSubmit`, `Stop`, `SubagentStart`, `SubagentStop`, `SessionStart`, `SessionEnd`, `PreCompact`, `Notification`: a command gets JSON on standard input and answers on standard output | the first adapter (V6): `before-tool`, `after-tool`, `message`, `turn-end` map onto its events, `after-tool` onto two (`PostToolUse`, `PostToolUseFailure`) |
| [Codex](https://github.com/openai/codex) | `11be221f5a86` | Apache-2.0 | `preToolUse`, `permissionRequest`, `postToolUse`, `userPromptSubmit`, `stop`, `subagentStart`, `subagentStop`, `sessionStart`, `sessionEnd`, `preCompact`, `postCompact`, `preModelRequest`, `postModelRequest`, `interrupt` (`HookEventName` in its protocol's schema); a handler is a command, an MCP tool, a prompt or an agent; admins can allow managed hooks only | nearly the same events as Claude Code's, so among the cheapest adapters |
| [Gemini CLI](https://github.com/google-gemini/gemini-cli) | `2c4e541ce7e0` | Apache-2.0 | `BeforeTool`, `AfterTool`, `BeforeAgent`, `AfterAgent`, `BeforeModel`, `AfterModel`, `BeforeToolSelection`, `SessionStart`, `SessionEnd`, `PreCompress`, `Notification` (its hooks documentation) | the same shape again: a tool's events and an agent's turn |
| [Cline](https://github.com/cline/cline) | `9989d14323e8` | Apache-2.0 | plugins of its SDK, with `beforeTool`, `afterTool`, `beforeModel`, `afterModel`, `beforeRun`, `afterRun` (`docs/sdk/plugins.mdx`) | a plugin in its language, not a command: the adapter calls `verify serve` from the plugin |
| [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) | `14970b205abd` | MIT | input guardrails, output guardrails and tool guardrails, run before or beside the model (`docs/guardrails.md`) | a framework's guardrail: the adapter is a guardrail that calls the library (`agent_verifier.check`, planned) |
| [opencode](https://github.com/sst/opencode) | `0ba8cb07adf7` | MIT | a plugin package (`packages/plugin`); its hook names were not found at this commit | to be read again before its adapter |
| Cursor, GitHub Copilot | not read | not read | their documentation could not be reached when this survey was made | a later entry |

## 4. The order of V16's adapters

The harness protocol (V6) is an event in and a decision out, as JSON over standard input and output. The survey ranks the adapters by how little each adds to it, then by how many agents each reaches:

1. **Codex and Gemini CLI.** Both have the four events of the harness protocol, though not every event that Claude Code has:

   | Protocol event | Claude Code | Codex | Gemini CLI |
   | --- | --- | --- | --- |
   | `before-tool` | `PreToolUse` | `preToolUse` | `BeforeTool` |
   | `after-tool` | `PostToolUse`, `PostToolUseFailure` | `postToolUse` (no event of its own for a failed call) | `AfterTool` (none for a failed call) |
   | `message` | `UserPromptSubmit` | `userPromptSubmit` | `BeforeAgent` |
   | `turn-end` | `Stop` | `stop` | `AfterAgent` |

   Codex has no `Notification`; Gemini CLI has no `PermissionRequest`, `SubagentStart` or `SubagentStop`. Whether either fires its after-tool event for a failed call, and what the result then carries, is still to be read (for Codex with how a command reads its event); its rules that ask about permission requests or subagents do not apply. Gemini CLI's hooks are commands that read JSON on standard input and answer on standard output; Codex's handlers can be commands (`HookHandlerType`), and how a command reads its event is to be read before its adapter. If those hold, each adapter mostly maps names and fields. Both are open source, under Apache-2.0.
2. **An MCP gateway.** It sits between any MCP client and its servers, so one adapter reaches every harness that speaks MCP, and each MCP tool call can be checked against its declared schema before it runs. It sees only the calls that go to MCP servers: not a harness's built-in shell or file tools, its messages or the end of its turns, which only that harness's own hooks show. It is more work than a hook: it is a proxy that has to pass everything else through unchanged.
3. **Plugins of coding agents:** Cline, then opencode once its hook points are read again. A plugin can call `verify serve`, which exists, so it adds little to the protocol.
4. **Agent frameworks' guardrails:** the OpenAI Agents SDK's guardrails, then NeMo Guardrails' rails. Each is a function in the framework's language that calls the library, so it waits for the library surface (`agent_verifier.check`, planned in ARCHITECTURE section 6).

This puts other coding agents' hooks ahead of the MCP gateway, which V16's title had first. V16's title now points here.
