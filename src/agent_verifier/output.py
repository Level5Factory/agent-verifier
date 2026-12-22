"""A report as text for people and agents and as JSON for programs, and the exit codes.

An agent pays for each line of the text, and again in every later request of its conversation. So the text is short unless
it is asked for in full, and it counts whatever it leaves out (docs/COST.md). The JSON leaves out nothing."""
import json
import posixpath
import re
from collections import Counter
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


def without_hidden(report, unread=()):
    """The report and the names of what was not read, without the names that a finding hides, whoever wrote them down."""
    names = {form for f in report.findings if f.hides for form in (f.hides, plain(f.hides), repr(f.hides)[1:-1])}
    if not names:
        return report, tuple(unread)
    any_name = re.compile('|'.join(map(re.escape, sorted(names, key=len, reverse=True))))

    def clean(text):
        return any_name.sub('(hidden)', text)
    found = [replace(f, where=clean(f.where), why=clean(f.why), fix=clean(f.fix), hides='') for f in report.findings]
    return replace(report, findings=found, errors=[(check, clean(e)) for check, e in report.errors]), tuple(map(clean, unread))


def _short(text):
    """The text without its middle where it is long: a path ends in its file, and an error often in its cause."""
    text = plain(text)
    return text if len(text) <= LONGEST else text[:LONGEST // 2] + '...' + text[-LONGEST // 2:]


def _findings(found, say, most, fits):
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
        lines.append('and %d more (%s) of %s: --full prints them all' % (
            len(left), ', '.join('%d %s' % (n, x) for x, n in levels.items()), say(', '.join(rules))))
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
    cut, most, room = (plain, None, 0) if full else (_short, MOST, ROOM)

    def say(text):
        return cut(text.encode(encoding, 'backslashreplace').decode(encoding))

    def fits(line, kept=0):
        """Whether there is room for one more line beside what is `kept`. If so, the line takes its room."""
        nonlocal room
        if not full and room <= kept:
            return False
        room -= len(line) + 1
        return True

    errors = _errors(report.errors, say, most, fits)    # the first to get room: nobody knows what is wrong there
    unseen = _unread(unread, say, most, lambda line: fits(line, KEPT))
    found = [f for f in report.findings if f.level > SHADOW]
    lines = _findings(found, say, most, fits) + errors + unseen
    shadow = len(report.findings) - len(found)
    lines.append('%s: checks ran %d time(s), %d finding(s)' % (report.outcome(level), report.ran, len(found))
                 + ''.join(', ' + what % n for n, what in (
                     (shadow, '%d in shadow'), (len(report.errors), '%d error(s)'), (len(unread), '%d not checked'),
                     (report.skipped, '%d skipped by a guard or a gate'), (report.other, '%d for another kind of input'),
                     (report.known, '%d finding(s) that were there before')) if n))
    return '\n'.join(lines)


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
        **({'known': report.known} if report.known else {}),
        'findings': [finding(f) for f in report.findings],
        'errors': [{'check': c, 'error': e} for c, e in report.errors],
        'unread': list(unread),
    }, separators=COMPACT)
