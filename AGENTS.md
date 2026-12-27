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
  - the benchmarks' gate, in force since V2 was built;
  - for a change to a pack, `verify test PACK --damaged` before its first review. Repair each problem that it names, look at each hint and at each question that it could not ask, and say in the pull request that it ran.
- **The merge.** Mark a pull request ready when it is finished. Claude then reviews it by these rules and [`REVIEW.md`](REVIEW.md), and it merges by itself once the review and every check pass, whatever it changes. If the workflow could not review it, it has not passed. Then a fresh subagent, never the agent that wrote the change, reviews it with [these commands](https://github.com/Level5Factory/agent-infrastructure-operations#review-and-merge). They also merge what the workflow approved and left open. Either way they merge only if the last commit was approved and every other check has passed. Merge in no other way, and never to get past a review that asked for changes or a failed check. The label `hold` keeps a pull request open.
- **The wiki.** The agent that finishes a piece of work updates [`openwiki/`](openwiki/quickstart.md) as [`openwiki/INSTRUCTIONS.md`](openwiki/INSTRUCTIONS.md) says, and never starts it afresh. OpenWiki's own section below is about using the wiki. It takes nothing away from the checks above.

<!-- OPENWIKI:START -->

## OpenWiki

This repository has a generated `openwiki/` evidence index. It is optional just-in-time context, not required startup reading.

- Do not enumerate, preload, or search wikis at task start. Use retrieval when the user asks for it, when unfamiliar architecture or dependency behavior materially affects the task, or when source inspection leaves an important uncertainty. Stop once the question is grounded.
- When those conditions apply and OpenWiki retrieval tools are available, use `openwiki_search` for just-in-time context and `openwiki_read` for the relevant complete sections. If search returns `workspace_required`, ask which listed workspace to use and retry with its ID.
- Use `openwiki_list_workspaces` or `openwiki_list_wikis` when workspace membership itself needs to be discovered.
- If the retrieval tools are unavailable, read `openwiki/quickstart.md` and follow its links to the relevant pages.
- Treat source code and tests as authoritative. A brief's unknowns and review items are verification gaps, not automatic requirements.
- Prefer the narrowest quiet validation that proves the changed behavior. Preserve complete failure output.

Use the repository's documented maintenance process to refresh generated pages after source changes. Check its configuration and completed runs before relying on automatic updates. Do not hand-edit generated OpenWiki pages unless explicitly asked; prefer updating source code/docs and letting OpenWiki regenerate.

<!-- OPENWIKI:END -->
