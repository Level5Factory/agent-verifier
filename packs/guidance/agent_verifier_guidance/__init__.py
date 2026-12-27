"""The pack `guidance`: the files that tell agents what to do stay true, whole and readable.

  guidance.references   each link, each picture and each path that a guidance file writes leads to something that exists
  guidance.losses       no statement disappears from the guidance without being named as intended
  guidance.prose        no sentence, passage or file grows past what its readers take in

`guidance.losses` compares a change with what it replaces. It cuts the old text into its statements, and looks for each
in all of the new guidance, so a statement that only moved is not lost. Those shorter than `shortest` are not looked
for, because a short one is often said again in other words.

A guidance file that cannot be read is a finding, and where no file is named as `documents` says, the checks could not look."""
import posixpath
import re
from urllib.parse import unquote

from agent_verifier import WARN, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import idle, matches, there

FENCE = re.compile(r'[ \t]*(`{3,}+(?!.*`)|~{3,})(.*)')          # words after ``` that hold a ` make it code in a line of text
# In the text, or as a definition: [words]: path. Bounded, so that a long line of signs is still read in one go.
LINK = re.compile(r'(?:\]\(|^ {0,3}\[(?!\^)[^\]]{1,200}\]:)\s{0,9}(?:<([^<>]{1,1000})>|((?:[^()\s<>]|\([^()\s]{0,200}\)){1,1000}))')
CODE = re.compile(r'`([^`\s]{1,1000})`')
PATH = re.compile(r'(?:\.{0,2}/)?[\w.@-]+(?:/[\w.@-]+)*/?')
WORD = re.compile(r'\w')
MOST = 100                              # the lost statements that are named, for one file


def without_code(text):
    """The text with its code blocks emptied, so that the lines keep their numbers. A block that is never closed is text."""
    lines, start, fence = text.split('\n'), 0, ''
    out = list(lines)
    for n, line in enumerate(lines):
        m = FENCE.match(line)
        if m and not fence:
            start, fence = n, m.group(1)
        elif m and m.group(1).startswith(fence) and not m.group(2).strip():
            out[start:n + 1] = [''] * (n + 1 - start)
            fence = ''
    return '\n'.join(out)


def statements(text, shortest):
    """The statements of a text, each in one spelling of its spaces."""
    out = {}
    text = re.sub(r'^[ \t]*(?:[-*+]|\d+\.|#+|>)\s+', '\n\n', text, flags=re.M)
    for block in re.split(r'\n\s*\n', text):
        for sentence in re.split(r'(?<=[.;:!?])\s+|\s+[·—]\s+|\s*\|\s*', ' '.join(block.split())):
            if len(sentence) >= shortest and sum(c.isalpha() for c in sentence) * 2 > shortest:
                out.setdefault(sentence.rstrip('.;: '), None)
    return list(out)


def sentences(text):
    """(line, words, sentence) of each sentence of the prose: code blocks, tables and headings are left out."""
    prose = re.sub(r'^[ \t]*(?:\||#).*$', '', without_code(text), flags=re.M)
    line, counted = 1, 0
    for m in re.finditer(r'\S(?:(?!\n\s*(?:\n|[-*+] |\d+\. ))[\s\S])*', prose):
        at = m.start()
        for sentence in re.split(r'(?<=[.!?])(?=\s)', m.group(0)):
            starts = at + len(sentence) - len(sentence.lstrip())
            line, counted = line + prose.count('\n', counted, starts), starts
            yield line, [w for w in sentence.split() if WORD.search(w)], sentence
            at += len(sentence)


def repeats(words, size):
    """The first index of each passage of `size` words that comes again later."""
    seen, out, last = {}, [], -size
    for n in range(len(words) - size + 1):
        key = tuple(words[n:n + size])
        if key not in seen:
            seen[key] = n
        elif n - last >= size and n - seen[key] >= size:
            out.append((seen[key], n))
            last = n
    return out


def checks(s):
    if not s['documents'] or idle(s['documents']):      # the checks would look at nothing, and pass
        raise ValueError('documents: %s' % (', '.join(idle(s['documents'])) + ' matches no file' if s['documents'] else 'name a file'))
    if min(s['shortest'], s['sentence'], s['passage']) < 1:
        raise ValueError('shortest, sentence and passage must be 1 or more')
    if not all(x.strip() for x in [*s['past'], *s['intended']]):        # an empty one is in every line, and excuses it
        raise ValueError('past and intended must not hold an empty text')
    past = re.compile(r'\b(?:%s)\b' % '|'.join(map(re.escape, s['past'])), re.I) if s['past'] else None

    def documents(i):
        """The guidance files that hold a text. LookupError when the repository has none that is named so."""
        if not any(there(i, s['documents'])):
            raise LookupError('no file is named %s (see [pack.guidance] settings.documents)' % ' or '.join(s['documents']))
        return texts(i)

    def texts(i):
        return [p for p in i.parts if p.kind == 'file' and p.text and matches(p.name, s['documents'])]

    def unread(i, rule):
        return [Finding(rule, x, 'this guidance cannot be read: it is a link, too large or no text',
                        'make it a file of text, or name the files to read under [pack.guidance] settings.documents')
                for x in i.unread if matches(x, s['documents'])]

    def references(i):
        folders = {x.rsplit('/', 1)[0] for x in i.tree if '/' in x}

        def reachable(path):
            """Whether a path exists, or cannot be known: outside the repository, or inside another one mounted in it."""
            above = [path[:n] for n, c in enumerate(path) if c == '/']
            return path in i.tree or path == '.' or path.split('/')[0] == '..' or any(
                x in i.tree and x not in folders for x in above)

        yield from unread(i, 'guidance.references')
        for p in documents(i):
            folder = posixpath.dirname(p.name)
            for n, line in enumerate(without_code(p.text).splitlines(), 1):
                if past and past.search(line):
                    continue                    # it says itself that the path is gone
                links = [unquote((m.group(1) or m.group(2)).split('#')[0].split('?')[0]) for m in LINK.finditer(line)]
                links = [x for x in links if x and not re.match(r'[a-z][a-z0-9+.-]*:|//', x, re.I)]
                codes = [m.group(1) for m in CODE.finditer(line)]
                codes = [x for x in codes if PATH.fullmatch(x) and '/' in x.strip('/')
                         and (x.endswith('/') or re.search(r'\.[a-z]\w{0,4}$', x))]
                for x in dict.fromkeys(links + codes):
                    from_here, from_top = posixpath.normpath(posixpath.join(folder, x)), posixpath.normpath(x.lstrip('/'))
                    # seen from the top, a path that climbs would always lead out of the repository, and so be excused
                    if not reachable(from_here) and (from_top.startswith('..') or not reachable(from_top)):
                        yield Finding('guidance.references', p.name, '%s leads nowhere' % x,
                                      'correct the path, or say in the same line that it is gone', n, about=x)

    def losses(i):
        given = texts(i)
        now, whole = ' '.join(' '.join(p.text.split()) for p in given), {x for p in given for x in statements(p.text, s['shortest'])}
        yield from unread(i, 'guidance.losses')
        for p in i.parts:
            if p.kind != 'file' or not p.before or p.before == p.text or not matches(p.name, s['documents']):
                continue
            gone = (x for x in statements(p.before, s['shortest'])
                    if x not in whole and x not in now and not any(k in x for k in s['intended']))
            for n, x in enumerate(gone):
                if n == MOST:
                    yield Finding('guidance.losses', p.name, 'more statements are gone than the %d named here' % MOST)
                    break
                yield Finding('guidance.losses', p.name, 'this statement is gone: "%s"' % (x[:160] + '...' * (len(x) > 160)),
                              'bring it back, or name it under [pack.guidance] settings.intended')
        documents(i)                                    # only now, so that what the last guide said is named when it is deleted

    def prose(i):
        yield from unread(i, 'guidance.prose')
        for p in documents(i):
            found = list(sentences(p.text))
            for line, words, sentence in found:
                if len(words) > s['sentence']:
                    yield Finding('guidance.prose', p.name, 'a sentence of %d words, more than %d' % (len(words), s['sentence']),
                                  'split it', line, about=sentence)
            flat = [(w.lower(), line) for line, words, _ in found for w in words]
            for one, two in repeats([w for w, _ in flat], s['passage']):
                yield Finding('guidance.prose', p.name, 'the passage "%s ..." says again what line %d says' % (
                    ' '.join(w for w, _ in flat[two:two + 6]), flat[one][1]), 'say it once', flat[two][1])
            total = sum(1 for w in p.text.split() if WORD.search(w))
            if s['words'] and total > s['words']:
                yield Finding('guidance.prose', p.name, '%d words, more than %d' % (total, s['words']),
                              'move what is seldom needed into a file of its own')

    reads, files = frozenset({'change'}), tuple(s['documents'])
    return [Check('guidance.references', references, reads, WARN, 'textual', files),
            Check('guidance.losses', losses, reads, WARN, 'textual', files),
            Check('guidance.prose', prose, reads, WARN)]


RULE = 'Water the tomatoes in the morning, before the sun reaches the greenhouse.'
LONG = ' '.join(['water'] * 41) + '.'


def _guide(text, before=None, *more, tree=(), name='AGENTS.md'):
    return Input('change', (Part(name, text, before=before), *more), tree=frozenset((name, *tree)))


GONE = Input('change', (), tree=frozenset(['AGENTS.md']), unread=('AGENTS.md',))      # say, a link has taken its place
FIXTURES = [
    *[Fixture('guidance.' + x, True, GONE) for x in ('references', 'losses', 'prose')],
    Fixture('guidance.references', True, _guide('Read [the plan](docs/plan.md).')),
    Fixture('guidance.references', True, _guide('Read `docs/plan.md`.')),
    Fixture('guidance.references', True, _guide('[x](../missing.md)', name='docs/AGENTS.md')),
    Fixture('guidance.references', True, _guide('`beds/../../missing.md`', name='docs/AGENTS.md')),
    Fixture('guidance.references', False, _guide('[x](../plan.md), [y](docs/beds.md), [z](/plan.md), [w](../../other/plan.md)',
                                                 tree=['plan.md', 'docs/beds.md'], name='docs/AGENTS.md')),
    Fixture('guidance.references', True, _guide('Read [the plan].\n\n[the plan]: docs/plan.md')),
    Fixture('guidance.references', False, _guide('[a](<my plan.md>), [b](my%20plan.md "The plan"), [c](plan_(new).md)\n[d]: my%20plan.md',
                                                 tree=['my plan.md', 'plan_(new).md'])),
    Fixture('guidance.references', True, _guide('![The beds](docs/beds.png)')),
    Fixture('guidance.references', True, _guide('```\n[x](docs/plan.md)\n')),
    Fixture('guidance.references', True, _guide('```npm test```\n[x](docs/plan.md)\n```\ncode\n```\n')),
    Fixture('guidance.references', False, _guide('````\n```\n[x](docs/plan.md)\n```\n[y](docs/plan.md)\n````\n')),
    Fixture('guidance.references', False, _guide('```\n```sow\n[x](docs/plan.md)\n```\n')),
    Fixture('guidance.references', False, _guide('Rake `beds/north`, `npm run a/b.js`, `plan.md` and `x/y.z(1)`. [Here](./) and [below](#beds).')),
    Fixture('guidance.references', False, _guide('Rake the beds.[^1]\n\n[^1]: See the manual.')),
    Fixture('guidance.references', True, _guide('Rake `beds/north/`.')),
    Fixture('guidance.references', True, _guide('`docs/plan.md` was removed.'), {'past': []}),
    Fixture('guidance.references', False, _guide('', None, Part('menu.md', '[x](docs/plan.md)'))),
    Fixture('guidance.references', False, Input('change', (), tree=frozenset(['AGENTS.md']), unread=('beds.png',))),
    Fixture('guidance.references', False, _guide('Read [the plan](docs/plan.md#beds) and `docs/plan.md`.', tree=['docs/plan.md'])),
    Fixture('guidance.references', False, _guide('`docs/plan.md` was removed.\n```\n[x](docs/plan.md)\n```\n[y](https://x.example/y)')),
    Fixture('guidance.references', False, _guide('[x](mounted/plan.md), [y](../other/plan.md)', tree=['mounted'])),
    Fixture('guidance.references', True, _guide('[x](docs/plan.md)', tree=['doc', 'docs', 'docs/beds.md'])),
    Fixture('guidance.losses', True, _guide('Water the plants.', RULE)),
    Fixture('guidance.losses', True, _guide('', RULE)),
    Fixture('guidance.losses', False, _guide('- ' + RULE.replace(', ', ',\n  '), RULE)),
    *[Fixture('guidance.losses', False, _guide('Moved.', RULE, Part(x, RULE))) for x in ('CLAUDE.md', 'GEMINI.md', '.github/copilot-instructions.md')],
    Fixture('guidance.losses', False, _guide('Early: ' + RULE[:-1] + ' and warms it.', RULE)),
    Fixture('guidance.losses', False, _guide('Rest.', 'Water them.\n\n' + '1, 2, 3, ' * 9)),
    Fixture('guidance.losses', False, _guide('', None, Part('menu.md', '', before=RULE))),
    Fixture('guidance.losses', False, _guide('Rain does it.', RULE), {'intended': ['Water the tomatoes']}),
    Fixture('guidance.prose', True, _guide(LONG)),
    Fixture('guidance.prose', True, _guide('%s\n\nThen rest. %s' % (RULE, RULE))),
    Fixture('guidance.prose', True, _guide(RULE), {'words': 11}),
    Fixture('guidance.prose', False, _guide(RULE + ' - -'), {'words': 12}),
    Fixture('guidance.prose', False, _guide('Water ' * 40 + '- - -.'), {'passage': 41}),
    Fixture('guidance.prose', False, _guide('a b a b a b'), {'passage': 4}),
    Fixture('guidance.prose', False, _guide('| %s |\n\n%s\n' % (LONG, RULE))),
]

pack = Pack('guidance', (1, 4), checks, {
    'documents': ['**/AGENTS.md', '**/CLAUDE.md', '**/GEMINI.md', '**/QWEN.md', '**/copilot-instructions.md', '**/SKILL.md'],
    'past': ['removed', 'renamed', 'retired', 'deleted', 'formerly', 'no longer'],     # words that excuse a dead path
    'shortest': 55,                     # the shortest statement, in characters, that losses looks for
    'intended': [],                     # words of the statements that a change means to drop
    'sentence': 40,                     # the most words in a sentence
    'passage': 10,                      # the length, in words, from which a repeated passage counts
    'words': 0,                         # the most words in a file; 0 for no bound
}, FIXTURES)
