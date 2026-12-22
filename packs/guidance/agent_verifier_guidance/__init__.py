"""The pack `guidance`: the files that tell agents what to do stay true, whole and readable.

  guidance.references   each link and each path that a guidance file writes leads to something that exists
  guidance.losses       no statement disappears from the guidance without being named as intended
  guidance.prose        no sentence, passage or file grows past what its readers take in

`guidance.losses` compares a change with what it replaces. It cuts the old text into its statements, and looks for each
in all of the new guidance, so a statement that only moved is not lost. Those shorter than `shortest` are not looked
for, because a short one is often said again in other words."""
import posixpath
import re

from agent_verifier import WARN, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import matches

FENCE = re.compile(r'^[ \t]*(```|~~~).*?^[ \t]*\1[ \t]*$', re.M | re.S)
LINK = re.compile(r'(?<!!)\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?[^)\n]*\)')
CODE = re.compile(r'`([^`\s]+)`')
PATH = re.compile(r'(?:\.{0,2}/)?[\w.@-]+(?:/[\w.@-]+)*/?')
WORD = re.compile(r'\w')


def without_code(text):
    """The text with its code blocks emptied, so that the lines keep their numbers."""
    return FENCE.sub(lambda m: '\n' * m.group(0).count('\n'), text)


def statements(text, shortest):
    """The statements of a text, each in one spelling of its spaces."""
    out = {}
    text = re.sub(r'^\s*(?:[-*+]|\d+\.|#+|>)\s+', '\n\n', text, flags=re.M)
    for block in re.split(r'\n\s*\n', text):
        for sentence in re.split(r'(?<=[.;:!?])\s+|\s+[·—]\s+|\s*\|\s*', ' '.join(block.split())):
            if len(sentence) >= shortest and sum(c.isalpha() for c in sentence) * 2 > shortest:
                out.setdefault(sentence.rstrip('.;: '), None)
    return list(out)


def sentences(text):
    """(line, words) of each sentence of the prose: code blocks, tables and headings are left out."""
    prose = re.sub(r'^[ \t]*(?:\||#).*$', '', without_code(text), flags=re.M)
    for m in re.finditer(r'\S(?:(?!\n\s*(?:\n|[-*+] |\d+\. ))[\s\S])*', prose):
        at = m.start()
        for sentence in re.split(r'(?<=[.!?])(?=\s)', m.group(0)):
            lead = len(sentence) - len(sentence.lstrip())
            yield prose.count('\n', 0, at + lead) + 1, [w for w in sentence.split() if WORD.search(w)]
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
    past = re.compile(r'\b(?:%s)\b' % '|'.join(map(re.escape, s['past'])), re.I) if s['past'] else None

    def documents(i):
        return [p for p in i.parts if p.kind == 'file' and p.text and matches(p.name, s['documents'])]

    def references(i):
        folders = {x.rsplit('/', 1)[0] for x in i.tree if '/' in x}

        def reachable(path):
            """Whether a path exists, or cannot be known: outside the repository, or inside another one mounted in it."""
            above = [path[:n] for n, c in enumerate(path) if c == '/']
            return path in i.tree or path == '.' or path.split('/')[0] == '..' or any(
                x in i.tree and x not in folders for x in above)

        for p in documents(i):
            folder = posixpath.dirname(p.name)
            for n, line in enumerate(without_code(p.text).splitlines(), 1):
                if past and past.search(line):
                    continue                    # it says itself that the path is gone
                links = [m.group(1).split('#')[0].split('?')[0] for m in LINK.finditer(line)]
                links = [x for x in links if x and not re.match(r'[a-z][a-z0-9+.-]*:|//', x, re.I)]
                codes = [m.group(1) for m in CODE.finditer(line)]
                codes = [x for x in codes if PATH.fullmatch(x) and '/' in x.strip('/')
                         and (x.endswith('/') or re.search(r'\.[a-z]\w{0,4}$', x))]
                for x in dict.fromkeys(links + codes):
                    from_here, from_top = posixpath.normpath(posixpath.join(folder, x)), posixpath.normpath(x.lstrip('/'))
                    if not reachable(from_here) and not reachable(from_top):
                        yield Finding('guidance.references', p.name, '%s leads nowhere' % x,
                                      'correct the path, or say in the same line that it is gone', n)

    def losses(i):
        now = ' '.join(' '.join(p.text.split()) for p in i.parts if p.kind == 'file' and matches(p.name, s['documents']))
        for p in i.parts:
            if p.kind != 'file' or not p.before or p.before == p.text or not matches(p.name, s['documents']):
                continue
            for x in statements(p.before, s['shortest']):
                if x not in now and not any(k in x for k in s['intended']):
                    yield Finding('guidance.losses', p.name, 'this statement is gone: "%s"' % (x[:160] + '...' * (len(x) > 160)),
                                  'bring it back, or name it under [pack.guidance] settings.intended')

    def prose(i):
        for p in documents(i):
            found = list(sentences(p.text))
            for line, words in found:
                if len(words) > s['sentence']:
                    yield Finding('guidance.prose', p.name, 'a sentence of %d words, more than %d' % (len(words), s['sentence']),
                                  'split it', line)
            flat = [(w.lower(), line) for line, words in found for w in words]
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


def _guide(text, before=None, *more, tree=()):
    return Input('change', (Part('AGENTS.md', text, before=before), *more), tree=frozenset(('AGENTS.md', *tree)))


FIXTURES = [
    Fixture('guidance.references', True, _guide('Read [the plan](docs/plan.md).')),
    Fixture('guidance.references', True, _guide('Read `docs/plan.md`.')),
    Fixture('guidance.references', False, _guide('Read [the plan](docs/plan.md#beds) and `docs/plan.md`.', tree=['docs/plan.md'])),
    Fixture('guidance.references', False, _guide('`docs/plan.md` was removed.\n```\n[x](docs/plan.md)\n```\n[y](https://x.example/y)')),
    Fixture('guidance.references', False, _guide('[x](mounted/plan.md), [y](../other/plan.md)', tree=['mounted'])),
    Fixture('guidance.references', True, _guide('[x](docs/plan.md)', tree=['docs', 'docs/beds.md'])),
    Fixture('guidance.losses', True, _guide('Water the plants.', RULE)),
    Fixture('guidance.losses', True, _guide('', RULE)),
    Fixture('guidance.losses', False, _guide('- ' + RULE.replace(', ', ',\n  '), RULE)),
    Fixture('guidance.losses', False, _guide('Moved.', RULE, Part('CLAUDE.md', RULE))),
    Fixture('guidance.losses', False, _guide('Rain does it.', RULE), {'intended': ['Water the tomatoes']}),
    Fixture('guidance.prose', True, _guide(LONG)),
    Fixture('guidance.prose', True, _guide('%s\n\nThen rest. %s' % (RULE, RULE))),
    Fixture('guidance.prose', True, _guide(RULE), {'words': 5}),
    Fixture('guidance.prose', False, _guide('| %s |\n\n%s\n' % (LONG, RULE))),
]

pack = Pack('guidance', (1, 0), checks, {
    'documents': ['**/AGENTS.md', '**/CLAUDE.md', '**/SKILL.md'],
    'past': ['removed', 'renamed', 'retired', 'deleted', 'formerly', 'no longer'],     # words that excuse a dead path
    'shortest': 55,                     # the shortest statement, in characters, that losses looks for
    'intended': [],                     # words of the statements that a change means to drop
    'sentence': 40,                     # the most words in a sentence
    'passage': 10,                      # the length, in words, from which a repeated passage counts
    'words': 0,                         # the most words in a file; 0 for no bound
}, FIXTURES)
