"""Combinators: each makes a check from checks, so a suite is a check, and suites nest.

    all_(a, b, ...)   every check runs, and the findings are joined
    gate(a, b, ...)   b runs only when a finished and found nothing at the level enforce
    when(p, a)        a runs only where the predicate p holds
    each(split, a)    a runs on each input that split gives, all on the surface of the one it splits
    first(a, b, ...)  the first in which a check runs is the only one that does
    at(level, a)      a, with its findings set to a level
    new(a)            a, without the findings that a change found in place

A guard decides whether its check runs. It does not narrow what the check sees: `each` does that.

`compile_plan` turns a suite into one function. It first puts the suite into a normal form by the laws that
tests/test_compose.py tests: nested `all_`, `gate` and `first` are flattened, guards are fused, and the empty check
vanishes. So a nested suite compiles to the same plan as the same checks written flat."""
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any

from agent_verifier.check import Check, told
from agent_verifier.match import matches
from agent_verifier.model import ENFORCE, LEVELS, Part, Report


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


@dataclass(frozen=True, slots=True)
class New:
    item: Any


@dataclass(frozen=True, slots=True)
class Known:
    """A check or an `each` that has run already, with its report."""
    item: Any
    report: Report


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


def new(item):
    return New(item)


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
    if isinstance(c, (All, Gate, First)):
        items = _flat(type(c), c.items)
        return empty if not items else items[0] if len(items) == 1 else type(c)(items)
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
    if isinstance(c, New):
        item = normal(c.item)
        return item if item == empty or isinstance(item, New) else New(item)
    raise TypeError('%r is not a check' % (c,))


def checks_in(c):
    """Every check of a suite, in order."""
    if isinstance(c, Check):
        return [c]
    if isinstance(c, (All, Gate, First)):
        return [x for item in c.items for x in checks_in(item)]
    return checks_in(c.item)


def _with_needs(i, needs):
    """The input as a check with these needs sees it: with the files that it needs, and none that only others need."""
    if not i.still and not i.still_unread:
        return i
    return replace(i, parts=i.parts + tuple(p for p in i.still if matches(p.name, needs)), still=(),
                   unread=i.unread + tuple(name for name in i.still_unread if matches(name, needs)), still_unread=())


def _sound(f, level):
    """A finding of a check at this level, with a level of its own. One that is not made as `Finding` says is a fault of its
    check, and must not cost the findings of the others."""
    texts, own = (f.rule, f.where, f.why, f.fix), level if f.level is None else f.level
    if (not all(isinstance(t, str) for t in texts)
            or not isinstance(f.line, int) or not isinstance(own, int) or own not in range(len(LEVELS))):
        raise TypeError('%r is not a finding with texts, a line and a level' % (f,))
    return f if f.level is not None else replace(f, level=level)


def _told(e):
    """What to say of an exception that a check, a guard or a split raised. Only a person's own interruption goes on."""
    if isinstance(e, KeyboardInterrupt):
        raise e
    return told(e)


def _leaf(c):
    reads, run, level, name, needs, alone = c.reads, c.run, c.level, c.name, c.needs, c.alone

    def step(i, out):
        if i.surface not in reads:
            out.other += 1
            return
        if i.piece and not alone:
            out.errors.append((name, 'it needs the whole push at once, and this one is too large for that: push fewer commits at a time'))
            return
        out.ran += 1
        try:
            for f in run(_with_needs(i, needs)):
                out.findings.append(_sound(f, level))   # at once: what it found holds even if it breaks later
        except BaseException as e:                  # a broken check is reported, and never taken for a pass
            out.errors.append((name, _told(e)))
    return step


def _join(out, sub):
    out.findings += sub.findings
    out.errors += sub.errors
    out.ran += sub.ran
    out.skipped += sub.skipped
    out.other += sub.other
    out.known += sub.known


def _asked(fn, i, out, what):
    """What a guard or a split answers, or None when it fails, which is reported like a broken check."""
    try:
        return fn(i)
    except BaseException as e:
        out.errors.append((what, _told(e)))
        return None


def _skipper(c):
    """A step that counts the checks of a suite which would have looked at the input, and were kept from it. The ones
    for another kind of input are counted apart: they could never have run."""
    reads = [x.reads for x in checks_in(c)]

    def skip(i, out):
        fit = sum(i.surface in r for r in reads)
        out.skipped += fit
        out.other += len(reads) - fit
    return skip


def _was(i):
    """The input of a change as if nothing had changed yet. What was no text is left out, so what is found there counts as new."""
    files = [p for p in i.parts if p.kind == 'file']
    added, gone = ({p.name for p in files if p.before is None and p.name in i.tree}, {p.name for p in files if p.name not in i.tree})
    return replace(i, parts=tuple(replace(p, text=p.before) for p in files if p.before is not None), tree=i.tree - added | gone, unread=())


def _unseen(now, before, i, was):
    """The findings of `now` that `before` lacks. First each one is matched that is on the same text, and then as many as there
    were in the same place, so that a line can move and what is left is on a line that has changed."""
    lines = [{p.name: p.text.split('\n') for p in x.parts if p.kind == 'file'} for x in (i, was)]

    def key(f, texts, exact):
        text = texts.get(f.where, ()) if exact else ()
        return f.rule, f.where, f.why, f.fix, f.level, text[f.line - 1] if 0 < f.line <= len(text) else ''
    now, before = _settled(now).findings, _settled(before).findings
    for exact in (True, False):
        old = Counter(key(f, lines[1], exact) for f in before)
        left = []
        for f in now:
            if old[key(f, lines[0], exact)]:
                old[key(f, lines[0], exact)] -= 1
            else:
                left.append(f)
        rest = []
        for f in before:
            if old[key(f, lines[1], exact)]:
                old[key(f, lines[1], exact)] -= 1
                rest.append(f)
        now, before = left, rest
    return now


def _nothing(i, out):
    """The step of a suite without a check. Its guards are not asked, because they have nothing to rule out."""


def _step(c):
    if isinstance(c, Check):
        return _leaf(c)
    if isinstance(c, Known):
        return lambda i, out: _join(out, c.report)
    if not checks_in(c):
        return _nothing
    if isinstance(c, All):
        steps = [_step(x) for x in c.items]

        def run_all(i, out):
            for s in steps:
                s(i, out)
        return run_all
    if isinstance(c, Gate):
        steps = [(_step(x), _skipper(All(c.items[n + 1:]))) for n, x in enumerate(c.items)]

        def run_gate(i, out):
            for s, skip_rest in steps:
                sub = Report()
                s(i, sub)
                _join(out, sub)
                if sub.errors or sub.blocks(ENFORCE):
                    skip_rest(i, out)
                    return
        return run_gate
    if isinstance(c, First):
        steps = [_step(x) for x in c.items]

        def run_first(i, out):
            for s in steps:
                sub = Report()
                s(i, sub)
                _join(out, sub)
                if sub.ran or sub.errors:
                    return
        return run_first
    if isinstance(c, When):
        tests, inner, skip = c.tests, _step(c.item), _skipper(c.item)
        reads = frozenset().union(*(x.reads for x in checks_in(c.item)))

        def run_when(i, out):
            if i.surface not in reads:              # the guard has nothing to decide, and may not be able to
                return skip(i, out)
            for t in tests:
                answer = _asked(lambda j, t=t: bool(t(j)), i, out, 'when')
                if not answer:
                    if answer is not None:
                        skip(i, out)
                    return
            inner(i, out)
        return run_when
    if isinstance(c, Each):
        split, inner, skip = c.split, _step(c.item), _skipper(c.item)

        def run_each(i, out):
            inputs = _asked(lambda j: tuple(split(j)), i, out, 'each')
            if inputs is None:
                return
            if not inputs:
                skip(i, out)
            for x in inputs:
                inner(replace(x, piece=True) if i.piece else x, out)
        return run_each
    if isinstance(c, New):
        whole = _step(c.item)

        def run_new(i, out):
            now, before = Report(), Report()
            whole(i, now)
            if now.findings and i.surface == 'change':  # nothing else says what was there before
                was = _was(i)
                whole(was, before)
                found = len(_settled(now).findings)
                now.findings = _unseen(now, before, i, was)
                now.known = found - len(now.findings)
            _join(out, now)
        return run_new
    level, inner = c.level, _step(c.item)

    def run_at(i, out):
        sub = Report()
        inner(i, sub)
        sub.findings = [replace(f, level=level) for f in sub.findings]
        _join(out, sub)
    return run_at


def _settled(out):
    """The report with its findings and errors in a fixed order, and each once."""
    out.findings = sorted(set(out.findings), key=lambda f: f.key())
    out.errors = sorted(set(out.errors))
    return out


def as_written(suite):
    """The suite as one function, with none of the laws used. It is what the laws are tested on."""
    step = _step(suite)

    def plan(i):
        out = Report()
        step(i, out)
        return _settled(out)
    return plan


def _ends(c):
    """What `over` runs on each piece by itself: every check of a suite, and every `each`, in order."""
    if isinstance(c, (Check, Each)):
        return [c]
    return [x for item in c.items for x in _ends(item)] if isinstance(c, (All, Gate, First)) else _ends(c.item)


def _known(c, reports):
    """The suite with the report of each of its ends in the place of that end. Only the commits of a push come in pieces, and there `new` leaves
    nothing out."""
    if isinstance(c, New):
        return _known(c.item, reports)
    if isinstance(c, (Check, Each)):
        return Known(c, next(reports))
    if isinstance(c, (All, Gate, First)):
        return type(c)(tuple(_known(x, reports) for x in c.items))
    return replace(c, item=_known(c.item, reports))


def over(suite, inputs):
    """One report of a suite on several inputs. Those that are pieces of one whole get the report of that whole. For that,
    every check runs on every piece, and only then `gate`, `first` and the guards decide which of them count. They see the
    whole without its texts, because it is too large to hold."""
    suite, out, first_piece, surfaces = normal(suite), Report(), None, set()
    plan, ends = as_written(suite), _ends(suite)
    steps, reports, parts, tree, unread = [_step(c) for c in ends], [Report() for _ in ends], [], set(), []
    for i in inputs:
        surfaces.add(i.surface)
        if not i.piece:
            _join(out, plan(i))
            continue
        first_piece = first_piece or replace(i, parts=())
        for step, report in zip(steps, reports, strict=True):
            step(i, report)
        parts += [Part(p.name, None, p.kind, None, p.commit) for p in i.parts]      # so a guard that asks for a text fails
        tree |= i.tree
        unread += i.unread
    if first_piece:
        for c, report in zip(ends, reports, strict=True):
            if isinstance(c, Check):                    # it ran once, on the whole
                report.ran, report.other = min(report.ran, 1), min(report.other, 1)
        whole = replace(first_piece, parts=tuple(parts), tree=frozenset(tree), unread=tuple(unread), piece=False)
        _step(_known(suite, iter(reports)))(whole, out)
    if len(surfaces) > 1:                               # one kind of input is for one check, the other for another
        out.other = sum(not c.reads & surfaces for c in checks_in(suite))
    return _settled(out)


def compile_plan(suite):
    """The suite as one function from an input to a Report, its findings in a fixed order and each once."""
    return as_written(normal(suite))
