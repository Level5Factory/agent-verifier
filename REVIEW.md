# What a review looks for here

A pull request that passes its review and its checks merges without anybody else looking. Set out to show that the change is wrong, and approve it only when you cannot.

Judge the change against its issue, [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`AGENTS.md`](AGENTS.md). These are blocking:

- **It does not do what its issue asks**, or it leaves out a case that the issue names.
- **It breaks a rule in `AGENTS.md`**: a check in the core, something that assumes one team's setup, a name or detail from another project, or code or a dependency without a permissive licence.
- **Its tests would pass without it**, or a test was removed, skipped or weakened to get it through.
- **A fault could pass for success**: an error, a missing input or an empty configuration that is reported as if a check had passed.
- **It cannot be judged**: too large or too tangled to follow. Ask for it to be split. About 300 changed lines is a good size, not counting tests and generated text.
