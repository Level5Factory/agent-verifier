"""The pack `records`: what a file records, and can be worked out again, is worked out again rather than trusted.

  records.totals      a recorded total is the sum of the parts written beside it
  records.numbering   a numbered series runs 1, 2, 3 with no gap and no number used twice
  records.copies      a file that is copied into another is there word for word

The last two exist only where `series` and `copies` say what to look at."""
import re

from agent_verifier import ENFORCE, WARN, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import idle, matches

N = r'(\d[\d,]*)'
TOTALS = [
    r'(?i)(?<![\d,])(?P<total>\d[\d,]*) (?:checks|tests|cases)\s*[:,(—–-]+\s*' + N + r' pass(?:ed)?(?:, ' + N + r' warn(?:ings?|ed)?)?, '
    + N + r' fail(?:ed|ures?)?(?:, ' + N + r' skip(?:ped)?)?(?:, ' + N + r' errors?)?\b'
    r'(?![ ,;:/+&|(\[—–-]*(?:and |plus )?\d[\d,]* (?!m?s\b|sec|min|hours?\b)[a-z])',
]                                       # a line that goes on with a part of another kind, and not with a time or a date, is left alone


def number(text):
    return int(text.replace(',', ''))


def checks(s):
    totals_ = [re.compile(x) for x in s['totals']]
    series = [re.compile(x, re.M) for x in s['series']]
    if any('total' not in x.groupindex or x.groups < 2 for x in totals_):
        raise ValueError('each pattern of `totals` needs a group named total, and a group for each part')
    if any(x.groups != 1 for x in series):
        raise ValueError('each pattern of `series` needs one group, the number')
    if not all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x) for x in s['copies']):
        raise ValueError('each entry of `copies` is a pair: the source, and the file that holds a copy')

    if not s['documents'] or idle(s['documents']):      # the checks would look at nothing, and pass
        raise ValueError('documents: %s' % (', '.join(idle(s['documents'])) + ' matches no file' if s['documents'] else 'name a file'))

    def documents(i):
        """The messages, and the files named so. LookupError when a repository has none that can be read."""
        there = ({p.name for p in i.parts if p.kind == 'file'} | i.tree) - set(i.unread)
        if i.surface == 'change' and not any(matches(x, s['documents']) for x in there):
            raise LookupError('no file that can be read is named %s (see [pack.records] settings.documents)' % ' or '.join(s['documents']))
        return [p for p in i.parts if p.kind == 'message' or p.kind == 'file' and matches(p.name, s['documents'])]

    def unread(i, rule):
        """At `warn`, because the text of a link is often read under its own name."""
        return [Finding(rule, x, 'this record cannot be read: it is a link, too large or no text', level=WARN)
                for x in i.unread if matches(x, s['documents'])]

    def totals(i):
        yield from unread(i, 'records.totals')
        for p in documents(i):
            for pattern in totals_:
                line, at = 1, 0
                for m in pattern.finditer(p.text):
                    line, at = line + p.text.count('\n', at, m.start()), m.start()
                    total = m.start('total')
                    parts = [number(x) for n, x in enumerate(m.groups(), 1) if x and m.start(n) != total]
                    if sum(parts) != number(m.group('total')):
                        yield Finding('records.totals', p.name, '%s is not the sum of its parts, which is %d: "%s"' % (
                            m.group('total'), sum(parts), m.group(0)), 'count again, and record what was counted',
                            line)

    def numbering(i):
        yield from unread(i, 'records.numbering')
        for p in documents(i):
            for pattern in series:
                last, line, at = 0, 1, 0
                for m in pattern.finditer(p.text):
                    n, line, at = number(m.group(1)), line + p.text.count('\n', at, m.start()), m.start()
                    if n != last + 1:
                        yield Finding('records.numbering', p.name, '%s comes after %s' % (
                            m.group(0).strip(), last or 'nothing, so the series does not start at 1'),
                            'number the series without a gap', line)
                    last = n

    def copies(i):
        have = {p.name: p.text for p in i.parts if p.kind == 'file'}
        for source, holder in s['copies']:
            for name in (source, holder):
                if not have.get(name, '').strip():      # a deleted file comes with an empty text
                    yield Finding('records.copies', name, 'this file of a pair of copies is missing, empty or unreadable')
            if source in have and have.get(holder, '').strip() and have[source].strip() not in have[holder]:
                yield Finding('records.copies', holder, 'the copy of %s differs from it' % source,
                              'change %s, and copy it again' % source)

    change = frozenset({'change'})
    made = [(totals_, Check('records.totals', totals, frozenset({'change', 'message'}), ENFORCE, state=True)),
            (series, Check('records.numbering', numbering, frozenset({'change', 'message'}), WARN, state=True)),
            (s['copies'], Check('records.copies', copies, change, ENFORCE, 'textual', tuple(x for pair in s['copies'] for x in pair), state=True))]
    return [check for given, check in made if given]    # one that is told nothing to look for would always pass


def _doc(text, *more):
    return Input('change', (Part('log.md', text), *more))


LOAVES, PAIR = {'series': [r'^Loaf (\d+):']}, {'copies': [['bread.txt', 'log.md']]}
BREAD = Part('bread.txt', 'Flour, water, salt.\n')
WRONG = '12 tests: 9 passed, 1 failed\n'
LINK = Input('change', (Part('log.md', 'Rye\n'),), unread=('old.md',))
FIXTURES = [
    Fixture('records.totals', True, LINK),
    Fixture('records.numbering', True, LINK, LOAVES),
    Fixture('records.totals', True, _doc('Result: 12 tests: 9 passed, 1 failed')),
    Fixture('records.totals', True, Input('message', (Part('reply', '1,200 checks — 1,199 PASS, 2 WARN, 0 FAIL', 'message'),))),
    Fixture('records.totals', False, _doc('1,200 checks — 1,198 PASS, 2 WARN, 0 FAIL\n12 tests: 9 passed, 1 failed, 2 skipped\n')),
    Fixture('records.totals', True, _doc('12 tests: 9 passed, 1 failed, 1 errors\n')),
    Fixture('records.totals', False, _doc('12 tests: 9 passed, 1 failed, 2 errors\n12 tests: 9 passed, 1 failed, 2 to do\n')),
    *[Fixture('records.totals', False, _doc('12 tests: 9 passed, 1 failed%s2 skipped)\n' % x)) for x in ('; ', ' (', ' and ', ' + ', ' / ', ' — ')],
    *[Fixture('records.totals', True, _doc('12 tests: 9 passed, 1 failed%s\n' % x)) for x in (' (3.2s)', ', 3 s', ' (2026-01-03)', ' in 4 minutes')],
    Fixture('records.totals', True, _doc('3 loaves, 1 burnt\n4 loaves, 4 burnt\n'), {'totals': [r'(?P<total>\d+) loaves, (\d+) burnt']}),
    Fixture('records.totals', False, Input('change', (Part('log.md', ''), Part('log.txt', WRONG), Part('commit 1a2b3c4d5', WRONG, 'commit')),
                                           unread=('photo.png',))),
    Fixture('records.numbering', True, _doc('Loaf 1: rye\nLoaf 3: oat\n'), LOAVES),
    Fixture('records.numbering', True, _doc('Loaf 1: rye\nLoaf 1: oat\n'), LOAVES),
    Fixture('records.numbering', True, _doc('Loaf 2: rye\n'), LOAVES),
    Fixture('records.numbering', False, _doc('Loaf 1: rye\nLoaf 2: oat\n'), LOAVES),
    Fixture('records.copies', True, _doc('# Bread\nFlour, water.\n', BREAD), PAIR),
    Fixture('records.copies', True, _doc('# Bread\n'), PAIR),
    Fixture('records.copies', True, _doc('# Bread\n', Part('bread.txt', '', before='Flour, water, salt.\n')), PAIR),
    Fixture('records.copies', False, _doc('# Bread\n\nFlour, water, salt.\n\nBake.\n', BREAD), PAIR),
]

pack = Pack('records', (1, 4), checks, {
    'documents': ['**/*.md'],           # where totals and series are looked for
    'totals': TOTALS,                   # patterns with a group named total, and a group for each part
    'series': [],                       # patterns whose one group is the number: '^### Decision (\d+)'
    'copies': [],                       # pairs: ["tools/build.sh", "docs/MANUAL.md"]
}, FIXTURES)
