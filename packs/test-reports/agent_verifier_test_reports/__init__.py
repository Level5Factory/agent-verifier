"""The pack `test-reports`: a green run of tests says little if most of them were skipped, or if few were found at all.

  test-reports.counts    at most `skipped` tests were skipped, and at least `least` ran, in all the reports together

It reads JUnit XML, which most test runners can write, as in `pytest --junitxml=report.xml`, and which goes to
`verify run tests --message report.xml`. Skipped is what the runner calls so: pytest also counts a test that was expected
to fail. A failed test is no finding here, because the runner itself has said so."""
import xml.etree.ElementTree as ET

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part

FIX = 'let the tests run; only somebody who answers for them may change the limit'
SUITES, IDLE = {'testsuites', 'testsuite'}, {'notrun', 'skipped', 'disabled', 'suppressed', 'ignored', 'pending'}


class _Reader:
    """Takes what the parser finds, one element at a time, and keeps no output of a test, which can be long."""

    def __init__(self):
        self.open, self.tests, self.given = [], [], {'tests': 0, 'skipped': 0, 'disabled': 0}    # tests: [name, skipped]

    def doctype(self, name, pubid, system):
        raise ValueError('it declares a document type, which no test report needs')

    def start(self, tag, attributes):
        tag = tag.rpartition('}')[2]
        if not self.open and tag not in SUITES:
            raise ValueError('it is no JUnit XML: it starts with <%s>' % tag[:40])
        if tag == 'testcase':
            name = '.'.join(x for x in (attributes.get('classname'), attributes.get('name')) if x)
            self.tests.append([name, any(attributes.get(x, '').lower() in IDLE for x in ('status', 'result'))])
        elif tag == 'skipped' and self.open[-1][0] == 'testcase':
            self.tests[-1][1] = True
        elif tag in SUITES:                             # what a suite counts holds for all the suites in it
            for x in self.given:
                if attributes.get(x) and not any(above.get(x) for _, above in self.open):
                    self.given[x] += int(attributes[x])
        self.open.append((tag, attributes))

    def end(self, tag):
        self.open.pop()

    def close(self):
        """All tests, those skipped, and the names of the skipped. A report can count more than it lists."""
        idle = [name for name, skipped in self.tests if skipped]
        return max(len(self.tests), self.given['tests']), max(len(idle), self.given['skipped'] + self.given['disabled']), idle


def _read(part):
    parser = ET.XMLParser(target=_Reader())
    try:
        parser.feed(part.text)
        return parser.close()
    except (ET.ParseError, ValueError) as e:
        raise ValueError('%s cannot be read as a test report: %s' % (part.name, e)) from None


def checks(s):
    most, least = s['skipped'], s['least']
    if most < 0 or least < 1:
        raise ValueError('skipped must be 0 or more, and least 1 or more')

    def counts(i):
        read = [_read(p) for p in i.parts]
        total, skipped = sum(x[0] for x in read), sum(x[1] for x in read)
        where = i.parts[0].name if len(i.parts) == 1 else '%d reports' % len(i.parts)
        if skipped > most:
            names, shown = [name for x in read for name in x[2] if name], ''
            for name in names:
                if len(shown) + len(name) > 100:
                    break
                shown += ', ' * bool(shown) + name
            yield Finding('test-reports.counts', where, '%d of %d tests were skipped, and at most %d may be%s' % (
                skipped, total, most, ', such as ' + shown if shown else ''), FIX)
        if total - skipped < least:
            yield Finding('test-reports.counts', where, '%d tests ran, and at least %d must' % (max(total - skipped, 0), least), FIX)

    return [Check('test-reports.counts', counts, frozenset({'message'}), ENFORCE, 'structural')]


def _report(*texts):
    return Input('message', tuple(Part('report-%d.xml' % n, x, 'message') for n, x in enumerate(texts)))


RAN = '<testcase classname="kitchen" name="soup"/>'
IDLES = ('<testcase name="salt"><skipped message="no salt"/></testcase>', '<testcase name="salt" status="notrun"/>',
         '<testcase name="salt" status="run" result="SKIPPED"/>')
SUITE = '<testsuite>%s</testsuite>'

FIXTURES = [
    Fixture('test-reports.counts', False, _report(SUITE % RAN)),
    Fixture('test-reports.counts', False, _report('<testsuites xmlns="urn:x" tests="1"><testsuite tests="1">%s</testsuite></testsuites>' % RAN)),
    *[Fixture('test-reports.counts', True, _report(SUITE % (RAN + x))) for x in IDLES],
    *[Fixture('test-reports.counts', False, _report(SUITE % (RAN + x)), {'skipped': 1}) for x in IDLES],
    Fixture('test-reports.counts', True, _report(SUITE % (RAN + IDLES[0]), SUITE % (RAN + IDLES[1])), {'skipped': 1}),
    Fixture('test-reports.counts', True, _report('<testsuites><testsuite tests="9" skipped="1"/><testsuite tests="9" disabled="1"/></testsuites>'), {'skipped': 1}),
    Fixture('test-reports.counts', False, _report('<testsuites tests="9" skipped="1"><testsuite tests="9" skipped="1"/></testsuites>'), {'skipped': 1, 'least': 8}),
    Fixture('test-reports.counts', False, _report(SUITE % (RAN + '<skipped/>'))),
    Fixture('test-reports.counts', True, _report(SUITE % '')),
    Fixture('test-reports.counts', True, _report(SUITE % IDLES[0]), {'skipped': 1}),
    Fixture('test-reports.counts', True, _report(SUITE % RAN), {'least': 2}),
    Fixture('test-reports.counts', False, _report(SUITE % RAN, SUITE % RAN), {'least': 2}),
]

pack = Pack('test-reports', (1, 0), checks, {
    'skipped': 0,                       # how many tests may be skipped
    'least': 1,                         # how many must have run
}, FIXTURES)
