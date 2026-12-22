"""The pack `disclosure`: terms that a team keeps to itself stay out of what it publishes.

  disclosure.terms   no term is in a file, its name, a commit message, a branch name or a message

The pack ships with no terms. They come from TOML files outside the repository, named by the environment variable
AGENT_VERIFIER_DISCLOSURE (several are separated like the entries of PATH):

    terms = ["blue heron", '\\bproject[- ]x\\b']     # regular expressions, matched without regard to case

A public log would publish what the check protects, so a finding gives the term's number and not its text, unless
`show` is set. In a changed file only the lines that the change adds are looked at; old text is left to a run over the
whole repository."""
import os
import re
import tomllib

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part

VARIABLE = 'AGENT_VERIFIER_DISCLOSURE'
PLAIN = re.compile(r'[\w \-/@#%&=~:;,<>!"\']+', re.A)     # a term that means just what it says, which is looked for much faster


def listed(variable=VARIABLE):
    """The terms of every file that the variable names. ValueError when a file cannot be used. It gives neither the file's
    name nor its text, as both can hold what is private."""
    out = []
    for n, path in enumerate(filter(None, os.environ.get(variable, '').split(os.pathsep)), 1):
        try:
            with open(path, 'rb') as f:
                data = tomllib.load(f)
        except OSError as e:
            raise ValueError('file %d that %s names cannot be read: %s' % (n, variable, e.strerror)) from None
        except ValueError:
            raise ValueError('file %d that %s names is not TOML' % (n, variable)) from None
        terms = data.get('terms')
        if set(data) != {'terms'} or not isinstance(terms, list) or not all(isinstance(t, str) for t in terms):
            raise ValueError('file %d that %s names must hold one list of strings, `terms`' % (n, variable))
        out += terms
    return out


def checks(s):
    terms = [*s['terms'], *listed()]
    patterns = []
    for n, term in enumerate(terms, 1):
        try:
            patterns.append((n, re.compile(term, re.I), term.lower() if PLAIN.fullmatch(term) else ''))
        except re.error as e:           # its message can quote the term
            raise ValueError('term %d is not a regular expression, from its sign %d on' % (n, (e.pos or 0) + 1)) from None
        if patterns[-1][1].search(''):
            raise ValueError('term %d matches an empty text, so it would match everything' % n)

    def hits(text):
        low = text.lower() if text.isascii() else None  # beyond ASCII, equal but for the case is not the same as equal in lower case
        for n, p, plain in patterns:
            m = p.search(text) if low is None or plain in low else None
            if m:
                yield '"%s"' % m.group(0) if s['show'] else 'number %d' % n

    def shown(name):
        return name if s['show'] or not any(hits(name)) else 'a file whose name holds a listed term'

    def look(i):
        if s['required'] and not patterns:
            raise LookupError('no terms are configured (set %s)' % VARIABLE)
        # a deleted file has no text and is not in the tree: its name is on the way out
        names = [p.name for p in i.parts if p.kind == 'file' and p.before is None and (p.text or p.name in i.tree)] + list(i.unread)
        for name in names:
            for hit in hits(name):
                yield Finding('disclosure.terms', shown(name), 'a listed term is in the name: %s' % hit, 'rename the file')
        for p in i.parts:
            old = set((p.before or '').splitlines())
            for n, line in enumerate(p.text.splitlines(), 1):
                for hit in hits(line) if line not in old else ():
                    yield Finding('disclosure.terms', shown(p.name), 'a listed term is here: %s' % hit,
                                  'say it in words that point at nothing private', n)

    return [Check('disclosure.terms', look, frozenset({'change', 'message'}), ENFORCE)]


HERON = {'terms': ['blue[- ]heron']}
FIXTURES = [
    Fixture('disclosure.terms', True, Input('change', (Part('menu.md', 'Soup\nfor Blue Heron\n'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('blue-heron/menu.md', 'Soup\n'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('commit 1a2b3c4d5', 'Add the blue heron soup', 'commit'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('branch', 'blue-heron-menu', 'branch'),)), HERON),
    Fixture('disclosure.terms', True, Input('message', (Part('reply', 'It is for blue heron.', 'message'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (), unread=('blue-heron.png',)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('menu.md', 'Blue Heron\nBread\n', before='Blue Heron\n'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('blue-heron.md', 'Soup\n', before='Bread\n'),)), HERON),
    Fixture('disclosure.terms', False, Input('message', (Part('blue-heron.txt', 'Soup.', 'message'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('menu.md', 'A heron, in blue\n'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('blue-heron.png', ''),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('blue-heron.md', ''),), tree=frozenset(['blue-heron.md'])), HERON),
]

pack = Pack('disclosure', (1, 0), checks, {
    'terms': [],                        # terms that may be seen in the configuration itself; private ones go in the file
    'required': True,                   # with no terms at all the check says it could not look, rather than passing
    'show': False,                      # write the matched text in a finding
}, FIXTURES)
