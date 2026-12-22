"""The pack `test-reports`: a green run of tests says little if most of them were skipped, or if few were found at all.

  test-reports.counts    at most `skipped` tests were skipped, and at least `least` ran, in all the reports together

It reads JUnit XML, which most test runners can write, as in `pytest --junitxml=report.xml`, and which goes to
`verify run tests --message report.xml`. Skipped is what the runner calls so: pytest also counts a test that was expected
to fail, and one of which a part was skipped. A failed test is no finding here, because the runner itself has said so."""
from dataclasses import dataclass
from xml.parsers import expat

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part

FIX = 'let the tests run; only somebody who answers for them may change the limit'
SUITES, IDLE = {'testsuites', 'testsuite'}, {'notrun', 'skipped', 'disabled', 'suppressed', 'ignored', 'pending'}


@dataclass(slots=True)
class _Element:
    """An open element: what it says of itself, and how many tests in it ran and were skipped."""
    tag: str
    tests: int = 0
    idle: int = 0                       # as it says: how many it skipped, or for a test whether it was skipped
    name: str = ''
    ran: int = 0
    skipped: int = 0


class _Reader:
    """Takes what the parser finds, one element at a time, and keeps no output of a test, which can be long."""

    def __init__(self):
        self.open, self.names = [_Element('')], []      # the names of the skipped

    def doctype(self, *_):              # one can make a small file grow without end, or take in others
        raise ValueError('it declares a document type, which no test report needs')

    def start(self, tag, attributes):
        x, above = _Element(tag.rpartition('}')[2]), self.open[-1]
        if len(self.open) == 1 and x.tag not in SUITES:
            raise ValueError('it is no JUnit XML: it starts with <%s>' % x.tag[:40])
        if x.tag == 'testcase':
            x.name = '.'.join(filter(None, (attributes.get('classname'), attributes.get('name'))))
            x.idle = any(attributes.get(k, '').lower() in IDLE for k in ('status', 'result'))
        elif x.tag == 'skipped' and above.tag == 'testcase':
            above.idle = True
        elif x.tag in SUITES:
            x.tests, *idle = given = [int(attributes.get(k) or 0) for k in ('tests', 'skipped', 'disabled')]
            x.idle = sum(idle)
            if min(given) < 0:
                raise ValueError('it counts fewer tests than none')
        self.open.append(x)

    def end(self, _):
        """Counts an element into the one around it. What a suite says of the skipped holds for all in it, so the larger number
        counts. What it says of its tests counts only if it lists none, as some runners count each assertion there."""
        x = self.open.pop()
        if x.tag == 'testcase':
            x.ran, x.skipped = x.ran + (not x.idle), x.skipped + x.idle
            self.names += [x.name] * bool(x.idle and x.name)
        elif x.tag in SUITES:
            x.ran = x.ran if x.ran or x.skipped else max(x.tests - x.idle, 0)
            x.skipped = max(x.skipped, x.idle)
        self.open[-1].ran += x.ran
        self.open[-1].skipped += x.skipped


def _read(part):
    """How many tests ran, how many were skipped, and the names of those."""
    parser, reader = expat.ParserCreate(namespace_separator='}'), _Reader()
    parser.StartDoctypeDeclHandler, parser.StartElementHandler, parser.EndElementHandler = reader.doctype, reader.start, reader.end
    try:
        parser.Parse(part.text, True)
    except (expat.ExpatError, ValueError) as e:
        raise ValueError('%s cannot be read as a test report: %s' % (part.name, e)) from None
    return reader.open[0].ran, reader.open[0].skipped, reader.names


def checks(s):
    most, least = s['skipped'], s['least']
    if most < 0 or least < 1:
        raise ValueError('skipped must be 0 or more, and least 1 or more')

    def counts(i):
        read = [_read(p) for p in i.parts]
        ran, skipped = sum(x[0] for x in read), sum(x[1] for x in read)
        where = i.parts[0].name if len(i.parts) == 1 else '%d reports' % len(i.parts)
        if skipped > most:
            shown = ''
            for name in (name for x in read for name in x[2]):
                if len(shown) + len(name) > 100:
                    break
                shown += ', ' * bool(shown) + name
            yield Finding('test-reports.counts', where, '%d of %d tests were skipped, and at most %d may be%s' % (
                skipped, ran + skipped, most, ', such as ' + shown if shown else ''), FIX)
        if ran < least:
            yield Finding('test-reports.counts', where, '%d tests ran, and at least %d must' % (ran, least), FIX)

    return [Check('test-reports.counts', counts, frozenset({'message'}), ENFORCE, 'structural')]


def _report(*texts):
    return Input('message', tuple(Part('report-%d.xml' % n, x, 'message') for n, x in enumerate(texts)))


RAN = '<testcase classname="kitchen" name="soup"/>'
IDLES = ('<testcase name="salt"><skipped message="no salt"/></testcase>', '<testcase name="salt" status="notrun"/>',
         '<testcase name="salt" status="run" result="SKIPPED"/>')
SUITE, ROOT = '<testsuite>%s</testsuite>', '<testsuites %s>%s</testsuites>'

FIXTURES = [
    Fixture('test-reports.counts', False, _report(SUITE % RAN)),
    Fixture('test-reports.counts', False, _report('<testsuites xmlns="urn:x" tests="1"><testsuite tests="1">%s</testsuite></testsuites>' % RAN)),
    *[Fixture('test-reports.counts', True, _report(SUITE % (RAN + x))) for x in IDLES],
    *[Fixture('test-reports.counts', False, _report(SUITE % (RAN + x)), {'skipped': 1}) for x in IDLES],
    Fixture('test-reports.counts', True, _report(SUITE % (RAN + IDLES[0]), SUITE % (RAN + IDLES[1])), {'skipped': 1}),
    Fixture('test-reports.counts', True, _report('<testsuites><testsuite tests="9" skipped="1"/><testsuite tests="9" disabled="1"/></testsuites>'), {'skipped': 1}),
    Fixture('test-reports.counts', False, _report('<testsuites tests="9" skipped="1"><testsuite tests="9" skipped="1"/></testsuites>'), {'skipped': 1, 'least': 8}),
    Fixture('test-reports.counts', False, _report(SUITE % (RAN + '<skipped/>'))),
    *[Fixture('test-reports.counts', n == 4, _report(ROOT % ('tests="4" disabled="2"', '<testsuite tests="4" disabled="1" skipped="1"/>')),
              {'skipped': 2, 'least': n - 1}) for n in (3, 4)],            # the root counts the skipped among the disabled
    Fixture('test-reports.counts', True, _report(ROOT % ('', SUITE % (RAN + IDLES[0]) + '<testsuite tests="4" skipped="1">%s</testsuite>' % (3 * RAN))), {'skipped': 1}),
    Fixture('test-reports.counts', True, _report('<testsuite tests="301">%s</testsuite>' % RAN), {'least': 2}),      # each part of a test counts there
    Fixture('test-reports.counts', True, _report(SUITE % '')),
    Fixture('test-reports.counts', True, _report(SUITE % IDLES[0]), {'skipped': 1}),
    Fixture('test-reports.counts', True, _report(SUITE % RAN), {'least': 2}),
    Fixture('test-reports.counts', False, _report(SUITE % RAN, SUITE % RAN), {'least': 2}),
]

pack = Pack('test-reports', (1, 0), checks, {
    'skipped': 0,                       # how many tests may be skipped
    'least': 1,                         # how many must have run
}, FIXTURES)
