"""A report as text for people and agents and as JSON for programs, and the exit codes.

An agent pays for each line of the text, and again in every later request of its conversation. So the text is short unless
it is asked for in full, and it counts whatever it leaves out (docs/COST.md). The JSON leaves out nothing."""
import json
import posixpath
import re
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import groupby

from agent_verifier.model import ENFORCE, LEVELS, SHADOW

PASSED, FAILED, MISUSED, UNCHECKED, NOTHING = 0, 1, 2, 3, 4
# What a short text holds: the findings of one rule, the characters of one name or message, the characters after which only
# counts follow, and how many of those the unread files leave to the findings, so that the gravest one is always shown.
# The whole stays under 10,000 characters, because a harness may cut off what is longer.
MOST, LONGEST, ROOM, KEPT = 10, 200, 8000, 1000
COMPACT = (',', ':')
FIX = '    fix%s: %s'
PARTS = re.compile(r'[^\W_]+')            # of a word, between its signs
CODES = {'pass': PASSED, 'fail': FAILED, 'unchecked': UNCHECKED}


def exit_code(report, level=ENFORCE):
    return CODES[report.outcome(level)]


def plain(text):
    """The text on one line. What cannot be printed is written out, so that no name or message can add a line of its own
    or steer the terminal."""
    return ''.join(c if c.isprintable() else c.encode('unicode_escape', 'surrogatepass').decode() for c in text)


def _name(text):
    """A name to begin a line with. Some hosts take a line that begins with a sign as a command, so that one is quoted."""
    text = plain(text)
    return text if re.match(r'[\w./-]', text) else '"%s"' % text


def _without(text, known, sizes):
    """The text with a gap for each of the words {its parts: the word}. Another check can write one in small letters, or with other signs
    between its parts. `sizes` tells how many parts there are in those that begin with one: there can be very many words."""
    out, end, at = '', 0, [m.span() for m in PARTS.finditer(text)] if sizes else []
    said = [text[a:b].lower() for a, b in at]
    for n, (start, _) in enumerate(at):
        size = max((x for x in sizes.get(said[n], ()) if tuple(said[n:n + x]) in known), default=0) if start >= end else 0
        if size:
            word = known[tuple(said[n:n + size])]
            first = start - PARTS.search(word).start()
            whole = first >= end and text.startswith(word, first)                   # with the signs around it
            out, end = out + text[end:first if whole else start] + '(hidden)', first + len(word) if whole else at[n + size - 1][1]
    return out + text[end:]


def without_hidden(report, unread=()):
    """The report and the names of what was not read, without the names and words that a finding hides, and without what a check of the
    suite hides, whoever wrote it down. What the packs of such checks say themselves stays as it is: a gap there would tell the word."""
    every = [*report.findings, *report.known]
    hidden = {form for f in every if f.hides for form in (f.hides, plain(f.hides), repr(f.hides)[1:-1])}
    words = {x for f in every for x in f.words}
    if not hidden and not words and not report.hide:
        return report, tuple(unread)
    split, sizes = {tuple(PARTS.findall(x.lower())): x for x in words}, defaultdict(set)
    for parts in filter(None, split):
        sizes[parts[0]].add(len(parts))
    own = {name.split('.')[0] for name in (*(name for name, _ in report.hide), *(f.rule for f in every if f.words))}
    names = re.compile('|'.join(map(re.escape, sorted(hidden, key=len, reverse=True))) or r'(?!)')
    own_ones = {f for f in every if f.rule.split('.')[0] in own}
    texts = list(dict.fromkeys([*unread, *(e for _, e in report.errors), *(x for f in every if f not in own_ones for x in (f.where, f.why, f.fix))]))
    clean = [_without(names.sub('(hidden)', x), split, sizes) for x in texts]
    for hide in dict.fromkeys(hide for _, hide in report.hide) if texts else ():
        clean = hide(clean)
    said = dict(zip(texts, clean, strict=True))

    def told(f):
        where, why, fix = (names.sub('(hidden)', x) if f in own_ones else said[x] for x in (f.where, f.why, f.fix))
        return replace(f, where=where, why=why, fix=fix, hides='', words=(), about='')
    findings, known = (list(map(told, some)) for some in (report.findings, report.known))
    return replace(report, findings=findings, known=known, errors=[(check, said[e]) for check, e in report.errors]), tuple(said[x] for x in unread)


def _short(text):
    """The text without its middle where it is long: a path ends in its file, and an error often in its cause."""
    if len(text) > 2 * LONGEST:                         # so that a very long one takes no time
        text = text[:LONGEST] + text[-LONGEST:]
    text = plain(text)
    if _length(text) <= LONGEST:
        return text
    units = text.encode('utf-16-le')
    return '%s...%s' % tuple(x.decode('utf-16-le', 'ignore') for x in (units[:LONGEST], units[-LONGEST:]))


def _length(text):
    """How long a harness finds it: many of them count a sign such as an emoji twice, as JavaScript does."""
    return len(text) + sum(c > '\uffff' for c in text)


class _Room:
    """The characters that are left, or None where nothing is left out."""

    def __init__(self, left):
        self.left = left

    def fits(self, line, kept=0):
        """Whether there is room for one more line beside what is `kept`. If so, the line takes its room."""
        if self.left is None:
            return True
        if self.left <= kept:
            return False
        self.left -= _length(line) + 1
        return True


def _findings(found, say, most, fits, rest=': --full prints them all'):
    """The lines for the findings, the gravest first and each fix once, and a line that counts those left out."""
    seen, shown, left, last = Counter(), [], [], None
    for f in sorted(found, key=lambda f: (-f.level, f.rule, f.fix, f.where, f.line, f.why)):
        line = '%s%s: %s: %s [%s]' % (_name(say(f.where)), ':%d' % f.line if f.line else '', LEVELS[f.level], say(f.why), say(f.rule))
        kind = f.level, f.rule, f.fix
        seen[kind[:2]] += 1
        if (most is None or seen[kind[:2]] <= most) and fits(line + ('\n' + FIX % (' for these %d' % MOST, say(f.fix)) if kind != last else '')):
            shown.append((kind, line))
            last = kind
        else:
            left.append(f)
    lines = []
    for (_, _, fix), same in groupby(shown, key=lambda x: x[0]):
        some = [line for _, line in same]
        lines += some
        if fix:
            lines.append(FIX % (' for these %d' % len(some) if len(some) > 1 else '', say(fix)))
    if left:
        levels, rules = Counter(LEVELS[f.level] for f in left), Counter(f.rule for f in left)
        lines.append('and %d more (%s) of %s%s' % (
            len(left), ', '.join('%d %s' % (n, x) for x, n in levels.items()), say(', '.join(rules)), rest))
    return lines


def _errors(errors, say, most, fits):
    """The lines for the checks that could not finish. A short text gives the first error of each and counts the others."""
    if most is None:
        return ['%s could not finish: %s' % (_name(say(name)), say(error)) for name, error in errors]
    count, first, lines = Counter(name for name, _ in errors), dict(reversed(errors)), []
    for name in count:
        line = '%s could not finish: %s' % (_name(say(name)), say(first[name]))
        line += ' (and %d other error(s))' % (count[name] - 1) if count[name] > 1 else ''
        if len(lines) < most and fits(line):
            lines.append(line)
    if len(lines) < len(count):
        lines.append('and %d other check(s) could not finish: --full names them' % (len(count) - len(lines)))
    return lines


def _unread(names, say, most, fits):
    """The lines for what nobody looked at. A short text sorts many names by their endings, the rarest first, so that one
    odd file is still seen among a thousand pictures."""
    rows = [(1, _name(say(name))) for name in names]
    if most is not None and len(names) > most:
        kinds = {}
        for name in names:
            kinds.setdefault(posixpath.splitext(name)[1], []).append(name)
        rows = [(len(same), _name(say(same[0])) if len(same) == 1 else '%d %s, such as %s' % (
            len(same), '*' + say(ending) if ending else 'without an ending', _name(say(same[0]))))
            for ending, same in sorted(kinds.items(), key=lambda k: (len(k[1]), k))]
    kept = [(n, row) for n, row in rows[:most] if fits('    ' + row)]
    left = len(names) - sum(n for n, _ in kept)
    head = 'not checked (no text, too large, a link, a submodule, or in Git LFS): %d' % len(names)
    return [head, *('    ' + row for _, row in kept), *(['    and %d more: --full names them all' % left] if left else [])] if names else []


def as_text(report, unread=(), level=ENFORCE, full=False, encoding='utf-8'):
    """The report as lines of text, the verdict last. Unless it is `full`, it is short and says what it leaves out. What the
    `encoding` cannot hold is written out, and counts as long as it then is."""
    cut, most, room = (plain, None, _Room(None)) if full else (_short, MOST, _Room(ROOM))

    def say(text):
        return cut(text.encode(encoding, 'backslashreplace').decode(encoding))

    errors = _errors(report.errors, say, most, room.fits)       # the first to get room: nobody knows what is wrong there
    unseen = _unread(unread, say, most, lambda line: room.fits(line, KEPT))
    found = [f for f in report.findings if f.level > SHADOW]
    lines = _findings(found, say, most, room.fits) + errors + unseen
    shadow, known = len(report.findings) - len(found), sum(f.level > SHADOW for f in report.known)
    lines.append('%s: checks ran %d time(s), %d finding(s)' % (report.outcome(level), report.ran, len(found))
                 + ''.join(', ' + what % n for n, what in (
                     (shadow, '%d in shadow'), (len(report.errors), '%d error(s)'), (len(unread), '%d not checked'),
                     (report.skipped, '%d skipped by a guard or a gate'), (report.other, '%d for another kind of input'),
                     (known, '%d finding(s) that were there before')) if n))
    return '\n'.join(lines)


def for_agent(report):
    """What an agent can act on, as short text: the findings that are not in shadow. It is empty when there are none."""
    found = [f for f in report.findings if f.level > SHADOW]
    return '\n'.join(_findings(found, _short, MOST, _Room(ROOM).fits, ''))


def finding(f):
    """A finding as programs read it."""
    return {'rule': f.rule, 'level': LEVELS[f.level], 'where': f.where, 'line': f.line, 'why': f.why, 'fix': f.fix}


def all_well(report, unread=()):
    """Whether there is nothing to tell: a pass in which a check looked, nothing was left unread and nothing was found that
    is to be shown."""
    return bool(report.ran) and report.outcome() == 'pass' and not unread and all(f.level == SHADOW for f in report.findings)


def nothing_as_json(why):
    return json.dumps({'version': 1, 'outcome': 'nothing', 'why': why}, separators=COMPACT)


def as_json(report, unread=(), level=ENFORCE):
    return json.dumps({
        'version': 1,
        'outcome': report.outcome(level),
        'ran': report.ran,
        'skipped': report.skipped,
        'other': report.other,
        'findings': [finding(f) for f in report.findings],
        **({'known': [finding(f) for f in report.known]} if report.known else {}),
        'errors': [{'check': c, 'error': e} for c, e in report.errors],
        'unread': list(unread),
    }, separators=COMPACT)
