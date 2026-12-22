"""A report as text for people and as JSON for programs, and the exit codes."""
import json

from agent_verifier.model import ENFORCE, LEVELS, SHADOW

PASSED, FAILED, MISUSED, UNCHECKED, NOTHING = 0, 1, 2, 3, 4
CODES = {'pass': PASSED, 'fail': FAILED, 'unchecked': UNCHECKED}


def exit_code(report, level=ENFORCE):
    return CODES[report.outcome(level)]


def _where(f):
    return '%s:%d' % (f.where, f.line) if f.line else f.where


def as_text(report, unread=(), level=ENFORCE):
    lines = []
    for f in report.findings:
        if f.level == SHADOW:
            continue
        lines.append('%s: %s: %s [%s]' % (_where(f), LEVELS[f.level], f.why, f.rule))
        if f.fix:
            lines.append('    fix: %s' % f.fix)
    lines += ['%s could not finish: %s' % e for e in report.errors]
    if unread:
        lines.append('not checked, because not text, a link, a submodule or too large: %d, %s' % (
            len(unread), ', '.join(unread[:5]) + (', ...' if len(unread) > 5 else '')))
    shadow = sum(f.level == SHADOW for f in report.findings)
    lines.append('%s: %d check(s) ran, %d finding(s)%s%s' % (
        report.outcome(level), report.ran, len(report.findings) - shadow,
        ', %d in shadow' % shadow if shadow else '',
        ', %d check(s) could not finish' % len(report.errors) if report.errors else ''))
    return '\n'.join(lines)


def as_json(report, unread=(), level=ENFORCE):
    return json.dumps({
        'version': 1,
        'outcome': report.outcome(level),
        'ran': report.ran,
        'findings': [{'rule': f.rule, 'level': LEVELS[f.level], 'where': f.where, 'line': f.line, 'why': f.why,
                      'fix': f.fix} for f in report.findings],
        'errors': [{'check': c, 'error': e} for c, e in report.errors],
        'unread': list(unread),
    }, ensure_ascii=False, indent=2)
