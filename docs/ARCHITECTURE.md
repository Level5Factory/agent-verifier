# agent-verifier: the architecture, for review

| | |
| --- | --- |
| Where it lives | This file, `docs/ARCHITECTURE.md` in [Level5Factory/agent-verifier](https://github.com/Level5Factory/agent-verifier). |
| Issue | #1 (V1) |
| Goals | [`docs/ROADMAP.md`](ROADMAP.md), section 1 |
| State | version 0.4. Reviewed (V1) on 23 December 2026: the findings and their answers are on #1. Of what is described here, only a first core and nine packs exist: the check interface and the combinators (section 5.8), suites from `verifier.toml`, packs, the harness protocol, and the command line as section 6 marks it. [`PACKS.md`](PACKS.md) describes them as they are. |

## 1. What it is for

agent-verifier adds verification and validation to any AI agent's workflow, in any project. It checks what an agent says and does against rules chosen in configuration, and whether its work meets its purpose, and it answers within a few milliseconds. The rules come from wherever their user keeps them: guidance files (`AGENTS.md`, `CLAUDE.md`, skills), standing instructions, a team's written policies.

It is a product of its own, and **nothing is built in**: the core holds no check, the licence check included. Every check is a pack, on only when configuration names it. The ten areas below are what packs cover. The core knows none of them, and any one team's rules are a profile kept outside the product.

The example rules below are illustrations from everyday uses of agents: a support desk, a travel desk, a documentation site, a data team. None is shipped on.

| # | Area | What is verified | Example rules |
| --- | --- | --- | --- |
| 1 | Messages | every message an agent sends to a person, and its copies elsewhere | a support reply names the ticket it answers; a travel summary gives each booking's date and place; a reply quotes no other customer's data |
| 2 | Actions | an agent's tool calls: shell commands, file writes, git | no deletion outside the working folder; no package installed without a pinned version; no script fetched from the network and piped to a shell |
| 3 | Guidance | the guidance files themselves | lint; contradictions between files; a rule with no test; stale paths and links |
| 4 | Coordination | how several agents share work: tasks taken, handed over, finished | a task is done by one agent, not two; work handed over arrives with its notes; no agent waits on another in a cycle |
| 5 | Changes | commits, change requests, versions | a change says what it fixes; the version rises when the public interface changes |
| 6 | Instructions | what a person tells an agent during a session | an instruction given once still holds later; a withdrawn instruction is not acted on |
| 7 | Evidence | the figures and claims an agent reports | each figure is found in the source it cites: a file, a log, a query, a page |
| 8 | Budgets | the resources an agent spends | API calls, tokens, time and money stay within the budget given; a long job says what it has spent |
| 9 | Repository rules | licences, rules of dependency, tests with planted faults | the checks that agents are asked to run by hand, moved in (section 1.1) |
| 10 | Time | dates, durations, schedules | a deadline given in a reply falls on a working day; a reminder is set in the time zone it was asked in |

### 1.1 Checks that agents run by hand today, moved in

Many projects ask their agents to run scripts by hand: a licence scan, a secret scan, a check that a plan matches its issues. Each costs the agent time and tokens, and each depends on the agent remembering it. In the verifier, each becomes a pack that runs on its own at the event it guards, when configuration names it. A hook answers with findings only, so an agent pays nothing while all is well. The general packs ship from this repository, opt-in. A team's own conventions go to that team's profile, outside this repository.

| Check | Pack | Runs at |
| --- | --- | --- |
| Licences: no code borrowed under a licence the project does not allow | `licences` | a write to a manifest or a vendored path; before a commit and a merge |
| No secret committed | `secrets` | before a commit |
| Git safety: protected branches kept from force-pushes and deletion | `git-safety` | before the git command |
| Shell safety | `shell-safety` | before the command |
| The paths an agent may write | `file-scope` | before a write |
| Guidance lint | `guidance` | when a guidance file changes |
| A plan against its issues | `plans` | before a commit that touches a plan |
| No listed term in what is published | `disclosure` | before a push, a merge or a post |

The licence pack comes first. Each pack keeps the tests of the script it replaces as fixtures, and that script then calls the verifier until its callers have moved.

Of these, `licences`, `git-safety`, `guidance`, `plans` and `disclosure` are built; `secrets`, `shell-safety` and `file-scope` are planned (V13). Four built packs are not in this table, because no script is moved in for them: `readings`, `records`, `test-reports` and `lifecycle-definition`. [`PACKS.md`](PACKS.md), section 3, lists every pack as it is.

### 1.2 Wider areas, as packs too

Beyond the ten areas, packs verify and validate:
- life cycles: agentic products, development, research and dark factories;
- documentation, including OpenWiki, OKF and AI-XF (the AI eXchange Format, a strict superset of OKF);
- agent protocols such as A2A and A2UI;
- orchestration;
- sandbox use;
- swarms of agents, and swaps of one agent for another.

Nothing of them is built in. Each is a set of packs over the same core:
- **Life cycles** are configuration: stages, gates (each a suite) and transitions, with the state of each piece of work kept by the monitors (section 5.3).
- **Documentation formats and agent protocols** are readers that turn their inputs into the data model (section 5.1), with packs for their rules.
- **Orchestration, swarms and swaps** are events of tasks, holds and handoffs, under temporal monitors.
- **A sandbox** is a backend behind one interface. Validators run code through it, and a pack checks an agent's actions against its policy.

The roadmap, [`docs/ROADMAP.md`](ROADMAP.md), holds their goals and packages (V23 to V30).

## 2. Principles

| Principle | What it means |
| --- | --- |
| Nothing built in | The core holds no check. Every check, the licence check included, is a pack, on only when a suite in configuration names it; with no configuration the verifier checks nothing and says so. |
| For any workflow | No part of the core assumes a project, a harness, a host or a team's rules. Harnesses reach it through one protocol (section 6). |
| Flexibility at no cost | What is not configured costs nothing: packs are loaded only when a suite names them, and suites are compiled once into a flat plan, so nested combinators cost what the same checks written by hand cost. Gates measure it. |
| Low overhead | No language model and no network on the common path. Only the rules of the kinds in hand run. The bounds: a message of up to 20 KB checked within 50 ms, and a tool call judged within 10 ms, both at the 99th percentile on one core in Python; the Mojo port within a tenth of each (5 ms and 1 ms). Benchmarks and a gate hold them (section 7). |
| Composable | Every check has one interface, and checks combine into suites that are themselves checks, so a repository assembles its own from the verifier's packs and its own checks (section 5.8). |
| Deterministic | The same input and rules give the same findings, in the same order, on every machine. |
| Relevant only | A check runs when its kind applies and its expected value beats its cost (section 5.6). |
| Explains | Every finding names its rule, the part it read, why it holds (a derivation) and the fix. |
| Fails open, visibly | An internal error never blocks the agent's work. It is logged, and after three in a session the verifier stands down for that session and says so (from ratchet's breaker). What waits for a pass, such as a merge or a push, gets a third outcome, "could not check", which is never a pass. The first core has the third outcome, which `verify run` prints as `unchecked`; the breaker is planned, with V18. |
| Pure core | The core does no input or output: reading files, git and the hosting service sit at the edge, so the core is tested and ported alone. |
| Python first, a Mojo port | The Python version is the reference. The Mojo port passes the same conformance cases and drops in behind the same face. Porting rules hold from the first line (section 7). |
| Licences | The verifier is licensed `MIT OR Apache-2.0`: a user takes either, and a contribution comes under both. Every dependency is permissive. Code taken from ratchet keeps its MIT notice. |

## 3. The layers

```text
surfaces   command line, agent hooks, git hooks, CI, library
learning   false-alarm rates from corrections; thresholds
explaining derivations, the likeliest cause, the fix
choosing   which checks run: kind, cost, expected value
state      the conversation and the session: automata, temporal
           monitors, instructions, tasks, open questions
rules      deontic rules, constraints, witnesses
types      the kinds as record types, checked
kinds      tags read; untagged parts classified
reading    messages, tool calls, diffs, records, into one model
- - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
packs      every check: opt-in, named in configuration; none in core
```

| Layer | Its one job | Formalisms (section 4) |
| --- | --- | --- |
| reading | turn a message, a tool call, a diff or a record into the one data model (section 5.1); lex shell commands | automata (the lexer) |
| kinds | the declared kind of each message and part, from a tag whose syntax is a setting; a kind inferred where none is declared, and a declared kind that the content belies flagged | Bayesian reasoning, probability |
| types | each kind a record type: required and optional fields and their forms; subtypes | types, category theory |
| rules | the obligations, permissions and prohibitions of each kind; constraints across a message and its copies; the witnesses of reported figures | deontic logic, constraint satisfaction, proof, algebra, calculi |
| state | what persists across messages and tool calls: instructions given and withdrawn, tasks taken and released, files changed and the tests run since | automata and state machines, temporal logic |
| choosing | which checks run for this input | decision theory |
| explaining | each finding's derivation and likeliest cause, and the fix | abduction, calculi |
| learning | each rule's false-alarm rate from its users' corrections; thresholds kept on target | Bayesian reasoning, control, information theory |
| surfaces | the ways in (section 6) | none |

**The rules of dependency.** A layer uses only the layers below it. The core layers know no area, and an area reaches the core only through its public interfaces. A test reads every module's imports against the table of layers and fails on a breach.

**The layers as built.** The figure above is the target. The first core has its own table, and `tests/test_layers.py` holds every import to it, lowest first: the records, matching and the shell lexer (`model`, `match`, `shell`); the check interface (`check`); composition and the extension interface (`compose`, `ext`); configuration and fixtures (`config`, `fixtures`, `damage`); outputs (`output`); the harness protocol and the edge (`protocol`, `edge`, `edge.archives`, `edge.command`, then `edge.repository`); the package's face (`__init__`); and the surfaces (`serve`, `cli`, `__main__`). `model`, `match`, `shell`, `check` and `compose` do no input or output. The target's layers from reading to learning have no module yet: each comes with its package (reading, kinds and types with V3, and kinds inferred with V9; rules with V4; state with V5; choosing, as the planner, and learning with V9; explaining has no package yet), and the test's table grows with them.

## 4. Each formalism and its job

| Formalism | Its job | Where |
| --- | --- | --- |
| Types | kinds as record types with required fields and their forms; subtyping (a release note is a document with a version and a date) | types |
| Deontic logic | rules as O (obligatory), P (permitted) and F (forbidden), conditioned on kind and context; contrary-to-duty repairs (a booking that cannot be confirmed must be cancelled, and the traveller told); a consistency check that no kind is under O(p) and F(p) at once | rules |
| Automata and state machines | the shell lexer; a document's layout as a regular language (title, summary, sections, sign-off); the conversation and the session as state machines | reading, state |
| Temporal logic | rules over sequences, as monitors (past-time LTL, checked online in constant memory per rule): a file is read before it is edited; a withdrawn instruction is not acted on; a closed ticket is not reopened without a reason; tests run after the last change before the turn ends | state |
| Constraint satisfaction | the figures, counts and links of a document agree with each other and with its sources; the smallest set of broken constraints is reported | rules |
| Proof | each claimed result carries a witness, and the verifier discharges the obligation by finding the figure there; the rule set's consistency is proved by checking every kind | rules |
| Bayesian reasoning, probability | the kind of an untagged part inferred (a naive Bayes model over cheap features); each rule's false-alarm rate as a Beta posterior updated by its users' corrections, which ranks findings by confidence | kinds, learning |
| Abduction | the likeliest explanation of each failure (a missing part, a wrong kind, a stale input) and the fix it implies | explaining |
| Decision theory | a check runs when the chance of a breach, times its cost if missed, exceeds the check's cost (time, requests); structural checks always run, witness lookups only where figures are reported | choosing |
| Algebra | a check maps an input to its findings, and checks form a commutative monoid under union, with the empty check as unit, so the verifier is assembled from small checks, each tested alone; the combinators of section 5.8 keep their laws, which are tested | rules, composition |
| Category theory | kinds and their refinements form an order, and the map from a kind to its rules is monotone: a refinement keeps every duty of its parent, which a test checks. A document and its rendered copy are a structure-preserving pair. Checks compose like arrows: composition is associative and the empty check is its identity (section 5.8). | types, composition |
| Calculi | the rule language: a small calculus with a stated syntax and meaning, whose evaluation leaves a derivation for every finding | rules, explaining |
| Information theory | repetition within a message, and novelty against what a person has already been sent, by compression; parts that add little are flagged | learning |
| Control | thresholds (length, repetition, confidence) tuned by feedback towards a stated false-alarm rate; the weakest fit, kept small | learning |

## 5. The design

### 5.1 The data model

Every record has named fields of fixed types (porting rule 1). The table is the target. The first core's records are in `src/agent_verifier/model.py`: an input is a surface (`change`, `push`, `message`, `tool`, `commits`) and its named parts, each with its kind. V3 brings the two together.

| Record | Fields |
| --- | --- |
| Input | its surface (message, record, tool call, diff, file), its text or payload, its time in nanoseconds, its session and its source |
| Item | a part of a message: heading, declared kind, inferred kind with its probability, span |
| ToolCall | the tool, its program and arguments (lexed), its env prefixes and pipes, paths written. So far the tool's name and whether it failed; the texts of its input and output are parts |
| Rule | id, area, kinds it applies to, modality (O, P, F), condition, level (shadow, warn, ask, enforce), cost, provenance (the file and line of the rule it comes from, with its quote), fixtures (`ok:`, `bad:`) |
| Finding | rule, level, the part read, the derivation, the likeliest cause, the fix, the confidence |
| Decision | allow, warn (lines), ask, deny (reason): what a hook answers |
| State | a session's instructions, tasks, open questions, tests run, the monitors' states; appended as JSON lines of at most 4 KB, with no locks (from ratchet) |

### 5.2 Rules and where they come from

- **Rule files.** Rules live in one TOML file per area, with strict keys. Each rule names its provenance: the guidance file and line it enforces, or the policy it comes from.
- **Fixtures.** Each rule carries `ok:` and `bad:` fixtures, which are its tests (from ratchet).
- **Compiled once.** Rules are compiled into a plan, which is kept with a stamp of each input file (its time and size). The plan is rebuilt only when one of them changes (from ratchet), so a check pays nothing for compilation.
- **Enforcement levels.** Each rule has a level: shadow (logged only), warn, ask (a person must agree), enforce (denied). A new rule starts in shadow, and its level rises only with its false-alarm rate under its bound (section 5.6).

### 5.3 The conversation's state and the temporal monitors

- **What is kept.** Each session keeps the state that rules over sequences need. Each monitor is a small automaton compiled from a past-time temporal formula, and it is updated in constant time per input.
- **Shared across sessions.** State that outlives a session, such as tasks in progress, is read through a pack's adapter at a session's start, with one request per source, and kept in the state. The core reads no outside system itself.

### 5.4 Witnesses

- **What a witness is.** A reported figure carries its witness: a link to the file, log, query result or page that holds it.
- **How it is checked.** The verifier fetches each witness once, finds the figure there, and keeps the answer for the session.
- **When.** This is the only check that uses the network. It runs only where figures are reported, and never on the hook path of a tool call.

### 5.5 Kinds inferred

- **When.** A part with no tag gets the likeliest kind from cheap features: its tables, numbers, bold labels and links.
- **A mismatch.** A tag whose kind the content contradicts is a finding with its probability, for example a part tagged as a summary that brings figures found nowhere else in the message.
- **The model.** It is trained on messages whose kinds are known. Its parameters are a table kept in the repository, so the result is deterministic.

### 5.6 Choosing what runs

Each rule declares its cost class:
- structural (microseconds);
- textual (a pass over the text);
- stateful (the session's monitors);
- networked (witnesses).

For an input, the planner takes the rules of its kinds and, for each, the probability of a breach from the learning layer. It runs the rule when that probability times the stated cost of a missed breach exceeds the rule's cost. Structural rules always run; networked rules run only where figures are reported.

### 5.7 Learning

- **The record.** Each correction by a user ("this finding was wrong", or a breach the verifier missed) is kept with its rule.
- **What it updates.** A Beta posterior of each rule's false-alarm and miss rates.
- **What it moves.** A rule rises a level only while its false-alarm rate stays under its bound, and falls a level when it does not. The adjustment is bounded, and every change is logged.

### 5.8 Composition

- **One interface.** A check takes an input and returns findings. It declares:
  - what it reads (the kinds of input);
  - its cost class (section 5.6);
  - its level;
  - its provenance.

  It does no input or output itself.
- **The combinators.** Each makes a check from checks, so a suite is a check and nests.

| Combinator | Meaning |
| --- | --- |
| `all(a, b, ...)` | every check runs; the findings are joined |
| `gate(a, b)` | `b` runs only when `a` finished and found nothing at the level `enforce` (a merge gate: tests before merge) |
| `when(p, a)` | `a` runs only where `p` holds: a surface, a kind, a path, an event, a tool; planned: a repository |
| `each(part, a)` | `a` runs on each part: a changed file, a commit message, a text to be sent, a value of a tool call; planned: an item of a message, a dependency |
| `first(a, b, ...)` | the first in which a check runs is the only one that does (a fallback) |
| `at(level, a)` | `a` with its findings raised or lowered to a level (shadow, warn, ask, enforce) |
| `new(a)` | `a` without what its checks would also have said before the change, as far as a finding says which line and text it is about |

- **Suites from configuration.** A repository declares its suites in `verifier.toml`, one per event, from named packs and its own checks. Its own are a pack too, a module with the same interface, found by the path that `verifier.toml` gives. For example: `[suite.pre-merge] all = ["licences", "secrets", "plans"]`.
- **The laws.** Each is a property test over generated checks and inputs:
  - `all` is associative and commutative, with the empty check as its unit; findings are compared in a fixed order;
  - `gate` and `first` are associative;
  - `when(p, when(q, a))` equals `when(p and q, a)`;
  - `each` and `when` distribute over `all`;
  - `new` stands at each check by itself: `new(gate(a, b))` equals `gate(new(a), new(b))`, and so for every other combinator.

  The laws make a suite's meaning independent of how it was grouped, so suites can be split, merged and run in parallel safely.
- **Across the port.** The Mojo port keeps the interface, so a suite may hold ported checks and Python ones.

## 6. The surfaces

| Surface | Use | State |
| --- | --- | --- |
| Command line | `verify run EVENT` (a change, a whole repository, a push, every commit or a message), `verify decide` (one event of the harness protocol), `verify serve` (one after another), `verify test` (the fixtures, with `--damaged` damaged ones too), `verify packs`; planned: `verify record URL`, `verify lint`, `verify bench` | `run`, `decide`, `serve`, `test` and `packs` work |
| Agent hooks | before a tool runs, after it, and at the end of a turn, in the harnesses that offer them. A hook answers allow, warn, ask or deny with a fix. A resident process answers, so no start-up cost falls on each call; if it is not running, a one-shot process does the same work more slowly. | one command works for Claude Code, Codex, Gemini CLI, Qwen Code and Grok Build, and for the format that several others share ([`adapters/hooks`](../adapters/hooks/README.md)), with a process for each step. The resident process is not connected to it yet. [`CONNECTIONS.md`](CONNECTIONS.md) lists the other harnesses |
| Git hooks and CI | the repository's rules on commits and change requests, run locally first and in CI where the project runs it. The checks of section 1.1 run here at their events. | the command works in both; nothing sets it up yet |
| Library | `agent_verifier.check(input) -> [Finding]`; a team's profile calls it in place of its own scripts | planned |
| Harness protocol | any harness: an event in (before a tool, after it, a message, a turn's end) and a decision out (allow, warn, ask, deny, with findings), as JSON over standard input and output, answered by the resident process | works ([`PROTOCOL.md`](PROTOCOL.md)) |
| Outputs | findings as text, JSON and SARIF, with documented exit codes | text, JSON and exit codes work; SARIF is planned |

## 7. Speed, and the Mojo port

- **Benchmarks.** Fixed workloads: a 20 KB message, a 2 KB message, a tool call, a turn's end over 50 changed files, and compiling the rules. Each is measured as a distribution in every build, with a gate that fails on a slowdown beyond its measuring error.
- **The boundary of the port.** Ported: reading and lexing, kinds, types, rules, state and the monitors, choosing. Staying in Python: the surfaces, the edge that reaches outside services, and learning.
- **The porting rules, from the first line:** typed fixed records; whole numbers for time; nothing that only Python has in what a result depends on; known bounds (the largest message, rules and state); one table of layouts.

## 8. What comes from ratchet, and what is new here

[itsthecsguy/ratchet](https://github.com/itsthecsguy/ratchet) is MIT ("Copyright (c) 2026 Ratchet Contributors"), read on 16 December 2026 at `36c9305`. It is written in Rust.

| Taken from ratchet | New here |
| --- | --- |
| rules from guidance files; fixtures `ok:` and `bad:` | messages and their copies, coordination, instructions, evidence, budgets, time |
| hooks before and after tool calls and at a turn's end, answering with a fix | types and deontic rules by kind; constraints; witnesses |
| the shell lexer's reach: `sh -c`, pipes, environment prefixes | temporal monitors across a session and across sessions |
| levels shadow, warn, ask, enforce | the planner by expected value; learning from corrections |
| a plan cached by its inputs' stamps; appends without locks; a breaker after repeated internal errors | the Mojo port |
| no language model in enforcement | the same |

Its ideas are taken as designs. Its code is ported to Python only where that saves work, and each such file keeps ratchet's MIT notice.

## 9. Tests

- **Each rule:** its `ok:` and `bad:` fixtures.
- **Each layer:** tests with planted faults; for the planner, a planted irrelevant check that must not run.
- **The rules over kinds:** a test that a refined kind keeps every duty of its parent, and a test that the rule set is consistent.
- **The monitors:** run over recorded conversations, synthetic ones and ones shared with consent and stripped of personal data, with every finding reviewed.
- **The port:** conformance cases, the same inputs and findings for the reference and the port.
- **Speed:** the benchmarks and their gate.

## 10. The work packages

They are in [`docs/ROADMAP.md`](ROADMAP.md), section 3, written from `docs/roadmap/packages.json`. They are issues #1 to #31 of this repository, so that V*n* is #*n*.

## 11. Decisions and open questions

The decisions taken so far are in [`docs/ROADMAP.md`](ROADMAP.md), section 4. A new question goes on an issue.
