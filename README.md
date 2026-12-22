# agent-verifier

agent-verifier adds verification and validation to the workflow of any AI agent, in any project. It checks what an agent says and does against rules chosen in configuration, and whether the agent's work meets its purpose.

- **Nothing built in.** The core holds no check. Every check is a pack, and runs only when configuration names it.
- **Configurable, extensible and composable.** A project assembles its suites in `verifier.toml`, from shipped packs and its own, with combinators that nest.
- **Fast.** No language model and no network on the common path: a tool call is judged within milliseconds.
- **Python first.** Python is the reference, and a Mojo port follows behind the same interface.

The design comes before any code: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), and the work ahead in [`docs/ROADMAP.md`](docs/ROADMAP.md).

For a short way in, start with the wiki: [`openwiki/quickstart.md`](openwiki/quickstart.md).

## Licence

Licensed under either of

- the Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)), or
- the MIT licence ([LICENSE-MIT](LICENSE-MIT)),

at your option (SPDX: `MIT OR Apache-2.0`).

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 licence, shall be dual licensed as above, without any additional terms or conditions.
