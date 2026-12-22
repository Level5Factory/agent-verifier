# agent-verifier

agent-verifier adds verification and validation to the workflow of any AI agent, in any project. It checks what an agent says and does against rules chosen in configuration, and whether the agent's work meets its purpose.

- **Nothing built in.** The core holds no check. Every check is a pack, and runs only when configuration names it.
- **Configurable, extensible and composable.** A project assembles its suites in `verifier.toml`, from packs by others and its own, with combinators that nest.
- **Fast.** No language model and no network on the common path.
- **Python first.** Python is the reference, and a Mojo port is planned behind the same interface.

## Try it

It is an early version: the core that runs checks, and no pack yet. The first packs come next. It reads files, changes, pushes, messages and an agent's tool calls. It has no adapter for a harness yet, so whoever runs the agent asks it, [as described here](docs/PROTOCOL.md).

```sh
git clone https://github.com/Level5Factory/agent-verifier
pip install ./agent-verifier
cp -r agent-verifier/templates/pack/agent_verifier_my_pack your-repository/my_pack
```

```toml
# verifier.toml, at the top of your repository
[pack.my-pack]
path = "my_pack"

[suite.reply]
all = ["my-pack"]
```

```sh
echo "Dear NAME," | verify run reply --message -      # the template's one check looks for placeholders
```

| Read | For |
| --- | --- |
| [`docs/PACKS.md`](docs/PACKS.md) | how to use a pack, and how to write one |
| [`docs/PROTOCOL.md`](docs/PROTOCOL.md) | how to have each step of an agent judged, before and after it happens |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | the design |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | the work ahead |

For a short way in, start with the wiki: [`openwiki/quickstart.md`](openwiki/quickstart.md).

## Licence

Licensed under either of

- the Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)), or
- the MIT licence ([LICENSE-MIT](LICENSE-MIT)),

at your option (SPDX: `MIT OR Apache-2.0`).

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 licence, shall be dual licensed as above, without any additional terms or conditions.
