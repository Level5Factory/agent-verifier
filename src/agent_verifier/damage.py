"""Try the fixtures of a pack damaged, to find a check that passes although it could not look, or that a text can stall.

It knows no pack, and asks three questions of each check, as far as its fixtures lead there:

- `misnamed`: the check finds something in a file of a change. When the setting that led it there names no file any more, does
  it say so? Only of a change is every file known that is there.
- `unread`: when that file cannot be read, does it say so?
- `slow`: does a text of a fixture, with a run of one sign put into it, take much longer than its length explains?

A setting names files if a text in it fits the name of a file in the fixture. No pack has to say so. What was not tried is
told, because a check that nobody asked has not answered."""
import gc
import math
import signal
import threading
import time
from bisect import bisect
from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import accumulate, count, product

from agent_verifier.compose import compile_plan, with_needs
from agent_verifier.ext import PackError, checks_of
from agent_verifier.match import matches, there
from agent_verifier.model import Part

NOWHERE = 'no-such-folder'
SIGNS = (' ', 'x', '0', 'A', '.', '-', '\n', 'a.', '#', '*', '/', '(', '[', '"', '`', '<', '\\', '1,', 'a b ', '- ')
SHORT, LONG = 48, 3_000         # signs: enough where each one doubles the work, and enough where the work grows with their square
LIMIT, STOPPED = 1.0, float('inf')      # seconds of computing for one text, and the time of one that was stopped there
WAIT = 10.0                     # seconds that one may last in all, on a busy computer or where the check only waits
LEAST, ENOUGH = 0.0005, 0.05    # seconds that a run must add before its growth is looked at, and before growth is certain


@dataclass(slots=True)
class Outcome:
    """`problems` must be repaired. `hints` name what is a fault in one check and right in another. `skipped` says which
    questions no fixture leads to, and for which checks. `left` is how many of all `texts` were not tried, because the time was
    over or the check slow already. Where `cut` says why, a check was tried with none of them."""
    problems: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    tried: int = 0
    texts: int = 0
    left: int = 0
    cut: str = ''


class _Late(BaseException):
    """The time for one text is over. No `except Exception` in a check may take it for its own."""


def _made(pack, settings, name):
    """The check of this name with these settings, or None where the pack refuses them or makes no such check."""
    try:
        return next((c for c in checks_of(pack, settings) if c.name == name), None)
    except PackError:
        return None


def _refuses(pack, settings):
    try:
        checks_of(pack, settings)
    except PackError:
        return True
    return False


def _told(pack, out, question, asked, more=()):
    """Name the checks that no fixture leads to a question."""
    names = sorted([*({f.check for f in pack.fixtures} - set(asked)), *more])
    if names:
        out.skipped.append('%s: %s' % (question, ', '.join(names)))


def _files(i):
    """The names of all files in an input, also of those that the change deletes. No folder."""
    return {p.name for p in (*i.parts, *i.still) if p.kind == 'file'} | {*i.still_unread, *there(i, ['**'])}


def _renamed(value, names, other):
    """A setting in which `other` takes the place of each text that fits one of these names, however deep it lies."""
    if isinstance(value, str):
        return other(value) if any(matches(name, [value]) for name in names) else value
    if isinstance(value, dict):
        return {_renamed(k, names, other): _renamed(v, names, other) for k, v in value.items()}
    return [_renamed(v, names, other) for v in value] if isinstance(value, list) else value


def _ending(name):
    _, dot, end = name.rpartition('/')[2].rpartition('.')
    return dot + end if dot and end.isalnum() else ''


def _other_form(name):
    """Some checks look for a file that is named in full, and not for a pattern."""
    return '%s/%s%s' % (NOWHERE, 'none' if set('*?') & set(name) else '*', _ending(name))


def _with_folder(i):
    return replace(i, tree=i.tree | {NOWHERE, NOWHERE + '/none'})


def _with_deleted(i):
    """The change deletes a file of each ending that the fixture has, and one without."""
    ends = sorted({'', *map(_ending, _files(i))})
    return replace(i, parts=(*i.parts, *(Part('%s/none%s' % (NOWHERE, end), '', before='x\n') for end in ends)))


# What the setting names instead, how each name in it changes, and how the input does.
ASTRAY = (('no file that is there', lambda name: NOWHERE + '/' + name, None),
          ('no file that is there', _other_form, None),
          ('only a folder', lambda name: NOWHERE, _with_folder),
          ('only a file that the change deletes', lambda name: NOWHERE + '/none' + _ending(name), _with_deleted))


def _names_one(pack, f, key, names):
    value = f.settings.get(key, pack.settings[key])
    return _renamed(value, names, lambda name: None) != value


def _looks_there(pack, f, key):
    """Whether the check looks into the files that the setting names: in a fixture that passes, such a file is there, and the
    check finds something in it once it has the text of a file from this one."""
    bad = [p for p in (*f.input.parts, *f.input.still) if p.kind == 'file']
    for g in pack.fixtures:
        check = _made(pack, g.settings, g.check) if g.check == f.check and not g.finds else None
        if check is None:
            continue
        plan, i = compile_plan(check), with_needs(g.input, check.needs)
        for n, p in enumerate(i.parts):
            if p.kind == 'file' and p.text and _names_one(pack, g, key, [p.name]) and any(
                    x.where == p.name for q in bad for x in plan(replace(i, parts=(*i.parts[:n], replace(q, name=p.name), *i.parts[n + 1:]))).findings):
                return True
    return False


def misnamed(pack, out):
    """Name each setting that names no file while a check says nothing. The setting led the check to what it finds, if some
    of that is gone with the other name. Silence is a problem where the check looks into the files that the setting names. It
    can be right where the setting names files that should not be there."""
    asked, silent = Counter(), {}
    for f in pack.fixtures:
        first = _made(pack, f.settings, f.check) if f.finds and f.input.surface == 'change' else None
        if first is None:
            continue
        before, names = {x.key() for x in compile_plan(first)(f.input).findings}, _files(f.input)
        for key, (what, other, change) in product((k for k in pack.settings if _names_one(pack, f, k, names)), ASTRAY):
            settings = {**f.settings, key: _renamed(f.settings.get(key, pack.settings[key]), names, other)}
            check = _made(pack, settings, f.check)
            asked[f.check, key] += check is None and _refuses(pack, settings)       # which says it at once
            if check is None:
                continue
            report = compile_plan(check)(change(f.input) if change else f.input)
            now = {x.key() for x in report.findings}
            if report.errors or now != before:          # otherwise the setting has nothing to do with what is found
                asked[f.check, key] += 1
                if not report.errors and now < before:
                    silent.setdefault((f.check, key), []).append((what, f))
    for (name, key), cases in silent.items():
        line = '%s says nothing when the setting %s names %s' % (name, key, ', or '.join(dict.fromkeys(what for what, _ in cases)))
        if any(_looks_there(pack, f, key) for f in {id(f): f for _, f in cases}.values()):
            out.problems.append(line)
        else:
            out.hints.append(line + ', which is right only if such a file should not be there')
    _told(pack, out, 'a setting that names no file', {name: n for (name, _), n in asked.items()},
          ['%s with the setting %s' % pair for pair, n in asked.items() if not n])
    out.tried += sum(asked.values())


def unread(pack, out):
    """Name each check that finds something in a file, and says nothing when the same file cannot be read. The run names the
    file itself, so this is a fault only where the check is about that very file."""
    asked, seen = Counter(), set()
    for f in pack.fixtures:
        check = _made(pack, f.settings, f.check) if f.finds and f.check not in seen else None
        if check is None:
            continue
        i = with_needs(f.input, check.needs)
        found = {x.where for x in compile_plan(check)(i).findings}
        for name in dict.fromkeys(p.name for p in i.parts if p.kind == 'file' and p.name in found):
            asked[f.check] += 1
            report = compile_plan(check)(replace(i, parts=tuple(p for p in i.parts if p.name != name), unread=(*i.unread, name), tree=i.tree | {name}))
            if not report.errors and all(x.where != name for x in report.findings):
                seen.add(f.check)
                out.hints.append('%s says nothing when a file that it finds something in cannot be read, such as %s' % (f.check, name))
                break
    _told(pack, out, 'a file that cannot be read', asked)
    out.tried += sum(asked.values())


def _seconds(plan, i):
    """How many seconds of computing a check takes for an input, or STOPPED. What else the computer does counts for nothing."""
    running, late, wall, start = True, False, time.monotonic(), time.process_time()

    def ring(*_):
        nonlocal late
        if running and (time.process_time() - start >= LIMIT or time.monotonic() - wall >= WAIT):
            late = True
            raise _Late
    before, collects = signal.signal(signal.SIGALRM, ring), gc.isenabled()
    gc.disable()                                        # it would take its time from whichever text comes at the wrong moment
    try:
        signal.setitimer(signal.ITIMER_REAL, LIMIT, LIMIT / 10)     # again and again, for a check that catches everything
        plan(i)
        running = False
    except _Late:                                       # it can also ring between the end of the check and the line after it
        running = False
    finally:
        took = time.process_time() - start
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
        if collects:
            gc.enable()
    return STOPPED if late else took


def _places(text):
    """Where a run of signs can matter: at both ends, and between two signs of different kinds."""
    def kind(c):
        return 'a' if c.isalpha() else '0' if c.isdigit() else ' ' if c.isspace() else c
    return sorted({0, len(text), *(n for n in range(1, len(text)) if kind(text[n - 1]) != kind(text[n]))})


def _signs(text):
    """The usual signs, and those of the text itself. Of its letters beyond a to z, one stands for all."""
    own = dict.fromkeys(c for c in text if not c.isalnum())
    return (*SIGNS, *(c for c in (*own, *[c for c in text if c.isalpha() and not c.isascii()][:1]) if c not in SIGNS))


def _too_long(plan, make):
    """(the length, how long a check takes) for the texts that `make` gives for a length, where that is too long, or None. No
    text is taken twice, because a check may remember one. The time of the short run is what the rest of the text needs. A run
    four times as long must add eight times as much, and one that is four times longer still as well, until noise can't explain
    it: a single step is no growth. A check is stopped twice before that counts."""
    def seconds(length):
        took = _seconds(plan, make(length))
        return took if took < STOPPED else _seconds(plan, make(length))
    alone, length = seconds(SHORT), LONG
    if alone == STOPPED:
        return SHORT, 'takes more than %g s' % LIMIT
    while True:
        took = seconds(length)
        if took == STOPPED:
            return length, 'takes more than %g s' % LIMIT
        if took - alone < LEAST:
            return None
        less = seconds(length // 4)
        if took - alone > 5 * (less - alone):           # it is 4 times where the work grows with the length, and 16 with its square
            took, less, alone = (min(old, seconds(n)) for old, n in ((took, length), (less, length // 4), (alone, SHORT)))
        if took - alone <= 8 * (less - alone):
            return None
        if took - alone >= ENOUGH and length > LONG:
            return length, 'adds %.2f s, and a quarter of them less than an eighth of that' % (took - alone)
        length *= 4


def _texts(pack):
    """For each check, how many texts there are to try, and what gives the one at a number: (the plan, the input, the number of
    the part, which of its texts, where the run stands, the sign)."""
    lines = {}
    for f in pack.fixtures:
        check = _made(pack, f.settings, f.check)
        if check is None:
            continue
        plan, i = compile_plan(check), with_needs(f.input, check.needs)
        for n, p in enumerate(i.parts):
            for which in ('text', 'before'):
                if getattr(p, which) is not None:
                    text = getattr(p, which)
                    lines.setdefault(f.check, []).append((plan, i, n, which, _places(text), _signs(text)))

    def giver(rows):
        ends = list(accumulate(len(places) * len(signs) for *_, places, signs in rows))

        def give(k):
            at = bisect(ends, k)
            *row, places, signs = rows[at]
            place, sign = divmod(k - (ends[at - 1] if at else 0), len(signs))
            return *row, places[place], signs[sign]
        return ends[-1], give
    return {name: giver(rows) for name, rows in lines.items()}


def _spread(total):
    """All numbers below a total, each of them once, so that the first few lie far apart. The order is the same each time."""
    step = next(n for n in count(int(total * 0.618) or 1) if math.gcd(n, total) == 1)
    return (k * step % total for k in range(total))


def _longer(i, n, which, at, sign):
    """What gives the input for a length of the run, another one at each call."""
    more, text = count(), getattr(i.parts[n], which)

    def make(length):
        part = replace(i.parts[n], **{which: text[:at] + sign * (length // len(sign) + next(more)) + text[at:]})
        return replace(i, parts=(*i.parts[:n], part, *i.parts[n + 1:]))
    return make


def slow(pack, out, seconds):
    """Name each check that a text can stall, at the first such text. Each check gets the same share of the time."""
    if not hasattr(signal, 'setitimer') or threading.current_thread() is not threading.main_thread():
        out.cut = 'nothing here can stop a check that hangs'
        return
    until, texts = time.monotonic() + seconds, _texts(pack)
    asked = Counter(dict.fromkeys(texts, 0))
    out.texts, orders = sum(total for total, _ in texts.values()), {name: _spread(total) for name, (total, _) in texts.items()}
    spent = dict.fromkeys(orders, 0.0)
    while orders and (start := time.monotonic()) <= until:
        name = min(orders, key=spent.__getitem__)
        k = next(orders[name], None)
        if k is None:
            del orders[name]
            continue
        plan, i, n, which, at, sign = texts[name][1](k)
        asked[name] += 1
        found = _too_long(plan, _longer(i, n, which, at, sign))
        spent[name] += time.monotonic() - start
        if found:
            del orders[name]
            out.problems.append('%s is slow: a text with %d times %r after %r %s' % (
                name, found[0] // len(sign), sign, getattr(i.parts[n], which)[max(0, at - 30):at], found[1]))
    out.tried += sum(asked.values())
    out.left = out.texts - sum(asked.values())
    if any(not asked[name] for name in orders):
        out.cut = 'the time was too short'
    _told(pack, out, 'a slow text', asked)


def damaged(pack, seconds):
    """What the three questions bring to light. The slow texts take at most about so many seconds."""
    out = Outcome()
    misnamed(pack, out)
    unread(pack, out)
    slow(pack, out, seconds)
    return out
