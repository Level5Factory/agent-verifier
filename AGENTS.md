# agent-verifier: the rules for agents and contributors working here

agent-verifier adds verification and validation to any agent's workflow, in any project. Its design is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), and the work ahead in [`docs/ROADMAP.md`](docs/ROADMAP.md).

## This product's own rules

- **Nothing built in** (N1). The core holds no check, the licence check included. Every check is a pack that runs only when configuration names it. A change that puts a check into the core is refused.
- **For anyone** (P1, G1, G2). No part of the core assumes a particular team's repositories, rules, hosting or harness. A team's own rules are a profile kept outside this repository (V10).
- **Nothing confidential.** Nothing from any other project, private or a client's, appears in this repository's files, commit messages, branch names, issues, pull requests or comments. Examples and fixtures are invented or synthetic, drawn from everyday uses of agents.
- **Licences** (L1). Every dependency, and any code taken from elsewhere, is under a permissive licence such as MIT, BSD, Apache-2.0 or ISC, with its notice kept. Copyleft code, code under licences that limit its use, and code with no licence are not used.
- **Changes.** Each change comes as a pull request that closes its issue (`Closes #n`). The default branch is never rewritten: no force-push, no deleted branch, no pushed tag.
- **The checks before a merge:**
  - `python3 docs/roadmap/check_roadmap.py`;
  - `python3 -m pytest -q`;
  - `verify test` and `verify run pre-merge --all`, which hold this repository to its own packs, the licence check among them;
  - `python3 bench/bench.py`, the benchmarks' gate.
- **The merge.** Mark a pull request ready when it is finished. Claude then reviews it by these rules and [`REVIEW.md`](REVIEW.md), and it merges by itself once the review and every check pass. A person merges what changes more than 300 lines, and changes to the workflows, `pyproject.toml`, the lock files and the rules for agents, this file included. Do not merge by hand to get past a failed review or check. The label `hold` keeps a pull request open.
