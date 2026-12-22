# Changelog

Versions follow [Semantic Versioning](https://semver.org). While the version is 0.x, any interface may change.

## 0.1.0a1, not released yet

- The core: the check interface, the combinators and their laws, suites from `verifier.toml`, packs found by path or by entry point, and the command `verify`.
- The harness protocol and the command `verify decide`: an agent's messages and tool calls are judged before and after they happen.
- The level `ask` means that a person must agree. The design said before that the agent must confirm.
- A third outcome beside pass and fail: "could not check". It is never a pass.
- The pack author's guide and a template.
