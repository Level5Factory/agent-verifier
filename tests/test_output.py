"""What people and programs read of a report."""
import json

from agent_verifier import ENFORCE, SHADOW, WARN, Finding, Report
from agent_verifier.output import as_json, as_text, exit_code

ODD = 'a\npass: 5 check(s) ran\x1b[2J'
PLAIN = 'a\\npass: 5 check(s) ran\\x1b[2J'


def test_nothing_in_a_finding_or_an_error_adds_a_line():
    report = Report([Finding('t.x', ODD, ODD, ODD, 3, WARN)], [('t.y', ODD)], ran=2)
    assert as_text(report, [ODD]).split('\n') == [
        '%s:3: warn: %s [t.x]' % (PLAIN, PLAIN), '    fix: ' + PLAIN, 't.y could not finish: ' + PLAIN,
        'not checked (no text, too large, a link, a submodule, in Git LFS, or an empty message): 1', '    ' + PLAIN,
        'unchecked: 2 check(s) ran, 1 finding(s), 1 check(s) could not finish']
    assert json.loads(as_json(report, [ODD]))['findings'][0]['why'] == ODD
    assert exit_code(report) == 3


def test_a_shadow_finding_is_counted_and_not_shown():
    report = Report([Finding('t.x', 'f', 'odd', level=SHADOW)], ran=1)
    assert as_text(report) == 'pass: 1 check(s) ran, 0 finding(s), 1 in shadow' and exit_code(report) == 0
    assert exit_code(Report([Finding('t.x', 'f', 'odd', level=ENFORCE)], ran=1)) == 1
