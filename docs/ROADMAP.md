# agent-verifier: the roadmap

What the product is for, the work ahead in packages, and the decisions taken so far. The design is in [`ARCHITECTURE.md`](ARCHITECTURE.md). Each package is an issue of this repository, so that package V*n* is issue #*n*; the epic is #32. The packages and goals are kept in [`roadmap/packages.json`](roadmap/packages.json), and the tables below are written from it.

## 1. Goals

<!-- goals:start -->
| Goal | What it means | Packages |
| --- | --- | --- |
| P1 | A product of its own: its own repository, licence, releases, documentation and roadmap. Nothing in it assumes one team's repositories, rules, hosting or harness. | V2, V20 |
| G1 | Verification and validation for any agent's workflow: a harness protocol (an event in and a decision out, as JSON over standard input and output), adapters per harness, a library, a command line, git hooks and CI. | V3, V6, V15, V16 |
| G2 | Usable by any project: an installable package with a versioned interface, documentation, examples and a pack author's guide. | V2, V14, V15, V20 |
| E1 | Verification: what an agent says and does is checked against stated rules, deterministically, with each finding explained and each rule given fixtures. | V3, V4, V5 |
| E2 | Validation: whether the work meets its purpose. The tests ran and passed after the last change, each claim has its evidence, the acceptance criteria are met, and the deliverable has its stated form. | V8, V17 |
| N1 | Nothing built in: the core holds no check. Every check is a pack, on only when a suite in configuration names it. With no configuration the verifier checks nothing, and says so. | V13, V23, V24, V25, V26, V27, V28, V29, V30, V31 |
| C1 | Configurable: `verifier.toml`, for a repository and for a user, with strict keys and every setting documented. It names the suites per event, the packs, their settings and their levels. | V4, V12 |
| C2 | Extensible: anyone writes packs through the interface that the shipped packs use. Packs are found by entry points or by paths, and the interface is versioned. | V13, V14 |
| C3 | Composable into any workflow: one check interface, and combinators that make a check from checks. A suite is a check. The laws are tested as properties. | V12 |
| M1 | A Mojo port: Python is the reference, and the port is a drop-in behind the same interface. It passes the same conformance cases, within a tenth of the bounds. | V11 |
| U2 | The package's names held on PyPI, and on prefix.dev for the Mojo port. | V22 |
| J1 | Life cycles: agentic products, development, research and dark factories. A life cycle is configuration: stages, the artefacts each yields, gates (each a suite) and the transitions allowed. | V23, V29, V30 |
| O1 | Documentation, including but not limited to OpenWiki, OKF and AI-XF: each format is a reader and a pack. | V24 |
| I1 | Agent protocols, A2A, A2UI and others: a reader per protocol and version, and conformance packs for their schemas, state machines and security rules. | V25 |
| Y1 | Orchestration: task graphs, delegation and handoffs, holds with time limits, budgets and deadlines, as events, with monitors for lost work, deadlock and starvation. | V26 |
| Y2 | Swarms and swaps: many agents managed and organised together, and one agent taking over another's work. | V28 |
| Z1 | Sandboxes: an agent's actions checked against its sandbox and policy, and validators that run code run it inside a sandbox. Sandbox backends are packs. | V27 |
| K1 | The checks that agents are asked to run by hand, such as licence checks, become packs that run at the event they guard. | V7, V10, V13 |
| T1 | Kinds: each part of a message may declare its kind with a tag whose syntax is a setting. Where none is declared, the kind is inferred. | V3 |
| R1 | Relevance: a check runs only where its kind applies and its expected value beats its cost. | V9 |
| A1 | Well-founded methods: deontic logic, proof, Bayesian reasoning, control, automata, types, algebra, abduction, decision theory, calculi, category theory, constraint satisfaction, information theory, state machines and probability, each with its job (the architecture's section 4). | V4, V5, V9, V12 |
| D1 | A sound architecture, reviewed, with a test of the rules of dependency between its layers. | V1 |
| S1 | Low overhead: a 20 KB message checked within 50 ms, and a tool call judged within 10 ms, both at the 99th percentile on one core in Python; the Mojo port takes a tenth of each. No network and no language model on the common path. | V2, V6, V11 |
| S2 | Flexibility at no cost: what is not configured costs nothing. A pack that no suite names is never imported, and suites are compiled once into a flat plan. | V2, V12, V14 |
| B1 | Ideas from comparable open tools taken as designs, each licence read first: ratchet (MIT) first. | V19 |
| L1 | Licensed `MIT OR Apache-2.0`, and every dependency under a permissive licence. | V2, V13, V19 |
| X1 | A first outside profile: a team's rules kept in their own repository, written against the public extension API only, which proves N1 and C2 from outside. | V10 |
| X2 | Findings written as JSON and as SARIF, with documented exit codes. | V15 |
| X3 | Security: a threat model of an agent evading the checks, tests of evasion, a visible fail-open, and no network or telemetry by default. | V18 |
| X4 | A survey of comparable tools and of harnesses' hook points, each licence read first. | V19 |
| X5 | Optional validators that ask a language model: off by default, never on a hook's path, never enforcing. | V21 |
| X6 | A log of every decision as JSON lines, with the metrics of latency and false alarms. | V9 |
| X7 | Public releases, and documentation for outside use. | V20 |
| X8 | Further life cycles as opt-in packs, in two waves: first the ones most common in day-to-day work with agents, then the rest in the order users ask for them. | V29, V30 |
| X9 | A disclosure pack: terms listed in a private configuration never appear in a repository's public artefacts. | V31 |
<!-- goals:end -->

## 2. Life cycles

Four life cycles ship first as opt-in packs (V23): development, research, an agentic product, and a dark factory, where no person is in the loop, so gates enforce and escalations are findings. Further life cycles follow in two waves (X8): the first wave is the most common in day-to-day work with agents (V29), and the second comes in the order users ask for it (V30).

Each life cycle is configuration: its stages, the artefacts each stage yields, the gates between stages (each a suite of checks) and the transitions allowed. A user's own life cycle needs no pack at all.

| Life cycle | Stages | Wave |
| --- | --- | --- |
| Requirements | proposed, refined, accepted, implemented, verified, retired | first |
| Work items | opened, assigned, in progress, in review, done | first |
| Dependencies | proposed, reviewed, approved, pinned, upgraded, removed | first |
| Releases | built, tested, staged, released, rolled back if needed | first |
| Support tickets | received, triaged, answered, resolved, closed or reopened | first |
| Experiments | hypothesis, design, run, analysis, conclusion | first |
| Models | data gathered, trained, evaluated, deployed, monitored, retrained or retired | second |
| Prompts and agent configurations | drafted, evaluated, released, monitored, revised | second |
| Agents themselves | commissioned, configured, evaluated, deployed, supervised, swapped or retired | second |
| Evaluation sets | built, checked for contamination, frozen, refreshed | second |
| Knowledge and documents | drafted, reviewed, published, stale, refreshed or retired | second |
| Decisions | proposed, accepted, superseded or deprecated | second |
| Incidents | detected, triaged, mitigated, resolved, reviewed, actions closed | second |
| Vulnerabilities | reported, triaged, fixed, verified, disclosed | second |
| APIs | designed, reviewed, released, deprecated, retired | second |
| Infrastructure changes | planned, reviewed, applied, checked for drift | second |
| Data products | ingested, validated, transformed, published, deprecated | second |
| Compliance | control defined, evidence gathered, assessed, findings raised, remediated | second |

## 3. The packages

### 3.1 The order of the work

```text
first       V1 review  V19 survey
             |
foundation  V2 skeleton -- V12 composition -- V3 reading -- V4 rules
             |
engine      V5 state  V6 protocol, Claude Code  V9 planner
             |
packs       V13 general packs  V7 guidance lint  V8 evidence
            V31 disclosure  V17 validation  V21 model judge (Q5)
             |
outside     V14 extension API  V15 outputs and CI  V16 adapters
            V18 security  V20 releases and docs  V22 names (Q7)
            V10 a first outside profile
             |
breadth     V23 life cycles  V24 documentation  V25 protocols
            V26 orchestration -- V28 swarms and swaps  V27 sandboxes
            V23 -- V29 more life cycles (first wave) -- V30 (second)
             |
Mojo        V11 the port
```

### 3.2 The packages

<!-- packages:start -->
| # | Package | Track | Size | Needs | Goals |
| --- | --- | --- | --- | --- | --- |
| V1 | A review of the architecture and the roadmap by a contributor who did not write them | review | S | none | D1 |
| V2 | The repository and the product's skeleton: package metadata, the core and the packs laid out apart, a release line, the checks, the benchmarks' skeleton | foundation | M | none | G2, P1, S1, S2, L1 |
| V3 | Reading and the data model, kinds and types: any agent's messages, tool calls, diffs, files and records | engine | M | V2, V12 | G1, T1, E1 |
| V4 | The rule language, its compiler, the plan cache, fixtures and levels | engine | L | V3 | C1, E1, A1 |
| V5 | State and temporal monitors, within a session and across sessions | engine | M | V4 | A1, E1 |
| V6 | The harness protocol and the first adapter: JSON over standard input and output, a resident process, Claude Code's hooks, the shell lexer | engine | L | V4 | G1, S1 |
| V7 | Guidance lint, as a pack | packs | S | V4 | K1 |
| V8 | Evidence: each reported claim against its witness, and constraints across a message and its copies | validation | M | V5 | E2 |
| V9 | The planner (only relevant checks run), kinds inferred, learning from corrections, the decisions' log | engine | M | V5 | R1, A1, X6 |
| V10 | A first outside profile: a team's rules in their own repository, written against the public extension API only | outside | M | V4, V12, V14 | K1, X1 |
| V11 | The Mojo port: a drop-in behind the same interface, with conformance cases | port | L | V5, V6 | M1, S1 |
| V12 | Composition: the check interface, the combinators, suites from configuration, the laws as property tests | foundation | M | V2 | C3, C1, A1, S2 |
| V13 | The first general packs, each opt-in and none on by default: licences, secrets, git safety, shell safety, file scope | packs | M | V4, V6, V12, V14 | K1, N1, C2, L1 |
| V14 | The extension API: packs by anyone, found by entry points or by path, under a versioned interface; the pack author's guide | outside | M | V12, V4 | C2, G2, S2 |
| V15 | Outputs and workflows: findings as JSON and SARIF, exit codes, a GitHub Action, pre-commit and git hooks | outside | M | V12, V3 | G1, G2, X2 |
| V16 | More harness adapters, in the order the survey gives (docs/SURVEY.md, section 4): Codex's and Gemini CLI's hooks, an MCP gateway, coding agents' plugins, agent frameworks' guardrails | outside | M | V6, V19 | G1 |
| V17 | Validation packs: tests ran and passed after the last change, acceptance criteria, the deliverable against its task's stated form | validation | M | V8, V12 | E2 |
| V18 | Security: a threat model of an agent evading checks, evasion tests, failing open visibly, no network and no telemetry by default | outside | M | V6 | X3 |
| V19 | A survey of comparable tools and of harnesses' hook points, each licence read before any idea is used | survey | S | none | B1, X4, L1 |
| V20 | Releases and documentation for outside use: the package's name, versions, a release workflow, documentation and examples for three workflows | outside | M | V2, V14, V15 | G2, P1, X7 |
| V21 | Optional validators that ask a language model: off by default, never on a hook's path, never enforcing | validation | S | V17 | X5 |
| V22 | Hold the names: a first small working release on PyPI as agent-verifier, by trusted publishing from this repository, and a channel on prefix.dev for the Mojo port | outside | S | V2, V12 | U2 |
| V23 | Life cycles: stages, artefacts, gates and transitions in configuration, a suite per gate, and life cycles shipped as opt-in packs: development, research, agentic product, dark factory | breadth | M | V5, V12 | J1, N1 |
| V24 | Documentation: readers of documentation formats, and packs that verify them: OKF bundles, OpenWiki wikis, Markdown, and the others the survey names | breadth | M | V3, V14, V19 | O1, N1 |
| V25 | Agent protocols: readers and conformance packs for A2A, A2UI and the others the survey names (MCP, AG-UI) | breadth | M | V6, V14, V19 | I1, N1 |
| V26 | Orchestration: task graphs, delegation and handoffs, holds with time limits, budgets and deadlines, with monitors for lost work, deadlock and starvation | breadth | M | V5, V12 | Y1, N1 |
| V27 | Sandboxes: checking an agent's use of its sandbox, and running validators that execute code inside one, through a backend that is a pack | breadth | M | V6, V17 | Z1, N1 |
| V28 | Swarms and swaps: verifying how many agents are managed and organised together (membership, roles, assignment, capacity, conflicts), and how one agent takes over another's work | breadth | M | V26 | Y2, N1 |
| V29 | More life cycles, first wave, as opt-in packs: requirements, work items, dependencies, releases, support tickets, experiments | breadth | M | V23 | X8, J1, N1 |
| V30 | More life cycles, second wave, as opt-in packs: models, prompts and agent configurations, agents themselves, evaluation sets, knowledge, decisions, incidents, vulnerabilities, APIs, infrastructure changes, data products, compliance | breadth | M | V23 | X8, J1, N1 |
| V31 | A disclosure pack: terms listed in a private configuration never appear in a repository's public artefacts (files, commit messages, branch names, issues, pull requests, comments) | packs | S | V4, V14 | X9, N1 |
<!-- packages:end -->

Standing for every package: the licence check runs with its checks (L1).

### 3.3 What is built

As of 23 December 2026, on `main` (the pull requests that built each in brackets): V2, the skeleton (#39, #45, #57); V12, composition (#39).

In part, each with what is still to come:

- V3, reading and the data model: the first core's records of a change, a push, a message, a tool call and commits (#39); still to come are the one data model of the architecture's section 5.1, kinds declared by a tag, and the types that packs declare.
- V6, the harness protocol: `verify decide` and `verify serve` (#53, #59), and since that date the shell lexer (#76); still to come are Claude Code's hooks.
- V7, guidance lint: the pack `guidance` (#45, #57), which checks references, lost statements and the length of prose; still to come are contradictions between guidance files, rules with no test, and the index of the rules.
- V8, evidence: the pack `records` (#45, #57), which checks totals, numbering and copies within and across files; still to come is each claim checked against its witness.
- V13, the first general packs: `licences` (#45, #57, #85, #91) and `git-safety` (#45, #57); still to come are secrets, shell safety and file scope.
- V14, the extension interface (#39, #53, #64): packs are found by entry points or a path, under a versioned interface, and loaded only when a suite names them; a template and the pack author's guide are in `PACKS.md`. Still to come is the test its done criteria ask for, a pack made from the template outside this repository.
- V15, outputs: findings as JSON and the exit codes (#39, #53, #60 and after); still to come are SARIF, the GitHub Action, and the pre-commit and git hooks.
- V17, validation packs: the pack `test-reports` (#85), which counts the tests that ran and were skipped; still to come are tests run after the last change, acceptance criteria, and the deliverable against its stated form.
- V23, life cycles: the pack `lifecycle-definition` (#68, #87, #89), which checks a life cycle written as YAML; still to come are life cycles as configuration, a suite per gate, and the four life cycles shipped as packs.
- V31, the disclosure pack: `disclosure` (#45, #57, #77, #81, #91), which covers files and their names, commit and tag messages, branch and tag names, past commits with `--history`, and a text or what an agent gives to a tool before it goes out. Issues, pull requests and comments are checked only as texts before they are posted, not once they are on the tracker.

The packs `readings` (#81) and `plans` (#45, #57) are the maintainers' own checks and belong to no package. V2 was built before this review (V1), so its need on V1 is taken out.

## 4. Decisions taken

| # | Question | Decision |
| --- | --- | --- |
| Q2 | The licence | `MIT OR Apache-2.0`: a user takes either, and a contribution comes under both |
| Q3 | The bounds of S1 | as S1 states them, as first bounds |
| Q5 | Validators that ask a language model (X5, V21) | allowed: off by default, never on a hook's path, never enforcing |
| Q7 | Holding the names (U2) | PyPI: a first small working release, 0.1.0a1, once the core runs (V2, V12), by a trusted publisher. Mojo: the organisation's own channel on prefix.dev |
| Q8 | What AI-XF is (O1) | the AI eXchange Format, [DavidROliverBA/ai-xf-format](https://github.com/DavidROliverBA/ai-xf-format), v0.6.2, MIT: a strict superset of OKF v0.3 |
| Q9 | Agent swaps (Y2) | both readings: swarms of agents, and one agent taking over another's work |

## 5. Tests

Every test is built around a fault planted on purpose, which it must catch; a test that cannot fail proves nothing.

| Area | What it measures | A planted fault it must catch |
| --- | --- | --- |
| Architecture | every import against the table of layers | a core module that imports a pack |
| Genericity | the core names no project, no team's rule, no harness and no host; with no configuration nothing runs | a check added to the core, or a project's word in it |
| Surfaces | each way in, end to end through its entry point | a failure inside an entry point that is swallowed |
| Packaging | a fresh install, the extras, the release workflow, the names | a pack installed with the core by default |
| Rules | each rule's fixtures; the consistency of a rule set; the monitors on recorded conversations | a rule that both obliges and forbids one thing |
| Validation | stale test runs, unmet criteria, claims without evidence | a claim whose number differs from its witness |
| Configuration | strict keys, levels, suites, the precedence of files | an unknown key accepted |
| Extension | a pack from outside loads and runs; versions are checked | an incompatible interface version accepted |
| Composition | the laws of the combinators | a combinator that breaks associativity |
| Port | the conformance cases, on the reference and the port | a port that differs on one case |
| Packs | each pack's fixtures and settings | a pack that runs when no suite names it |
| Planner | only relevant checks run; kinds inferred at a stated accuracy | an irrelevant check that runs |
| Speed | the gates of S1, and the cost of flexibility of S2: start-up and memory with every pack installed and none configured; nested combinators against the same checks written flat | a planted slow check; an unconfigured pack imported at start-up |
| Licences | every dependency and every file copied in is permissive | a dependency under a licence that is not permissive |
| Security | the threat model's evasions | a command hidden in an environment prefix |
| Life cycles | each shipped life cycle's gates and transitions; a user's life cycle runs unchanged | a transition that skips a gate |
| Documentation | each format's rules, AI-XF's at each conformance level; formats from outside plug in | an OKF file without its type, a dead link, or an AI-XF link not mirrored in the body |
| Protocols | each protocol's schemas, state machines and security rules | an A2A task that moves back from completed, or code in an A2UI message |
| Orchestration | the monitors of handoffs, holds, time limits, budgets and waits | a task handed off and never picked up |
| Sandboxes | actions within the policy; validators inside the sandbox | a write outside the sandbox's paths |
| Disclosure | no listed term in what a change or a post would publish; the terms kept outside the repository | a listed name planted in a file, a commit message or an issue's body |
| Roadmap probe | this roadmap against its packages and issues | a goal that no package covers |

## 6. The roadmap's own probe

`python3 docs/roadmap/check_roadmap.py` checks this file against `docs/roadmap/packages.json`: every package has its fields, every need names a package, the needs have no cycle, and every goal is defined and covered. `--write` rewrites the two generated tables, and `--github OWNER/REPO` also checks that issue #*n* is package V*n* under its title, and that the epic is in place.
