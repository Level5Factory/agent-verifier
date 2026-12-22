"""A report as text for people and as JSON for programs, and the exit codes."""
import json
import re

from agent_verifier.model import ENFORCE, LEVELS, SHADOW

PASSED, FAILED, MISUSED, UNCHECKED, NOTHING = 0, 1, 2, 3, 4
CODES = {'pass': PASSED, 'fail': FAILED, 'unchecked': UNCHECKED}


def exit_code(report, level=ENFORCE):
    return CODES[report.outcome(level)]


def _plain(text):
    """The text on one line. What cannot be printed is written out, so that no name or message can add a line of its own
    or steer the terminal."""
    return ''.join(c if c.isprintable() else c.encode('unicode_escape', 'surrogatepass').decode() for c in text)


def _name(text):
    """A name to begin a line with. Some hosts take a line that begins with a sign as a command, so that one is quoted."""
    text = _plain(text)
    return text if re.match(r'[\w./-]', text) else '"%s"' % text


def as_text(report, unread=(), level=ENFORCE):
    lines = []
    for f in report.findings:
        if f.level == SHADOW:
            continue
        lines.append('%s%s: %s: %s [%s]' % (_name(f.where), ':%d' % f.line if f.line else '', LEVELS[f.level], _plain(f.why), _plain(f.rule)))
        if f.fix:
            lines.append('    fix: %s' % _plain(f.fix))
    lines += ['%s could not finish: %s' % (_name(name), _plain(error)) for name, error in report.errors]
    if unread:
        lines.append('not checked (no text, too large, a link, a submodule, in Git LFS, or an empty message): %d' % len(unread))
        lines += ['    %s' % _name(name) for name in unread]
    shadow = sum(f.level == SHADOW for f in report.findings)
    lines.append('%s: %d check(s) ran, %d finding(s)' % (report.outcome(level), report.ran, len(report.findings) - shadow)
                 + ''.join(', ' + what % n for n, what in (
                     (shadow, '%d in shadow'), (len(report.errors), '%d check(s) could not finish'),
                     (report.skipped, '%d skipped by a guard or a gate'), (report.other, '%d for another kind of input')) if n))
    return '\n'.join(lines)


def nothing_as_json(why):
    return json.dumps({'version': 1, 'outcome': 'nothing', 'why': why}, indent=2)


def as_json(report, unread=(), level=ENFORCE):
    return json.dumps({
        'version': 1,
        'outcome': report.outcome(level),
        'ran': report.ran,
        'skipped': report.skipped,
        'other': report.other,
        'findings': [{'rule': f.rule, 'level': LEVELS[f.level], 'where': f.where, 'line': f.line, 'why': f.why,
                      'fix': f.fix} for f in report.findings],
        'errors': [{'check': c, 'error': e} for c, e in report.errors],
        'unread': list(unread),
    }, indent=2)
