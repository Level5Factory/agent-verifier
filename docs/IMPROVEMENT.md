# How agent-verifier is reviewed and improved

The verifier asks others to back what they claim. This page holds its own development to the same. It says what is measured, what counts as evidence, and when to stop.

## 1. What a review does

There are two sizes. Each goes in this order and stops as soon as there is nothing left to do. What a review finds about the product comes here as an issue or a test.

| | Every week, light | Once a month, wider |
| --- | --- | --- |
| Look back | count the measures of section 2 for what was merged since the last review. Read only what stands out: a pull request with four rounds of review or more, a check that failed three times or more, a change that was taken back | the same, and look for one cause behind several cases |
| Look around | what changed in the tools and standards that [`SURVEY.md`](SURVEY.md) names, and one question of the open proposals | what is new in the field, and where this project could add something that is not known yet |
| Try | nothing | at most one experiment, planned as section 3 says |
| Leave behind | nothing if nothing was found | a short page with at most five proposals. Each says what would prove it wrong |

A review does not change the product. It may bring tests for what it found. A proposal that is taken up becomes an issue, and then a pull request like any other.

## 2. What is measured

No single number says that the work is good. A measure that is made a target soon stops measuring, so none of these is a gate, except where the last column says so. What cannot be counted is written as "unknown", and never as zero.

**The process**

| Measure | How it is counted | What a bad value asks |
| --- | --- | --- |
| Rounds of review | reviews of one pull request until it merges. Give the mean, the median and the number with four or more | is the same kind of fault found again and again? |
| Approved at the first review | share of pull requests | could the author have found it first? |
| Late findings | share of the blocking findings of a second or later round that lie on lines which an earlier reviewed commit already had | did the first review look at everything? |
| Findings that a program could have made | share of the blocking findings, judged by two readers apart from each other, with their agreement | which test is missing? |
| Checks that failed repeatedly, comments by people, changes taken back, later fixes | [`agent-cognition measure`](https://github.com/Level5Factory/agent-cognition) counts them, and the rounds too. The last two are known only 14 days after a merge | what did the checks and the review both miss? |

**The product**

| Measure | How it is counted | Gate |
| --- | --- | --- |
| Silent passes | results that say "pass" although the input was missing, empty, cut or not readable. `verify test --damaged` looks for some of them, as far as the fixtures of a pack lead there | each one is a fault, as [`REVIEW.md`](../REVIEW.md) says |
| False alarms | findings on input that is right, out of all such input that was tried | none yet |
| Planted faults caught | small faults put into one module, one at a time: how many does a test notice? | none: look at each one that no test noticed |
| Speed and memory | `bench/bench.py`, against the bounds of the architecture | yes |
| Length of the answers | `tests/test_cost.py`, as [`COST.md`](COST.md) says | yes |

**What numbers don't show.** Each wider review also answers three questions in words. Would somebody new understand the last three findings that the verifier gave here, and know what to do? Which rule of this project did nobody need? Which assumption has been in use longest without a test?

## 3. What counts as evidence

Each statement in a review carries one of four labels:

- **Fact:** counted, run or read here, and somebody else can do it again. A fact names its source, the version and the number of cases.
- **Inference:** follows from facts by a step that could be wrong. The step is named.
- **Assumption:** taken as true without a test, because the work needs it.
- **Opinion:** a preference or a judgement.

The rules for facts:

- Say first what would prove the idea wrong, then run the experiment. A result that was seen before the test was written is marked as such.
- Run the experiment once with nothing changed, and look at the answer. A test that fails anyway catches every planted fault, and proves nothing.
- Compare with something. Without a comparison, a number has "changed" and not "improved".
- Give the number of runs and how far they lie apart. Agents differ from run to run. [One study](https://arxiv.org/html/2602.07150v2), a preprint on one benchmark of programming tasks, needed about nine runs on each side to show a difference of two percentage points, and about 36 for one point.
- Open every source that is cited, and have a second reader open it again. Say whether it is a preprint. What a study found in its own setting is a fact about that setting. That it holds here is an inference.
- Keep what failed. An idea that was proved wrong is written down with the numbers, so that nobody tries it again without a new reason.

## 4. When to stop

- The light review reads at most ten things beyond the counts. If nothing was merged and nothing new is found, it ends there.
- Two searches in a row that bring nothing new end the search for that question.
- An experiment has a limit of time and size and a rule for stopping before it starts. When it reaches either, it ends, and what is known by then is written down.
- The same attempt is not made a third time without a change that explains why it should work now.
- A proposal that was turned down, or that an experiment proved wrong, is opened again only with new numbers.
- A new measure, check or review step says what it replaces or what it saves. If neither can be shown after three months, it goes.
- If two wider reviews in a row lead to no change, they become rarer.

## 5. Which formal method, and when

[`ARCHITECTURE.md`](ARCHITECTURE.md), section 4, says what each formalism does inside the verifier. This section is about checking the verifier itself. A proof is worth its cost where a fault is grave, the rules are small and exact, and tests can't reach all cases. The cheapest method that settles the question is taken first.

| Question | Method | State |
| --- | --- | --- |
| Do the laws of the combinators hold? | tests of each law on suites and inputs made at random from fixed seeds (`tests/test_compose.py`) | in use |
| Do two implementations agree on every small case? | try all inputs up to a size, against a simple second version | to use for the port (V11), and for the rule language's compiler (V4) |
| Can a rule never apply, or do two rules contradict each other? | an SMT solver, when the rules are written and never while an agent waits | to try with the rule language (V4) |
| Is a sequence of steps allowed, when only a part of it was seen? | a temporal monitor with three answers: yes, no, not known yet | to try with the monitors (V5) |
| Is the whole engine right? | a proof assistant | not now. The interfaces still change, and each change would need its proof again |
