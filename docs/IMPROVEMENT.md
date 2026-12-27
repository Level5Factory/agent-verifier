# How agent-verifier is reviewed and improved

The verifier asks others to back what they claim, and holds its own development to the same. How to look back and outside, how to say what is a fact, how to choose between alternatives and when to stop is in [Improving on purpose](https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/improving.md), a guide for any project. It holds here too. This page has only what is special to the verifier.

## 1. What a review looks at here

| | Look here |
| --- | --- |
| Once a week, back | at the counts of the guide, and at those of section 2 that a merged change could have moved |
| Once a month, outside | at what changed in the tools and standards that [`SURVEY.md`](SURVEY.md) names, and at what this project could add that is not known yet. At most one experiment, and at most five proposals, each with what would prove it wrong |

A review does not change the product. What it finds comes here as an issue or a test. Each monthly look also answers three questions in words. Would somebody new understand the last three findings that the verifier gave here, and know what to do? Which rule of this project did nobody need? Which assumption has been in use longest without a test?

## 2. What is measured beside the counts of the guide

None of these is a gate, except where the last column says so, because a measure that is made a target soon stops measuring. What can't be counted is written as "unknown", and never as zero.

| Measure | How it is counted | Gate |
| --- | --- | --- |
| Silent passes | results that say "pass" although the input was missing, empty, cut or not readable. `verify test --damaged` looks for some of them, as far as the fixtures of a pack lead there | each one is a fault, as [`REVIEW.md`](../REVIEW.md) says |
| False alarms | findings on input that is right, out of all such input that was tried | none yet |
| Planted faults caught | small faults put into one module, one at a time: how many does a test notice? | none: look at each one that no test noticed |
| Speed and memory | `bench/bench.py`, against the bounds of the architecture | yes |
| Length of the answers | `tests/test_cost.py`, as [`COST.md`](COST.md) says | yes |
| Late findings | share of the blocking findings of a second or later review that lie on lines which an earlier reviewed commit already had. Many of them mean that the first review did not look at everything | none |
| Findings that a program could have made | share of the blocking findings, judged by two readers apart from each other, with their agreement | none: which test is missing? |

## 3. Experiments

The guide says how to compare alternatives. Two more rules:

- **Run the experiment once with nothing changed**, and look at the answer. A test that fails anyway catches every planted fault, and proves nothing.
- **Give the number of runs and how far they lie apart.** Agents differ from run to run. [One study](https://arxiv.org/html/2602.07150v2), a preprint on one benchmark of programming tasks, needed about nine runs on each side to show a difference of two percentage points, and about 36 for one point.

Every source that is cited is opened again by a second reader. What a study found in its own setting is a fact about that setting. That it holds here is an inference.

## 4. Which formal method, and when

[`ARCHITECTURE.md`](ARCHITECTURE.md), section 4, says what each formalism does inside the verifier. This section is about checking the verifier itself. A proof is worth its cost where a fault is grave, the rules are small and exact, and tests can't reach all cases. The cheapest method that settles the question is taken first.

| Question | Method | State |
| --- | --- | --- |
| Do the laws of the combinators hold? | tests of each law on suites and inputs made at random from fixed seeds (`tests/test_compose.py`) | in use |
| Do two implementations agree on every small case? | try all inputs up to a size, against a simple second version | to use for the port (V11), and for the rule language's compiler (V4) |
| Can a rule never apply, or do two rules contradict each other? | an SMT solver, when the rules are written and never while an agent waits | to try with the rule language (V4) |
| Is a sequence of steps allowed, when only a part of it was seen? | a temporal monitor with three answers: yes, no, not known yet | to try with the monitors (V5) |
| Is the whole engine right? | a proof assistant | not now. The interfaces still change, and each change would need its proof again |
