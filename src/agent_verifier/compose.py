"""Combinators: each makes a check from checks, so a suite is a check, and suites nest.

    all_(a, b, ...)   every check runs, and the findings are joined
    gate(a, b, ...)   b runs only when a finished and found nothing at the level enforce
    when(p, a)        a runs only where the predicate p holds
    each(split, a)    a runs on each input that split gives, all on the surface of the one it splits
    first(a, b, ...)  the first in which a check runs is the only one that does
    at(level, a)      a, with its findings set to a level
    new(a)            a, in which no check says what it would also have said before the change

A guard decides whether its check runs. It does not narrow what the check sees: `each` does that.

`compile_plan` turns a suite into one function. It first puts the suite into a normal form by the laws that
tests/test_compose.py tests: nested `all_`, `gate` and `first` are flattened, guards are fused, and the empty check
vanishes. So a nested suite compiles to the same plan as the same checks written flat. `new` stands at each check of its
suite by itself, so that a gate or a guard around the check sees what is left."""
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
    """One check of which only new findings count."""
    item: Check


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
    if isinstance(item, (Check, New)):
        return item if isinstance(item, New) else New(item)
    if isinstance(item, (All, Gate, First)):
        return type(item)(tuple(map(new, item.items)))
    return replace(item, item=new(item.item))


def looks_back(c):
    """Whether a check in the suite has to see how the files were before the change."""
    if isinstance(c, (Check, New)):
        return isinstance(c, New)
    return any(map(looks_back, c.items if isinstance(c, (All, Gate, First)) else (c.item,)))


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
    if isinstance(c, (Check, New)):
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


def _lines(text):
    """The lines of a text, as each of the two usual ways to count them has them."""
    return [x.rstrip('\r') for x in text.split('\n')], text.splitlines()


def _unseen(now, look, i):
    """The report without the findings that the check, which is `look`, had of the files as they were, and with those as `known`. Only
    one with `state` can be old, and none about a file that nobody could read. It was there before if the check said the same of the
    same file, and of a line with the same text. So a line may move, and where the same line comes twice, only the second one is new.
    Nobody knows what a finding without a line is about in its file, so it is new where the change touches that. One that hides a word
    which it did not hide before is new. Whatever else one is about, such as a commit, the branch or a folder, is new with the
    change."""
    was, texts, others = i.was, {p.name: p.text for p in i.parts}, {*i.unread, *i.still_unread, *(p.name for p in i.parts if p.kind != 'file')}
    lines = {}

    def key(f, late):
        """What two findings share that say the same, or None for one that is new in any case."""
        if not f.state or f.where not in was.files or f.where in others:
            return None
        if f.line > 0 and (late, f.where) not in lines:
            part = was.parts.get(f.where)
            text = texts.get(f.where, part and part.before if f.where not in was.changed else None) if late else part and part.text
            lines[late, f.where] = _lines(text) if text else ()
        line = tuple(x[f.line - 1] if f.line <= len(x) else None for x in lines[late, f.where]) if f.line > 0 else ()
        if not any(x is not None for x in line):
            return None if f.where in was.changed else (replace(f, fix='', words=()), ())
        return replace(f, fix='', line=0, words=()), line
    found = [(key(f, True), f) for f in sorted(now.findings, key=lambda f: f.key())]
    if all(same is None for same, _ in found):          # nothing can be an old one
        return now
    before, old, words, out, known = Report(), Counter(), {}, [], []
    look(was.of(i), before)
    if before.errors:                                   # nobody knows all that it would have said, so everything counts
        return replace(now, errors=now.errors or [(name, 'on the files before the change: ' + e) for name, e in before.errors])
    for f in before.findings:
        same = key(f, False)
        old[same] += 1
        words.setdefault(same, set()).update(f.words)
    for same, f in found:
        there = same is not None and old[same] > 0 and words[same].issuperset(f.words)
        old[same] -= there
        (known if there else out).append(f)
    return replace(now, findings=out, known=known)


def _nothing(i, out):
    """The step of a suite without a check. Its guards are not asked, because they have nothing to rule out."""


def _step(c):
    if isinstance(c, Check):
        return _leaf(c)
    if isinstance(c, New):
        look = _leaf(c.item)

        def run_new(i, out):
            now = Report()
            look(i, now)
            _join(out, _unseen(now, look, i) if i.was else now)
        return run_new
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
    level, inner = c.level, _step(c.item)

    def run_at(i, out):
        sub = Report()
        inner(i, sub)
        sub.findings, sub.known = ([replace(f, level=level) for f in found] for found in (sub.findings, sub.known))
        _join(out, sub)
    return run_at


def _settled(out):
    """The report with its findings and errors in a fixed order, and each once."""
    out.findings = sorted(set(out.findings), key=lambda f: f.key())
    out.known = sorted(set(out.known) - set(out.findings), key=lambda f: f.key())
    out.errors = sorted(set(out.errors))
    return out


def _hiding(suite):
    return tuple((c.name, c.hide) for c in checks_in(suite) if c.hide)


def as_written(suite):
    """The suite as one function, with none of the laws used. It is what the laws are tested on."""
    step, hide = _step(suite), _hiding(suite)

    def plan(i):
        out = Report(hide=hide)
        step(i, out)
        return _settled(out)
    return plan


def _ends(c):
    """What `over` runs on each piece by itself: every check of a suite, and every `each`, in order."""
    if isinstance(c, (Check, New, Each)):
        return [c]
    return [x for item in c.items for x in _ends(item)] if isinstance(c, (All, Gate, First)) else _ends(c.item)


def _known(c, reports):
    """The suite with the report of each of its ends in the place of that end."""
    if isinstance(c, (Check, New, Each)):
        return Known(c, next(reports))
    if isinstance(c, (All, Gate, First)):
        return type(c)(tuple(_known(x, reports) for x in c.items))
    return replace(c, item=_known(c.item, reports))


def over(suite, inputs):
    """One report of a suite on several inputs. Those that are pieces of one whole get the report of that whole. For that,
    every check runs on every piece, and only then `gate`, `first` and the guards decide which of them count. They see the
    whole without its texts, because it is too large to hold."""
    suite, out, first_piece, surfaces = normal(suite), Report(hide=_hiding(suite)), None, set()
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
            if isinstance(c, (Check, New)):             # it ran once, on the whole
                report.ran, report.other = min(report.ran, 1), min(report.other, 1)
        whole = replace(first_piece, parts=tuple(parts), tree=frozenset(tree), unread=tuple(unread), piece=False)
        _step(_known(suite, iter(reports)))(whole, out)
    if len(surfaces) > 1:                               # one kind of input is for one check, the other for another
        out.other = sum(not c.reads & surfaces for c in checks_in(suite))
    return _settled(out)


def compile_plan(suite):
    """The suite as one function from an input to a Report, its findings in a fixed order and each once."""
    return as_written(normal(suite))
