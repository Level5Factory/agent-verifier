"""Combinators: each makes a check from checks, so a suite is a check, and suites nest.

    all_(a, b, ...)   every check runs, and the findings are joined
    gate(a, b, ...)   b runs only when a finished and found nothing at the level enforce
    when(p, a)        a runs only where the predicate p holds
    each(split, a)    a runs on each input that split gives
    first(a, b, ...)  the first check that applies runs
    at(level, a)      a, with its findings set to a level

`compile_plan` turns a suite into one function. It first puts the suite into a normal form by the laws that
tests/test_compose.py tests: nested `all_` and `gate` are flattened, guards are fused, and the empty check vanishes. So
a nested suite compiles to the same plan as the same checks written flat."""
from dataclasses import dataclass, replace
from typing import Any

from agent_verifier.check import Check
from agent_verifier.model import ENFORCE, LEVELS, Report


@dataclass(frozen=True, slots=True)
class All:
    items: tuple[Any, ...]


@dataclass(frozen=True, slots=True)
class Gate:
    items: tuple[Any, ...]


@dataclass(frozen=True, slots=True)
class First:
    items: tuple[Any, ...]


@dataclass(frozen=True, slots=True)
class When:
    tests: tuple[Any, ...]
    item: Any


@dataclass(frozen=True, slots=True)
class Each:
    split: Any
    item: Any


@dataclass(frozen=True, slots=True)
class At:
    level: int
    item: Any


empty = All(())


def all_(*items):
    return All(items)


def gate(*items):
    return Gate(items)


def first(*items):
    return First(items)


def when(test, item):
    return When((test,), item)


def each(split, item):
    return Each(split, item)


def at(level, item):
    if level not in range(len(LEVELS)):
        raise ValueError('%r is not a level' % (level,))
    return At(level, item)


def _flat(kind, items):
    out = []
    for x in map(normal, items):
        if type(x) is kind:
            out += x.items
        elif x != empty:
            out.append(x)
    return tuple(out)


def normal(c):
    """The normal form of a suite, by the laws. Two suites that the laws make equal have the same one, but for the
    order inside `all_`, which no result depends on."""
    if isinstance(c, Check):
        return c
    if isinstance(c, (All, Gate)):
        items = _flat(type(c), c.items)
        return empty if not items else items[0] if len(items) == 1 else type(c)(items)
    if isinstance(c, First):
        items = tuple(x for x in map(normal, c.items) if x != empty)
        return empty if not items else items[0] if len(items) == 1 else First(items)
    if isinstance(c, When):
        item = normal(c.item)
        if item == empty:
            return empty
        return When(c.tests + item.tests, item.item) if isinstance(item, When) else When(c.tests, item)
    if isinstance(c, Each):
        item = normal(c.item)
        return empty if item == empty else Each(c.split, item)
    if isinstance(c, At):
        item = normal(c.item)
        if item == empty:
            return empty
        return At(c.level, item.item if isinstance(item, At) else item)
    raise TypeError('%r is not a check' % (c,))


def applies(c, i):
    """Whether any check in the suite would look at the input: what `first` chooses by."""
    if isinstance(c, Check):
        return i.surface in c.reads
    if isinstance(c, (All, Gate, First)):
        return any(applies(x, i) for x in c.items)
    if isinstance(c, When):
        return all(t(i) for t in c.tests) and applies(c.item, i)
    if isinstance(c, Each):
        return any(applies(c.item, x) for x in c.split(i))
    return applies(c.item, i)


def checks_in(c):
    """Every check of a suite, in order."""
    if isinstance(c, Check):
        return [c]
    if isinstance(c, (All, Gate, First)):
        return [x for item in c.items for x in checks_in(item)]
    return checks_in(c.item)


def _leaf(c):
    reads, run, level, name = c.reads, c.run, c.level, c.name

    def step(i, out):
        if i.surface not in reads:
            return
        out.ran += 1
        try:
            found = [f if f.level is not None else replace(f, level=level) for f in run(i)]
        except (Exception, SystemExit) as e:        # a broken check is reported, and never taken for a pass
            out.errors.append((name, '%s: %s' % (type(e).__name__, e)))
        else:
            out.findings += found
    return step


def _join(out, sub):
    out.findings += sub.findings
    out.errors += sub.errors
    out.ran += sub.ran
    out.skipped += sub.skipped


def _asked(fn, i, out, what):
    """What a guard, a split or a choice answers, or None when it fails, which is reported like a broken check."""
    try:
        return fn(i)
    except (Exception, SystemExit) as e:
        out.errors.append((what, '%s: %s' % (type(e).__name__, e)))
        return None


def _step(c):
    if isinstance(c, Check):
        return _leaf(c)
    if isinstance(c, All):
        steps = [_step(x) for x in c.items]

        def run_all(i, out):
            for s in steps:
                s(i, out)
        return run_all
    if isinstance(c, Gate):
        steps = [_step(x) for x in c.items]

        def run_gate(i, out):
            for s in steps:
                sub = Report()
                s(i, sub)
                _join(out, sub)
                if sub.errors or sub.blocks(ENFORCE):
                    return
        return run_gate
    if isinstance(c, First):
        steps = [(x, _step(x)) for x in c.items]

        def run_first(i, out):
            for x, s in steps:
                answer = _asked(lambda j, x=x: applies(x, j), i, out, 'first')
                if answer is None:
                    return
                if answer:
                    s(i, out)
                    return
        return run_first
    if isinstance(c, When):
        tests, inner = c.tests, _step(c.item)

        def run_when(i, out):
            for t in tests:
                answer = _asked(t, i, out, 'when')
                if not answer:
                    out.skipped += answer is not None
                    return
            inner(i, out)
        return run_when
    if isinstance(c, Each):
        split, inner = c.split, _step(c.item)

        def run_each(i, out):
            inputs = _asked(lambda j: tuple(split(j)), i, out, 'each')
            if inputs is None:
                return
            out.skipped += not inputs
            for x in inputs:
                inner(x, out)
        return run_each
    level, inner = c.level, _step(c.item)

    def run_at(i, out):
        sub = Report()
        inner(i, sub)
        sub.findings = [replace(f, level=level) for f in sub.findings]
        _join(out, sub)
    return run_at


def compile_plan(suite):
    """The suite as one function from an input to a Report, its findings in a fixed order and each once."""
    step = _step(normal(suite))

    def plan(i):
        out = Report()
        step(i, out)
        out.findings = sorted(set(out.findings), key=lambda f: f.key())
        out.errors = sorted(set(out.errors))
        return out
    return plan
