r"""The pack `disclosure`: terms that a team keeps to itself stay out of what it publishes.

  disclosure.terms    no term is in a file, its name, a message of a commit or a tag, what else they say, the name of a branch or
                      a tag, a text about to be sent, or what an agent gives to a tool
  disclosure.people   each commit and tag is made under an allowed name and address, and in an allowed time zone; it exists only
                      where a list says which

The pack ships with no terms. They come from lists: text files outside the repository, named by the environment variable
AGENT_VERIFIER_DISCLOSURE (several are separated like the entries of PATH), with one term on each line. The setting `terms`
is a list too, for terms that anybody may see:

    # a comment, on a line of its own
    Blue Heron                          also blue-heron and BlueHeron, but not a part of a longer word
    re:\bhx-\d+                          a regular expression
    zone:+0000                          commits carry only the time zones that are named so
    author:.* <.*@kitchen\.example>      and only such authors and committers
    private:kitchen/recipes             a repository for which this list does not hold; git.example/kitchen/recipes, only there

Capitals never matter. A public log would publish what the check protects, so a finding gives the place of the term in the
list and not its text, unless `show` is set. A term that was there before the change is left to a run over everything
(`--all`, `--history`)."""
import os
import re
import unicodedata
from dataclasses import dataclass, field, replace

from agent_verifier import ENFORCE, WARN, Check, Finding, Fixture, Input, Pack, Part, ToolCall
from agent_verifier.match import idle, matches

VARIABLE = 'AGENT_VERIFIER_DISCLOSURE'
PLAIN = re.compile(r'[\w \-/@#%&=~:;,<>!"\']+', re.A)     # a pattern that means just what it says, which is looked for much faster
SOME = 'a place whose name holds a listed term'
SAY = 'say it in words that point at nothing private'
LOOK = 'look at it yourself, and name it under settings.seen'


@dataclass
class List:
    """What one list asks: its terms as (which, pattern, what any text with the term holds in lower case), and the rest."""
    name: str
    terms: list = field(default_factory=list)
    zones: list = field(default_factory=list)
    authors: list = field(default_factory=list)
    homes: list = field(default_factory=list)

    def add(self, which, pattern, needs=()):
        try:
            made = re.compile(pattern, re.I | re.M)
        except re.error as e:           # its message can quote the term
            raise ValueError('%s is not a regular expression, from its sign %d on' % (which, (e.pos or 0) + 1)) from None
        if made.search(''):
            raise ValueError('%s matches an empty text, so it would match everything' % which)
        self.terms.append((which, made, needs or ((pattern.lower(),) if PLAIN.fullmatch(pattern) else ())))

    def holds(self, to):
        """Whether the list holds for a push to this address: not where it names it as private, with the host or without."""
        parts = address(to)
        return not any(home == parts or home == parts[1:] and '.' not in home[0] for home in self.homes)


def address(url):
    """The parts of a repository's address, the same for https://me@git.example/a/b.git and git@git.example:a/b."""
    return [p for p in re.split(r'[/:]+', re.sub(r'^(\w+://)?([^/@]*@)?|(\.git)?/*$', '', url.strip().lower())) if p]


def read(name, lines):
    """The list of these lines. ValueError when one cannot be used. It names the line and does not give its text."""
    out = List(name)
    for n, line in enumerate(lines, 1):
        line, which = unicodedata.normalize('NFC', line.strip()), '%s, line %d' % (name, n)
        if not line or line.startswith('#'):
            continue
        if re.match(r'\w+\s*=\s*\[', line):          # it would be a term that is never found
            raise ValueError('%s is TOML, and a list is a plain text with one term on each line' % which)
        word, colon, rest = line.partition(':')
        if not colon or word.lower() not in ('re', 'zone', 'author', 'private'):
            word, rest = '', line
        word, rest = word.lower(), rest.strip()
        if not rest:
            raise ValueError('%s is empty after %s:' % (which, word))
        if re.search(r'\s#', rest):     # it would become a part of the term, which then is never found
            raise ValueError('%s has a comment at its end: give that a line of its own, and write [#] in a pattern' % which)
        if word == 'zone':
            out.zones.append(rest)
        elif word == 'author':
            try:
                out.authors.append(re.compile(rest, re.I))
            except re.error:
                raise ValueError('%s is not a regular expression' % which) from None
        elif word == 'private':
            out.homes.append(address(rest))
            if len(out.homes[-1]) < 2:
                raise ValueError('%s needs an owner and a name, such as kitchen/recipes' % which)
        elif word == 're':
            out.add(which, rest)
        else:
            # each word at its first place after the one before it, for good: a long run of signs is then read only once
            first, *more = map(re.escape, rest.split())
            pattern = '(?<![^\\W_])' * rest[0].isalnum() + first + ''.join('(?>[\\W_]*?%s)' % word for word in more) + '(?![^\\W_])' * rest[-1].isalnum()
            out.add(which, pattern, tuple(rest.lower().split()))
    if lines and not (out.terms or out.zones or out.authors):
        raise ValueError('%s asks for nothing' % name)
    return out


def listed(variable=VARIABLE):
    """The list of every file that the variable names. ValueError when a file cannot be used. It gives neither the file's name nor
    its text, as both can hold what is private."""
    out = []
    for n, path in enumerate(filter(None, os.environ.get(variable, '').split(os.pathsep)), 1):
        name = 'list %d' % n
        if path.lower().endswith(('.toml', '.json', '.yaml', '.yml')):      # its lines would be taken for terms, and none be found
            raise ValueError('%s of %s must be a plain text with one term on each line' % (name, variable))
        try:
            with open(path, encoding='utf-8-sig', newline='') as f:
                out.append(read(name, re.split('\r\n|\r|\n', f.read())))
        except OSError as e:
            raise ValueError('%s of %s cannot be read: %s' % (name, variable, e.strerror)) from None
        except UnicodeDecodeError:
            raise ValueError('%s of %s is not in UTF-8' % (name, variable)) from None
    return out


def even(text):
    """The text in one form, whatever editor wrote it: no mark at the start, plain line ends, and each letter as one sign."""
    return unicodedata.normalize('NFC', re.sub('\r\n?', '\n', text.removeprefix('\ufeff')))


def hits(text, lists):
    """(line, which term, its text, the whole line or lines) for each place in an even text where a term is; once for a line."""
    # a pattern takes these for an i and an s, and `lower` does not
    low = text.replace('\u0130', 'i').replace('\u0131', 'i').replace('\u017f', 's').lower()
    for which, pattern, needs in (term for x in lists for term in x.terms):
        if not all(x in low for x in needs if x.isascii()):
            continue
        line, at, done = 1, 0, -1
        for m in pattern.finditer(text):
            if m.end() <= done:                         # the same line again
                continue
            first, last = text.rfind('\n', 0, m.start()) + 1, text.find('\n', m.end())
            last = last if last >= 0 else len(text)
            line, at, done = line + text.count('\n', at, first), first, -1 if '\n' in m.group(0) else last
            yield line, which, m.group(0), text[first:last]


class Before:
    """The text that a part had before, and whether it held some whole lines already, next to each other."""

    def __init__(self, text):
        self.lines, self.sets = even(text).split('\n'), {}

    def has(self, lines):
        size = lines.count('\n') + 1
        if size not in self.sets:
            self.sets[size] = {'\n'.join(self.lines[n:n + size]) for n in range(len(self.lines) - size + 1)}
        return lines in self.sets[size]


def names(i):
    """(name, commit, what to do) for each name in an input that goes out with it, and is no text of its own."""
    # a deleted file has no text and is not in the tree: its name is on the way out
    files = [(p.name, p.commit) for p in i.parts if p.kind in ('file', 'data') and p.before is None and (p.text or p.name in i.tree)]
    yield from ((name, commit, 'rename the file') for name, commit in dict.fromkeys([*files, *((name, '') for name in i.unread)]))
    yield from ((p.name, '', SAY) for p in i.parts if p.kind == 'input')        # it holds the keys that lead to the text


def within(commit):
    return ' in commit %s' % commit[:9] if commit else ''


PLACES = {'branch': 'in the name', 'person': 'in who made it', 'header': 'in its header'}    # of a part that is no text of its own


def checks(s):
    if idle(s['seen']):
        raise ValueError('seen: %s matches no file' % ', '.join(idle(s['seen'])))
    private = listed()
    lists = [read('settings.terms', s['terms']), *private]

    def told(which, words):
        return '"%s"' % words if s['show'] else which

    def found(name, why, fix, line=0, after=''):
        """A finding at a part of this name, which nothing may print when it holds a term itself."""
        hidden = '' if s['show'] or not any(hits(even(name), lists)) else name
        return Finding('disclosure.terms', (SOME if hidden else name) + after, why, fix, line, hides=hidden)

    def terms(i):
        if s['required'] and not any(x.terms for x in private):
            raise LookupError('there is no list of private terms: name one in %s' % VARIABLE)
        here = [x for x in lists if x.terms and x.holds(i.to)]
        for name, commit, fix in names(i):
            for _, which, words, _ in hits(even(name), here):
                yield found(name, 'a listed term is in the name: %s' % told(which, words), fix, 0, within(commit))
        if i.surface == 'commits' and here:
            for name in (x for x in i.unread if not matches(x, s['seen'])):
                yield found(name, 'nobody looked for listed terms in it: it is very large, kept by Git LFS, in an unknown encoding, or a tag that leads to no commit', LOOK)
            clean = {(p.name, p.commit) for p in i.parts if p.kind == 'file'}       # some text comes as more than one reading
            for name in dict.fromkeys(p.name for p in i.parts if p.kind == 'data' and (p.name, p.commit) not in clean and not matches(p.name, s['seen'])):
                yield replace(found(name, 'it is no plain text, so a listed term in it can be missed', LOOK), level=WARN)
        for p in (p for p in i.parts if p.kind != 'output'):            # what a tool gives comes in, and does not go out
            for zero in ('', '\0') if '\0' in p.text else ('',):         # some write one beside each letter
                (text, old), before = (x.replace(zero, '') if zero else x for x in (p.text, p.before or '')), None
                for line, which, words, whole in hits(even(text), here):
                    before = before or Before(old)
                    if not before.has(whole):
                        f = found(p.name, 'a listed term is %s: %s' % (PLACES.get(p.kind, 'here'), told(which, words)),
                                  SAY, line, within(p.commit) if p.kind in ('file', 'data') else '')
                        yield replace(f, hides=p.text) if p.kind == 'branch' and not s['show'] else f       # another check can name it

    def people(i):
        for x in (x for x in lists if x.holds(i.to)):
            for p in (p for p in i.parts if p.kind == 'person'):
                who, zone = p.text.rsplit(' ', 1) if re.search(r' [+-]\d+$', p.text) else (p.text, '')
                for what, wrong in (('a time zone', x.zones and zone not in x.zones),
                                    ('a name or an address', x.authors and not any(a.fullmatch(who) for a in x.authors))):
                    if wrong:
                        yield Finding('disclosure.people', p.name, 'it carries %s that %s does not allow' % (what, x.name),
                                      'make it again with what the list allows')

    made = [Check('disclosure.terms', terms, frozenset({'change', 'message', 'tool', 'commits'}), ENFORCE, alone=True)]
    if any(x.zones or x.authors for x in lists):
        made.append(Check('disclosure.people', people, frozenset({'commits'}), ENFORCE, alone=True))
    return made


HERON = {'terms': ['Blue Heron', 're:\\bhx-\\d+', 'zone:+0000', 'author:.* <.*@kitchen\\.example>', 'private:kitchen/recipes'], 'required': False}


def _commits(*parts, to='https://git.example/kitchen/menus', **more):
    return Input('commits', parts, to=to, **more)


FIXTURES = [
    *[Fixture('disclosure.terms', True, Input('message', (Part('reply', text, 'message'),)), HERON) for text in (
        'It is for blue heron.', 'BLUE\nheron', '# blue\n# heron', 'blue_heron.py', 'BlueHeron()', 'as in HX-12')],
    *[Fixture('disclosure.terms', False, Input('message', (Part('reply', text, 'message'),)), HERON) for text in (
        'Blue herons.', 'trueblue heron', 'A heron, in blue', 'hx-')],
    Fixture('disclosure.terms', True, Input('change', (Part('menu.md', 'Soup\nfor Blue Heron\n'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('blue-heron/menu.md', 'Soup\n'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('commit 1a2b3c4d5', 'Add the blue heron soup', 'commit'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('branch', 'blue-heron-menu', 'branch'),)), HERON),
    Fixture('disclosure.terms', True, Input('change', (), unread=('blue-heron.png',)), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('blue-heron.md', ''),), tree=frozenset(['blue-heron.md'])), HERON),
    Fixture('disclosure.terms', True, Input('change', (Part('menu.md', 'Blue\nheron\n', before='Blue\nBread\n'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('menu.md', 'Blue Heron\nBread\n', before='Blue Heron\n'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('menu.md', 'Bread\nBlue\nheron', before='Blue\nheron'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('blue-heron.md', 'Soup\n', before='Bread\n'),)), HERON),
    Fixture('disclosure.terms', False, Input('message', (Part('blue-heron.txt', 'Soup.', 'message'),)), HERON),
    Fixture('disclosure.terms', False, Input('change', (Part('blue-heron.png', ''),)), HERON),
    *[Fixture('disclosure.terms', True, _commits(part), HERON) for part in (
        Part('menu.md', 'Blue Heron', commit='1a2b3c4d5e'), Part('commit 1a2b3c4d5', 'Blue Heron <cook@kitchen.example> +0000', 'person'),
        Part('tag 1a2b3c4d5', 'tag blue-heron', 'header'))],
    *[Fixture('disclosure.terms', found, _commits(Part('a.bin', text, 'data')), {**HERON, 'seen': ['a.bin']}) for text, found in (
        ('x\0blue heron', True), ('b\0l\0u\0e\0 \0h\0e\0r\0o\0n\0', True), ('x\0', False))],
    Fixture('disclosure.terms', True, _commits(Part('a.bin', 'x\0', 'data')), HERON),
    Fixture('disclosure.terms', False, _commits(Part('a.txt', 'x'), Part('a.txt', 'x\0', 'data')), HERON),
    *[Fixture('disclosure.terms', found, Input('tool', (Part(name, text, kind),), tool=ToolCall('mail_send')), HERON) for name, text, kind, found in (
        ('tool/input/text', 'For Blue Heron', 'input', True), ('tool/input/files/blue-heron.md', 'x', 'input', True),
        ('tool/output', 'For Blue Heron', 'output', False))],
    Fixture('disclosure.terms', True, _commits(unread=('film.mp4',)), HERON),
    Fixture('disclosure.terms', False, _commits(unread=('film.mp4',)), {**HERON, 'seen': ['*.mp4']}),
    *[Fixture('disclosure.people', found, _commits(Part('commit 1a2b3c4d5', who, 'person')), HERON) for who, found in (
        ('A Cook <cook@kitchen.example> +0000', False), ('A Cook <cook@kitchen.example> +0900', True), ('A Cook <cook@kitchen.example>', True),
        ('A Cook <cook@home.example> +0000', True))],
]

pack = Pack('disclosure', (1, 2), checks, {
    'terms': [],                        # terms that may be seen in the configuration itself; private ones go in a list
    'required': True,                   # without a list of private terms the check says it could not look, whatever `terms` holds
    'seen': [],                         # files that a push may send though nobody here can look at them, such as assets/**
    'show': False,                      # write the matched text in a finding
}, FIXTURES)
