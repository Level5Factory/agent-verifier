# Changelog

Versions follow [Semantic Versioning](https://semver.org). While the version is 0.x, any interface may change.

## 0.1.0a1, not released yet

- The core: the check interface, the combinators and their laws, suites from `verifier.toml`, packs found by path or by entry point, and the command `verify`.
- A third outcome beside pass and fail: "could not check". It is never a pass.
- Seven packs: `licences`, `disclosure`, `git-safety`, `plans`, `guidance`, `records` and `lifecycle-definition`. Each is off until a suite names it.
- The benchmarks, with the architecture's bounds as gates.
- The pack author's guide and a template.
