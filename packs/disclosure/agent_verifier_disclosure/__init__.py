r"""The pack `disclosure`: terms that a team keeps to itself stay out of what it publishes.

  disclosure.terms    no term is in a file, its name, a message of a commit or a tag, what else they say, the name of a branch or
                      a tag, a text about to be sent, or what an agent gives to a tool
  disclosure.keys     the same places hold no key, token or password of the usual services (keys.py has a row for each)
  disclosure.people   each commit and tag is made under an allowed name and address, and in an allowed time zone; it exists only
                      where a list says which

The pack ships with no terms. They come from lists: text files outside the repository, named by the environment variable
AGENT_VERIFIER_DISCLOSURE (several are separated like the entries of PATH), with one term on each line. The setting `terms`
is a list too, for terms that anybody may see:

    # a comment, on a line of its own
    Blue Heron                          in any spelling (terms.py), but not as a part of a longer word
    re:\bhx-\d+                          a regular expression
    zone:+0000                          commits carry only the time zones that are named so
    author:.* <.*@kitchen\.example>      and only such authors and committers
    private:kitchen/recipes             a repository for which this list does not hold; git.example/kitchen/recipes, only there

Each text is also read with what is encoded in it (reading.py), and a push with what is in its archives. A push with a file that
nobody could read is refused until somebody has looked at it, and `seen` names it.

A public log would publish what the check protects, so a finding gives the place of the term in the list and not its text, unless
`show` is set. A term that was there before the change is left to a run over everything (`--all`, `--history`)."""
import os
import re
from dataclasses import replace

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part, ToolCall
from agent_verifier.match import idle, matches

from .keys import keys
from .terms import even, hits, read, read_as

VARIABLE = 'AGENT_VERIFIER_DISCLOSURE'
TERMS, KEYS = 'disclosure.terms', 'disclosure.keys'
SOME = 'a place whose name holds a listed term or a key'
SAY = 'say it in words that point at nothing private'
UNSEEN = ('nobody could look for listed terms in all of it: it is a picture or other data, very large, in Git LFS, in an unknown encoding, '
          'or a tag that leads to no commit')
SEALED = 'it holds a picture, an archive or other data as text, and nobody could look for listed terms in that'
LOOK = 'look at it yourself, and name it under settings.seen'
REVOKE = 'take it out, and have it revoked where it was made, as somebody may have seen it already'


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


class Before:
    """The text that a part had before, and whether it held some whole lines already, next to each other."""

    def __init__(self, text):
        self.text, self.lines, self.sets = text, [], {}

    def has(self, lines):
        size, self.lines = len(lines), self.lines or even(self.text).split('\n')
        if size not in self.sets:
            self.sets[size] = {'\n'.join(self.lines[n:n + size]) for n in range(len(self.lines) - size + 1)}
        return '\n'.join(lines) in self.sets[size]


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

    def found(rule, name, why, fix, line=0, after=''):
        """A finding at a part of this name, which nothing may print when it holds a term or a key itself."""
        read = read_as(even(name))
        hidden = name if any(hits(read, () if s['show'] else lists)) or any(keys(read, s['samples'])) else ''
        return Finding(rule, (SOME if hidden else name) + after, why, fix, line, hides=hidden)

    def look(i):
        """(rule, finding) for what the two checks find in what goes out, but not in lines that were there before."""
        here, last = [x for x in lists if x.terms and x.holds(i.to)], i.surface == 'commits'
        if last and here:
            clean = {(p.name, p.commit) for p in i.parts if p.kind == 'file'}       # some text comes as more than one reading
            for name in dict.fromkeys([*i.unread, *(p.name for p in i.parts if p.kind == 'data' and (p.name, p.commit) not in clean)]):
                if not matches(name, s['seen']):
                    yield found(TERMS, name, UNSEEN, LOOK)

        def places(read):
            for first, stop, which, words in hits(read, here):
                yield TERMS, first, stop, 'a listed term is %s: ' + ('"%s"' % words.replace('%', '%%') if s['show'] else which)
            for first, stop, what in keys(read, s['samples']):
                yield KEYS, first, stop, 'what looks like a key is %s: ' + what

        for name, commit, rename in names(i):
            for rule, _, _, why in places(read_as(even(name))):
                yield found(rule, name, why % 'in the name', REVOKE if rule == KEYS else rename, 0, within(commit))
        for p in (p for p in i.parts if p.kind != 'output'):            # what a tool gives comes in, and does not go out
            text, before = even(p.text), Before(p.before or '')
            read, lines, after = read_as(text, p.kind == 'data'), text.split('\n'), within(p.commit) if p.kind in ('file', 'data') else ''
            for rule, first, stop, why in places(read):
                if not before.has(lines[first - 1:stop]):
                    f = found(rule, p.name, why % PLACES.get(p.kind, 'here'), REVOKE if rule == KEYS else SAY, first, after)
                    yield replace(f, hides=p.text) if p.kind == 'branch' and not s['show'] else f       # another check can name it
            if last and here and not matches(p.name, s['seen']):
                yield from [found(TERMS, p.name, SEALED, LOOK, first, after) for r in read for first, stop in r.sealed if not before.has(lines[first - 1:stop])][:1]

    done = [(None, [])]

    def of(rule):
        """The check of a rule. Both rules read each text in the same way, so that is done once."""
        def run(i):
            if rule == TERMS and s['required'] and not any(x.terms for x in private):
                raise LookupError('there is no list of private terms: name one in %s' % VARIABLE)
            if done[0][0] is not i:
                done[0] = (i, list(look(i)))
            return [f for f in done[0][1] if f.rule == rule]
        return Check(rule, run, frozenset({'change', 'message', 'tool', 'commits'}), ENFORCE, alone=True)

    def people(i):
        for x in (x for x in lists if x.holds(i.to)):
            for p in (p for p in i.parts if p.kind == 'person'):
                who, zone = p.text.rsplit(' ', 1) if re.search(r' [+-]\d+$', p.text) else (p.text, '')
                for what, wrong in (('a time zone', x.zones and zone not in x.zones),
                                    ('a name or an address', x.authors and not any(a.fullmatch(who) for a in x.authors))):
                    if wrong:
                        yield Finding('disclosure.people', p.name, 'it carries %s that %s does not allow' % (what, x.name),
                                      'make it again with what the list allows')

    made = [of(TERMS), of(KEYS)]
    if any(x.zones or x.authors for x in lists):
        made.append(Check('disclosure.people', people, frozenset({'commits'}), ENFORCE, alone=True))
    return made


HERON = {'terms': ['Blue Heron', 're:\\bhx-\\d+', 'zone:+0000', 'author:.* <.*@kitchen\\.example>', 'private:kitchen/recipes'], 'required': False}


def _said(*parts):
    return Input('message', tuple(Part('reply', text, 'message') for text in parts))


# other ways to write Blue Heron: in other letters or signs, taken apart, as a program, a page or an address has it, and packed
WAYS = ['Bl\u200bue Heron', 'Bl\xadue Heron', 'Blue\xa0Heron', '\u0412lue H\u0435r\u043en', '\uff22\uff4c\uff55\uff45 \U0001d5db\U0001d5f2\U0001d5ff\U0001d5fc\U0001d5fb', 'Bl\xfce H\xe9ron',
        'BIue Her0n', 'getBlueHeronMenu', 'HTTPBlueHeron2', 'B l u e  H e r o n', 'b.l.u.e.h.e.r.o.n', 'Blue He-\n# ron', '"Blue He"\n  + "ron"',
        'Blue%20Heron', '%42%6Cue Heron', '%2542lue Heron', 'Bl&#117;e&nbsp;H&eacute;ron', '&#x42;lue Heron', 'Blue <b>Heron</b>', 'Blue=20Heron', 'Blue He=\nron',
        '"Blue\\nHeron"', '\\x42lue Heron', '\\102lue Heron', '\\u0042lue Heron', '\\u{42}lue Heron', '\x1b[31mBlue\x1b[0m Heron',
        'Rm9yIEJsdWUgSGVyb24=', 'key_xRm9yIEJsdWUgSGVyb24', 'QgBsAHUAZQAgAEgAZQByAG8AbgA', 'Um05eUlFSnNkV1VnU0dWeWIyND0=', 'U291cCBhbmQgYnJlYWQgZm9yIEJsdWUg\n  SGVyb24=',
        '426c7565204865726f6e', '42 6c 75 65 20 48 65 72 6f 6e', '0x42, 0x6c, 0x75, 0x65, 0x20, 0x48, 0x65, 0x72, 0x6f, 0x6e',
        'H4sIAAAAAAAC/wvOLy1QSMsvUnDKKU1V8Egtys8DAPHPg4MTAAAA', 'eJwLzi8tUEjLL1JwyilNVfBILcrPAwBDxwbT',
        '<a href="files/Blue%20Heron.pdf">', '<img alt="Blue&nbsp;H&eacute;ron">', '<img src="data:text/plain;base64,Rm9yIEJsdWUgSGVyb24=">',
        'for(;i<n;){u="Blue%20Heron";if(x>2)y()}', '<td>soup</td><td>blue <b>heron</b></td><td>ready</td>', '<si><r><t>blue </t></r><r><t>heron</t></r></si><si><t>is</t></si>',
        '\u3053\u308c\u306fBlue Heron\u3067\u3059', 'Blue\\s+Heron', 'Blue \\emph{Heron}', '{\\rtf1 Blue {\\b Heron}}', '[66, 108, 117, 101, 32, 72, 101, 114, 111, 110]',
        'VW0wNWVVbEZTbk5rVjFWblUwZFdlV0l5TkQwPQ==', 'UzV2Tk7NyVE1MihLzClNVTV2UTUycgKxjAw8Uovy84BcVSM3VWNXAA==',
        'H4sIAAAAAAAC/+3IsQnAIBAAwFV+Fqusofhd0KC4fyA7pLvuuD3PE3X0aCtr/7SVUkoppZRSSimllFJKKaWUUkr9X+U+GVeuOV55v01buh0AAA==', '[(Blue He) -20 (ron)] TJ']
PICTURE = '<image href="data:image/png;base64,iVBORw0KGgo%s"/>' % ('AAECAwQF' * 30)
KEY = 'gh' + 'p_' + 'a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8'                   # in two parts, or it would be taken for a real one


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
    *[Fixture('disclosure.terms', True, _said(text), {'terms': ['Blue Heron'], 'required': False}) for text in WAYS],
    *[Fixture('disclosure.terms', found, _said(text), {'terms': ['Wren', 'Osprey', 'Gr\xfcne \xc4pfel', '\u9752\u9dfa', '\u0447\u0430\u0439\u043a\u0430'], 'required': False}) for text, found in (
        ('w-r-e-n', True), ('RsO8ciBHcsO8bmUgw4RwZmVs', True), ('U291cCBhbmQgYnJlYWQgZm9yIHRoZSBP\n  c3ByZXk=', True), ('Wr-\n  en', True), ('"Wr" "en"', True), ('getOspreyId', True), ('gr%C3%BCne+%C3%84pfel', True), ('grune apfel', True), ('\u6211\u7684\u9752\u9dfa\u8a08', True),
        ('w, r\ne n', False), ('he saw\nrent', False), ('getWrenId', False), ('wrench', False), ('Ospreys', False),
        ('<w:t>Osp</w:t></w:r><w:r><w:t>rey</w:t></w:r></w:p><w:p><w:r><w:t>is</w:t>', True), ('\u6211\u4eec\u7684Osprey\u9879\u76ee', True), ('Osprey\ub294', True),
        ('"\\bosprey\\b"', True), ('"\\bWren\\b"', True), ('U291cMKgYW5kIEdyw7xuZSDDhHBmZWw=', True), ('77u/R3LDvG5lIMOEcGZlbA==', True),
        ('RwByAPwAbgBlACAAxABwAGYAZQBsAA==', True), ('6Z2S6be644Gu6KiI55S7', True), ('0KHRg9C/INC4INCn0LDQudC60LA=', True), ('Gruene Aepfel', True),
        ('gruene-aepfel.txt', True), ('Gr\\\'fcne \\\'c4pfel', True), ('\x1b$B@D:m\x1b(B', True), ('=?ISO-2022-JP?B?GyRCQEQ6bRsoQg==?=', True), ('<b>Wr</b>en', True),
        ('user: T3NwcmV5\nnext: 1', True), ('user: V3Jlbg==\nnext: 1', True), ('YSBHcsO8bmUgw4RwZmVs\nbmV4dCBvbmUgaXMgdGhpcw==', True), ('YSBHcsO8bmUgw4RwZmVsIGI=\nnext: 1', True),
        ('soup/bread/R3LDvG5lIMOEcGZlbCBhbmQgc291cCBhbmQgYnJlYWQ', True), ('{0x4f, 0x73,\n      0x70, 0x72,\n      0x65, 0x79}', True), ('4F+73+70+72+65+79', True), ('"Os=\\nprey"', True),
        ('Os=3D\nprey', True), ('U291cCBhbmQgYnJlYWQsIGYgT3Nw\ncmV5', True), ('//4nBDAEOQQ6BDAEIAAxAA==', True), ('RwByAPwAbgBlACAAxABwAGYAZQBsAHg=', True), ('id4f7370726579', True), ('ida4f7370726579.', True), ('YSBHcsO8bmUgw4RwZmVsIGI=\nbread/and/soup/and/salt/too', True),
        ('soup\\tWren', True), ('Wr\\-en', True), ('<w:t>Osp</w:t></w:r><w:proofErr w:type="spellEnd"/><w:r><w:t>rey</w:t>', True), ('"\\\\u004fsprey"', True), ('T3MtCnByZXkgc291cA==', True),
        ('<p>Wr</p>en', False), ('Gruen Apfel', False), ('\u6211\u4eecOspreys', False))],
    # in the words of a list, too, only the letters count
    *[Fixture('disclosure.terms', found, _said(text), {'terms': [term], 'required': False}) for term, text, found in (
        ('blue-heron', 'BlueHeron', True), ('kitchen.example', 'kitchen_example', True), ('Dr. Wren', 'Dr Wren', True), ('Dr Wren', 'Dr. Wren', True), ('"Blue Tit"', 'blue tit', True),
        ('"Jay"', 'the jay', True), ('Blue Corp. Heron', 'Blue Corp. Heron', True),
        ('- Blue Tit', 'blue tit', True), ('Blue Tit,', 'blue tit', True), ('BlueTit', 'blue tit', True), ("O'Heron", 'oheron', True), ('Heron, Inc.', 'Heron Inc', True), ('.env', 'an env', False),
        ('@general', '@General', True), ('@general', 'in general', False), ('Blue Heron', 'The plates are blue. Heron is off.', False), ('Blue Heron', 'blue%sheron' % ('\n' * 70), False),
        ('C++', 'a C', False), ('C++', 'c++', True), ('Blue Heron', 'Blue (Heron)', True), ('Blue Heron', '"Blue!" heron', False), ('\u201cBlue Tit\u201d', 'blue tit', True))],
    # what nobody can look into: a picture in a page or an archive in a mail, but not a dot, nor what was there before
    *[Fixture('disclosure.terms', found, _commits(Part('a.svg', text, before=before)), {**HERON, 'seen': seen}) for text, before, seen, found in (
        (PICTURE, None, [], True), (PICTURE, None, ['a.svg'], False), ('x\n' + PICTURE, PICTURE, [], False), (PICTURE[:99] + '"/>', None, [], False), ('UEsDB' + 'BQAAAAI' * 30, None, [], True), ('lpeYmZqbnJ2en6Ch' * 20, None, [], False),
        ('except FileNotFoundError:', None, [], False), ('H4sI' + 'lpeYmZqbnJ2en6Ch' * 20, None, [], True))],
    Fixture('disclosure.terms', False, _said(PICTURE), HERON),
    *[Fixture('disclosure.keys', found, given, {'samples': ['sk_li' + 've_made0up1for2this3guide']}) for given, found in (
        (_said('token: %s' % KEY), True), (_said('postgres://cook:%s@git.example/menu' % 's0up4nd7bre8d'), True), (_said('sk_li' + 've_made0up1for2this3guide'), False),
        (_said('-----BEGIN PRIVATE' + ' KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQ'), True), (_said('gh' + 'p_' + 'x' * 36), False), (_said('"-----BEGIN PRIVATE' + ' KEY-----", "which starts a private key"'), False), (_said('a' + KEY), False),
        (_said('postgres://cook:$PASSWORD@git.example/menu', 'postgres://cook:postgres@localhost/menu'), False),
        (Input('change', (Part(KEY + '.md', 'x'),)), True), (Input('change', (Part('a.md', KEY, before='Soup\n' + KEY),)), False),
        (_commits(Part('commit 1', 'Add ' + KEY, 'commit')), True), (Input('tool', (Part('tool/input/text', KEY, 'input'),), tool=ToolCall('mail_send')), True))],
    *[Fixture('disclosure.people', found, _commits(Part('commit 1a2b3c4d5', who, 'person')), HERON) for who, found in (
        ('A Cook <cook@kitchen.example> +0000', False), ('A Cook <cook@kitchen.example> +0900', True), ('A Cook <cook@kitchen.example>', True),
        ('A Cook <cook@home.example> +0000', True))],
]

pack = Pack('disclosure', (1, 2), checks, {
    'terms': [],                        # terms that may be seen in the configuration itself; private ones go in a list
    'required': True,                   # without a list of private terms the check says it could not look, whatever `terms` holds
    'seen': [],                         # files that a push may send though nobody here can look at them, such as assets/**
    'show': False,                      # write the matched text in a finding
    'samples': [],                      # keys that are made up, such as one in a guide
}, FIXTURES)
