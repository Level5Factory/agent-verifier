# agent-verifier

agent-verifier adds verification and validation to the workflow of any AI agent, in any project. It checks what an agent says and does against rules chosen in configuration, and whether the agent's work meets its purpose.

- **Nothing built in.** The core holds no check. Every check is a pack, and runs only when configuration names it.
- **Configurable, extensible and composable.** A project assembles its suites in `verifier.toml`, from shipped packs and its own, with combinators that nest.
- **Fast.** No language model and no network on the common path: a file of 2 KB is checked within milliseconds.
- **Python first.** Python is the reference, and a Mojo port is planned behind the same interface.

## Try it

It is an early version, and its interfaces may still change. It checks files, changes, pushes, messages and an agent's tool calls. It works for any agent, whoever made its model: from the hooks of Claude Code, Codex, Gemini CLI, Qwen Code, Grok Build and others, from a loop of your own, or from git and CI. [How to connect an agent](docs/CONNECTIONS.md) says how.

```sh
git clone https://github.com/Level5Factory/agent-verifier
pip install ./agent-verifier ./agent-verifier/packs/licences
```

```toml
# verifier.toml, at the top of your repository
[suite.pre-merge]
all = ["licences"]
```

```sh
verify run pre-merge --all
```

| Read | For |
| --- | --- |
| [`docs/PACKS.md`](docs/PACKS.md) | the packs here, how to use them, and how to write one |
| [`docs/CONNECTIONS.md`](docs/CONNECTIONS.md) | how to connect an agent, with hooks and without |
| [`docs/PROTOCOL.md`](docs/PROTOCOL.md) | the format in which each step of an agent is judged, before and after it happens |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | the design |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | the work ahead |
| [`docs/COST.md`](docs/COST.md) | what the answers cost an agent, and how that stays low |
| [`docs/IMPROVEMENT.md`](docs/IMPROVEMENT.md) | how this project is measured, reviewed and improved |

For a short way in, start with the wiki: [`openwiki/quickstart.md`](openwiki/quickstart.md).

## Licence

Licensed under either of

- the Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)), or
- the MIT licence ([LICENSE-MIT](LICENSE-MIT)),

at your option (SPDX: `MIT OR Apache-2.0`).

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 licence, shall be dual licensed as above, without any additional terms or conditions.
