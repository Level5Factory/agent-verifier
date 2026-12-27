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
    owner:kitchen                       each repository of this owner, also one that is newer than the list,
    public:kitchen/menu                 but not this one

Each text is also read with what is encoded in it (reading.py), and a push with what is in its archives. A push with a file that
nobody could read is refused until somebody has looked at it, and `seen` names it. Both of the first two checks find that, under
the name disclosure.unread, so it is also there where only one of them runs.

A public log would publish what the check protects, so a finding gives the place of the term in the list and not its text, unless
`show` is set. A term that was there before the change is left to a run over everything (`--all`, `--history`)."""
import json
import os
import re
from binascii import b2a_base64
from dataclasses import replace
from functools import cached_property

from agent_verifier import ENFORCE, WARN, Check, Finding, Fixture, Input, Pack, Part, ToolCall
from agent_verifier.match import idle, matches

from .keys import keys
from .reading import APART
from .terms import Pattern, elsewhere, even, hits, plain, read, read_as

VARIABLE = 'AGENT_VERIFIER_DISCLOSURE'
TERMS, KEYS, UNREAD = 'disclosure.terms', 'disclosure.keys', 'disclosure.unread'
SOME = 'a place whose name holds a listed term or a key'
SAY = 'say it in words that point at nothing private'
UNSEEN = ('nobody could look for terms or keys in all of it: it is a picture or other data, very large, in Git LFS, in an unknown encoding, '
          'or a tag that leads to no commit')
SEALED = 'it holds a picture, an archive or other data as text, and nobody could look for terms or keys in that'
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
        self.text = text

    @cached_property
    def whole(self):
        return '\n%s\n' % even(self.text)

    @cached_property
    def lines(self):
        return frozenset(self.whole.split('\n'))

    def has(self, lines):
        return lines[0] in self.lines if len(lines) == 1 else bool(lines) and '\n%s\n' % '\n'.join(lines) in self.whole


def names(i):
    """(name, commit, what to do) for each name in an input that goes out with it, and is no text of its own."""
    # a deleted file has no text and is not in the tree: its name is on the way out. In a commit it also has a text from before, and
    # what comes there without a text can be a file in an archive, which no tree names
    files = [(p.name, p.commit) for p in i.parts if p.kind in ('file', 'data') and p.before is None and (p.text or p.commit or p.name in i.tree)]
    yield from ((name, commit, 'rename the file') for name, commit in dict.fromkeys([*files, *((name, '') for name in i.unread)]))
    yield from ((p.name, '', SAY) for p in i.parts if p.kind == 'input')


def within(commit):
    return ' in commit %s' % commit[:9] if commit else ''


def _few(text, piece, size):
    """(start, end) of every so many pieces of a text that follow each other."""
    at = [m.span() for m in re.finditer(piece, text)]
    return [(first, last) for (first, _), (_, last) in zip(at, at[size - 1:], strict=False)] or [(0, len(text))]


def _without(text, spans):
    out, end = '', 0
    for a, b in spans:
        out, end = out + (text[end:a] + '(hidden)' if a >= end else ''), max(b, end)
    return out + text[end:]


WORD = re.compile(r'[^\s"\'`,;()]+(?<![.:!?])')         # in what a check says


def _always(_):
    return True


def _never(_):
    return False


PLACES = {'branch': 'in the name', 'person': 'in who made it', 'header': 'in its header'}    # of a part that is no text of its own


def checks(s):
    if idle(s['seen']):
        raise ValueError('seen: %s matches no file' % ', '.join(idle(s['seen'])))
    private = listed()
    lists, samples = [read('settings.terms', s['terms']), *private], [x for text in s['samples'] for t in read_as(even(text)) for x in (t.text, t.one)]
    files = set()                                       # the names of files that these checks have met
    patterns = [] if s['show'] else [replace(x, terms=some) for x in lists if (some := [y for y in x.terms if isinstance(y, Pattern)])]

    def called(name):
        """The readings of a part's name. That of what a tool is given holds the keys that lead there, as a JSON Pointer writes them."""
        return read_as(even(name.replace('~1', '/').replace('~0', '~') if name.startswith('tool/') else name))

    def found(rule, name, why, fix, line=0, after='', holds=False):
        """A finding at a part of this name, which nothing may print when it holds a term or a key itself."""
        read, some = called(name), () if s['show'] else lists
        hidden = name if holds or any(hits(read, some, _never if name.startswith('tool/') else _always)) or any(elsewhere(name, some)) or any(keys(read, samples)) else ''
        return Finding(rule, (SOME if hidden else name) + after, why, fix, line, hides=hidden)

    def hide(texts):
        """The texts with a gap for each word, or each few of them, in which there is a listed term or a key."""
        out, names = list(texts), {n for n, x in enumerate(texts) if x in files}
        if patterns:                                    # one can ask for the start of a line, where the word stood in what was checked
            some = list(dict.fromkeys(word for x in out for word in WORD.findall(x)))
            bad = {some[n] for n in held(some, lists=patterns)}
            out = [WORD.sub(lambda m: '(hidden)' if m.group() in bad else m.group(), x) for x in out] if bad else out
        for piece, size in (r'[^\s/]+', 1), (r'\S+', 1), (r'\S+', 2), (r'\S+', 4):
            left = {n: _few(out[n], piece, size) for n in held(out, names)}
            if not left:
                return out
            some = list(dict.fromkeys(out[n][a:b] for n, spans in left.items() for a, b in spans))
            bad = {some[n] for n in held(some)}
            for n, spans in left.items():
                out[n] = _without(out[n], [(a, b) for a, b in spans if out[n][a:b] in bad])
        for n in held(out, names):
            out[n] = '(hidden)'
        return out

    def held(texts, names=(), lists=() if s['show'] else lists):
        """The number of each text that holds one. They are read at once, each on a line of its own. `names` has those that name a file."""
        read = read_as(('\n%s\n' % APART).join(re.sub(r'[\n\v]', ' ', even(x)).replace('~1', '/').replace('~0', '~') for x in texts))      # also a JSON Pointer
        return {n for first, last, *_ in (*hits(read, lists, lambda line: line // 2 in names), *keys(read, samples)) for n in range(first // 2, (last + 1) // 2)
                } | {n for n, x in enumerate(texts) if any(elsewhere(x, lists))}

    def look(i, told):
        """What the two checks find in what goes out, but not in lines that were there before. `told` gets the secrets in
        them, and the words that a pattern fits, which no other check may quote: it can fit them there alone, as at the start of a line."""
        here, last = [x for x in lists if x.terms and x.holds(i.to)], i.surface == 'commits'
        said = {p.name for p in i.parts if p.kind == 'commit'}          # a message that nobody could read is no file
        files.update(i.tree, (x for x in i.unread if x not in said), (p.name for p in i.parts if p.kind in ('file', 'data')))
        quoted = {x.which for some in patterns for x in some.terms}
        # a place that may hold every term has pictures that nobody has to look at
        level = WARN if not here and any(x.terms for x in lists) else None
        clean = {(p.name, p.commit) for p in i.parts if p.kind == 'file'}           # some text comes as more than one reading
        if last:
            for name in dict.fromkeys([*i.unread, *(p.name for p in i.parts if p.kind == 'data' and (p.name, p.commit) not in clean)]):
                if not matches(name, s['seen']):
                    yield replace(found(UNREAD, name, UNSEEN, LOOK), level=level)

        def places(read, path=_never):
            """(the rule, the first and the last line, why) for each place in the readings of a text, once."""
            secrets = [*keys(read, samples)]
            told.update(x[-1] for x in secrets)
            for first, stop, which, words in hits(read, here, path):
                told.update([words] * (which in quoted))
                shown = s['show'] and not any(a <= stop and first <= b for a, b, *_ in secrets)
                yield TERMS, first, stop, 'a listed term is %s: ' + ('"%s"' % words.replace('%', '%%') if shown else which)
            yield from dict.fromkeys((KEYS, first, stop, 'what looks like a key is %s: ' + what) for first, stop, what, _ in secrets)

        for name, commit, rename in names(i):
            for rule, _, _, why in places(called(name), _always if rename != SAY else _never):
                yield found(rule, name, why % 'in the name', REVOKE if rule == KEYS else rename, 0, within(commit))
            for _, which in elsewhere(name, here):
                yield found(TERMS, name, 'a listed term is in the name: ' + which, rename, 0, within(commit))
        cut, before = False, Before('')
        for p in (p for p in i.parts if p.kind != 'output'):            # what a tool gives comes in, and does not go out
            # all files in an archive have the same text from before
            text, before = even(p.text), before if (p.before or '') == before.text else Before(p.before or '')
            other = p.kind == 'data' and not ((p.name, p.commit) in clean and plain(text))
            read, lines, after = read_as(text, other), text.split('\n'), within(p.commit) if p.kind in ('file', 'data') else ''
            coded = ((TERMS, n, n, 'a listed term is %s, in another encoding: ' + which) for n, which in elsewhere(p.text, here, other)) if p.kind != 'file' else ()
            for rule, first, stop, why in (*places(read, _always if p.kind == 'branch' or p.kind == 'header' and p.name in files else _never), *coded):
                if before.has(lines[first - 1:stop]):
                    continue
                if p.kind == 'header' and p.name in files:              # the name of a file, as another encoding has it
                    yield found(rule, p.name, why % 'in the name', REVOKE if rule == KEYS else 'rename the file', 0, within(p.commit), rule == KEYS or not s['show'])
                    continue
                f = found(rule, p.name, why % PLACES.get(p.kind, 'here'), REVOKE if rule == KEYS else SAY, first, after)
                # another check can name it
                yield replace(f, hides=p.text) if p.kind == 'branch' and (rule == KEYS or not s['show']) else f
            if last and not matches(p.name, s['seen']):
                yield from [replace(found(UNREAD, p.name, SEALED, LOOK, first, after), level=level)
                            for r in read for first, stop in r.sealed if not before.has(lines[first - 1:stop])][:1]
            cut |= not last and any(t.cut for t in read)
        if cut:                                         # `seen` is about what a push sends
            raise ValueError('more is packed in a text than is read here')

    done = [(None, [], (), None)]

    def of(rule):
        """The check of a rule. Both rules read each text in the same way, so that is done once. What nobody could read is the same
        finding from both, which a run gives once, and `disclosure.terms` gives it only where it looks for something."""
        def run(i):
            if rule == TERMS and s['required'] and not any(x.terms for x in private):
                raise LookupError('there is no list of private terms: name one in %s' % VARIABLE)
            last = done[0]
            if last[0] is not i:
                have, told, broken = {}, set(), None    # each finding once: a file can be read in more than one way
                try:
                    for f in look(i, told):
                        have[f] = None
                except Exception as e:                  # what was found up to here holds, and both checks have to say that they broke
                    broken = e
                last = done[0] = i, have, tuple(sorted(told)), broken
            _, have, told, broken = last                # and not what another run may have put there
            looks = rule == KEYS or any(x.terms and x.holds(i.to) for x in lists)
            for f in have:
                if f.rule == rule:
                    yield replace(f, words=told)
                    told = ()                           # one that has them is enough
                elif f.rule == UNREAD and looks:
                    yield f
            if broken:
                raise broken
        return Check(rule, run, frozenset({'change', 'message', 'tool', 'commits'}), ENFORCE, alone=True, hide=hide)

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
        'H4sIAAAAAAAC/+3IsQnAIBAAwFV+Fqusofhd0KC4fyA7pLvuuD3PE3X0aCtr/7SVUkoppZRSSimllFJKKaWUUkr9X+U+GVeuOV55v01buh0AAA==', '[(Blue He) -20 (ron)] TJ',
        '"Blue"..\n  "Heron"', '"Blue" .. "Heron"', 'Heron, Blue']
# and Osprey, where it stands apart and a program, a page, a terminal, a log or a patch puts it together. With so few letters, it is not
# found with just any signs inside it
DIVIDED = [''.join(chr(0xe0000 + ord(x)) for x in 'Osprey'), 'Os\xad\nprey', 'Os\1prey', 'O\bOs\bsp\bpr\bre\bey\by', '_\bO_\bs_\bprey', '\\fBOs\\fRprey',
           '\\f(CBOs\\f[]prey', *['"Os"%s"prey"' % sign for sign in ('+', ' ++ ', ' . ', '.', ' .. ', ' & ', ' ^ ', ' * ', ' <> ', ' << ', ' & _\n  ', ' + `\n  ')],          # as many languages join two strings
           '\x1b]8;;https://git.example\x1b\\Os\x1b]8;;\x1b\\prey', '\x1b]8;;https://git.example\7Os\x1b]8;;\7prey', '\x1b(BOs\x1b(0prey', '"Os" || "prey"',
           'u8"Os" u8"prey"', '"\\"Os\\" + \\"prey\\""', '"(\\"Os\\"\\n \\"prey\\")"', '"the Os-\\nprey"', '"the Os-\\r\\n  prey"',
           'Os\ufffdprey', 'Os\ue000prey', 'Os\u0378prey', '\x1b)BOs\x1b)0prey', '\x1b*BOs\x1b+0prey', 'soup%ssoup' % ''.join(chr(0xe0000 + ord(x)) for x in 'Osprey'), 'Os\\\nprey',
           '=?UTF-8?Q?Os?=\n =?UTF-8?Q?prey?=', '[2026-12-22 10:00:00+01:00] Os-\n[2026-12-22 10:00:01+01:00] prey', '2026-12-22T10:00:00Z [WARNING] Os-\n2026-12-22T10:00:01Z ERROR: prey',
           'a.py:12:5:Os-\na.py:13:1:prey', '[the soup\nof Os](https://git.example)prey', '| The soup is for all of us, and for those who come later: Os\n| prey and the others',
           'rb"Os" rb"prey"', 'f"Os" f"prey"', '$"Os" + $"prey"', '[Os](https://git.example)prey', '[Os](https://git.example "Soup")prey', '[Os][1]prey', 'Os[^1]prey', 'Os**prey**', 'Os`prey`', 'Os~~prey~~',
           'a.py:12:Os-\na.py:13:prey', 'a.py:12:Os-\na.py-13-prey', 'cook-1  | Os-\ncook-1  | prey', '2026-12-22T10:00:00Z INFO Os-\n2026-12-22T10:00:01Z INFO prey', ' 12\tOs-\n 13\tprey',
           '12\u2192Os-\n13\u2192prey', '+Os-\n+prey', 'The soup is for all of us, and for those who come later: the Os\nprey and the others',
           'The soup is for all of us, and for those who come later: the Os\n prey and the others', '> The soup is for all of us, and for those who come later: Os\n> prey and the others',
           '00000000: 536f 7570 2066 6f72 2074 6865 204f 7370  Soup for the Osp\n00000010: 7265 79                                  rey\n',
           '00000000  53 6f 75 70 20 66 6f 72  20 74 68 65 20 4f 73 70  |Soup for the Osp|\n00000010  72 65 79                                          |rey|\n',
           '0000000 6f53 7075 6620 726f 7420 6568 4f20 7073\n0000020 6572 0079\n0000023\n', '0000000 53 6f 75 70 20 66 6f 72 20 74 68 65 20 4f 73 70\n0000020 72 65 79\n0000023\n',
           *['https://git.example/%s2yb8LV0lBYXAhLJ8B5P8oozII5H8pi_F1W00' % x for x in ('svg/', 'svg/~1', 'map/', 'plantuml/dsvg/')], 'GIT binary patch\nliteral 24\nfc$^E#NLBDJE+|T^RLCq=NXsu$NK{D9&(8(`X<!I+\n\n']
SPOT = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg=='
PICTURE = '<image href="data:image/png;base64,iVBORw0KGgo%s"/>' % ('AAECAwQF' * 30)
# how pictures, sounds, archives, documents, fonts and programs start, and how a page holds one of any other kind
STARTS = [bytes.fromhex(x) for x in '''89504e47 ffd8ff 47494638 524946460102030457454250 524946460102030457415645 524946460102030441564920 49492a00 4d4d002a 000001000100
    00000200100010 424d01020304000000003600 0000001c667479706176696600 0000000c4a584c20 0000000c6a502020 ff4fff51 384250530001 716f6966 44445320 762f3101 69636e73
    67696d7020786366 41542654464f524d d7cdc69a 504b0304 504b0506 377abcaf 52617221 425a683931415926 fd377a585a00 28b52ffd 04224d18 213c617263683e 4d53434600000000
    4c5a4950 5d00008000 1f9d90 78617221 edabeedb 25504446 d0cf11e0 53514c69746520666f726d6174 4f676753 49443304 664c6143 1a45dfa3 774f4646 774f4632 4f54544f
    000100000010 7f454c46 0061736d cafebabe 50415231'''.split()]
OTHER = bytes(range(128, 256))          # no text, and more than a dot
# in two parts, or they would be taken for real ones
KEY = 'gh' + 'p_' + 'a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8'
PASSED, SECRET, AZURE, HIDDEN = 's0up4nd7bre8d', 'k9Lm2Pq7Xw' * 4, 'q7Rt9Wx2' * 10 + 'a1B2c3', 'MIIEvQIBADANBgkqhkiG9w0BAQ'
OPEN = '-----BEGIN %sPRIVATE' + ' KEY-----\n'
LOCKED = 'Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-256-CBC,%s\n\n' % ('00FF' * 8)
FIRST = OPEN % 'OPENSSH ' + 'b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW\n%s\n-----END'       # each such key starts so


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
    *[Fixture('disclosure.terms', True, _said(text), {'terms': [term], 'required': False}) for term, ways in (('Blue Heron', WAYS), ('Osprey', DIVIDED)) for text in ways],
    *[Fixture('disclosure.terms', found, _said(text), {'terms': ['Wren', 'Osprey', 'Gr\xfcne \xc4pfel', '\u9752\u9dfa', '\u0447\u0430\u0439\u043a\u0430'], 'required': False}) for text, found in (
        ('w-r-e-n', True), ('RsO8ciBHcsO8bmUgw4RwZmVs', True), ('U291cCBhbmQgYnJlYWQgZm9yIHRoZSBP\n  c3ByZXk=', True), ('Wr-\n  en', True), ('"Wr" "en"', True), ('Wr**en**', True), ('getOspreyId', True), ('gr%C3%BCne+%C3%84pfel', True), ('grune apfel', True), ('\u6211\u7684\u9752\u9dfa\u8a08', True),
        ('w, r\ne n', False), ('he saw\nrent', False), ('getWrenId', True), ('src/theWren/k3YzQ81mXa', True), ('soup/wren12.md', True), ('aWrenId', False), ('MyWrenPlan', True), ('soup/IsWrenReady', True), ('kMyWrenPlan', False), ('wren1234', False), ('wrenId', True), ('kZWren4x9Q', False), ('wrench', False), ('Ospreys', False),
        ('<w:t>Osp</w:t></w:r><w:r><w:t>rey</w:t></w:r></w:p><w:p><w:r><w:t>is</w:t>', True), ('\u6211\u4eec\u7684Osprey\u9879\u76ee', True), ('Osprey\ub294', True),
        ('"\\bosprey\\b"', True), ('"\\bWren\\b"', True), ('U291cMKgYW5kIEdyw7xuZSDDhHBmZWw=', True), ('77u/R3LDvG5lIMOEcGZlbA==', True),
        ('RwByAPwAbgBlACAAxABwAGYAZQBsAA==', True), ('6Z2S6be644Gu6KiI55S7', True), ('0KHRg9C/INC4INCn0LDQudC60LA=', True), ('Gruene Aepfel', True),
        ('gruene-aepfel.txt', True), ('Gr\\\'fcne \\\'c4pfel', True), ('\x1b$B@D:m\x1b(B', True), ('=?ISO-2022-JP?B?GyRCQEQ6bRsoQg==?=', True), ('<b>Wr</b>en', True),
        ('user: T3NwcmV5\nnext: 1', True), ('user: V3Jlbg==\nnext: 1', True), ('YSBHcsO8bmUgw4RwZmVs\nbmV4dCBvbmUgaXMgdGhpcw==', True), ('YSBHcsO8bmUgw4RwZmVsIGI=\nnext: 1', True),
        ('soup/bread/R3LDvG5lIMOEcGZlbCBhbmQgc291cCBhbmQgYnJlYWQ', True), ('{0x4f, 0x73,\n      0x70, 0x72,\n      0x65, 0x79}', True), ('4F+73+70+72+65+79', True), ('"Os=\\nprey"', True),
        ('Os=3D\nprey', True), ('U291cCBhbmQgYnJlYWQsIGYgT3Nw\ncmV5', True), ('//4nBDAEOQQ6BDAEIAAxAA==', True), ('RwByAPwAbgBlACAAxABwAGYAZQBsAHg=', True), ('id4f7370726579', True), ('ida4f7370726579.', True), ('YSBHcsO8bmUgw4RwZmVsIGI=\nbread/and/soup/and/salt/too', True),
        ('soup\\tWren', True), ('Wr\\-en', True), ('<w:t>Osp</w:t></w:r><w:proofErr w:type="spellEnd"/><w:r><w:t>rey</w:t>', True), ('"\\\\u004fsprey"', True), ('T3MtCnByZXkgc291cA==', True),
        ('\u9752\u9dfa'.encode().decode('latin-1'), True), ('\u0447\u0430\u0439\u043a\u0430'.encode().decode('cp1252'), True),
        ('Gr\xc3\xbcne \xc3\x84pfel', True), ('Gr\xc3\xbcne \xc3\u201epfel', True), ('0sprey', True), ('05prey', True), ('0sprey1', False), ('x0sprey', False), 
        ('<p>Wr</p>en', False), ('Gruen Apfel', False), ('\u6211\u4eecOspreys', False),
        ('5772656e', True), ('0x5772656E', True), ('x5772656e', False), ('5772656e1', False), (json.dumps('soup' + DIVIDED[0]), True), ('Gr\xfcne |%s| \xc4pfel' % (' ' * 200), True))],
    # in the words of a list, too, only the letters count
    *[Fixture('disclosure.terms', found, _said(text), {'terms': [term], 'required': False}) for term, text, found in (
        ('blue-heron', 'BlueHeron', True), ('kitchen.example', 'kitchen_example', True), ('Dr. Wren', 'Dr Wren', True), ('Dr Wren', 'Dr. Wren', True), ('"Blue Tit"', 'blue tit', True),
        ('"Jay"', 'the jay', True), ('Blue Corp. Heron', 'Blue Corp. Heron', True),
        ('- Blue Tit', 'blue tit', True), ('Blue Tit,', 'blue tit', True), ('BlueTit', 'blue tit', True), ("O'Heron", 'oheron', True), ('Heron, Inc.', 'Heron Inc', True), ('.env', 'an env', False),
        ('@general', '@General', True), ('@general', 'in general', False), ('Blue Heron', 'The plates are blue. Heron is off.', False), ('Blue Heron', 'blue%sheron' % ('\n' * 70), False),
        ('Decade', 'd3cade', False), ('Heron Soup', 'soup, heron', True), ('Heron Soup', 'salty soup, herons', False),
        ('Heron Soup', 'soup; heron', False), ("Jay O'Wren-Tern", "O'Wren-Tern, Jay", True), ('Jay McWren', 'McWren, Jay', True), ('Shai', 'sha1', False), ('Lion', 'l10n', False), ('Porto', 'port0', False),
        ('Data IO', 'parse(data, 10)', False), ('Beef', '#beef12', False), ('Ina', 'It is legal to serve it in all places, but only in the kitchen in\na bowl', False), ('Asis', 'It is legal to serve it in all places, but only in the kitchen as\nis', False),
        ('XYZ', 'x*y*z', False), ('kitchen/recipes', '{"name": "recipes", "owner": "kitchen"}', True), ('kitchen/recipes', '--repo recipes --owner kitchen', True),
        ('kitchen/recipes', "gh api graphql -F owner='kitchen' -F name='recipes'", True), ('kitchen/recipes', 'export OWNER=kitchen\nexport REPO=recipes', True), ('kitchen/recipes', 'GITHUB_OWNER=kitchen\nGITHUB_REPO=recipes', True),
        *(('kitchen/recipes', text, True) for text in ('organisation: kitchen\nrepo: recipes', 'const owner = "kitchen";\nconst repo = "recipes";', 'set owner=kitchen\nset repo=recipes', '--base-owner kitchen --base-repo recipes',
                                                       'owner: kitchen\nproject: recipes', 'owner: kitchen\nrepository-name: recipes', 'repo_name: recipes\nowner: kitchen')),
        ('Blue Heron', 'Heron,  Blue', True), ('Jay A Wren', 'Wren, Jay  A', True), ('Heron', 'an address in the kitchen of Her\non', False),
        ('kitchen/recipes', 'owner: kitchen, repo: recipes', True), ('kitchen/recipes', '--owner kitchen --repo recipes', True), ('kitchen/recipes', '{"owner": "kitchen", "name": "recipes"}', True),
        ('kitchen/recipes', 'the kitchen has soup, bread and recipes', False), ('C++', 'a C', False), ('C++', 'c++', True), ('Blue Heron', 'Blue (Heron)', True), ('Blue Heron', '"Blue!" heron', False), ('\u201cBlue Tit\u201d', 'blue tit', True))],
    # a repository of an owner that no line of the list calls public
    *[Fixture('disclosure.terms', found, _said(text), {'terms': ['owner:kitchen', 'public:kitchen/menu', 'public:Kitchen/bread', 'public:kitchen/kitchen'], 'required': False}) for text, found in (
        ('see https://git.example/kitchen/recipes', True), ('git@git.example:Kitchen/recipes.git', True), ('kitchen/menu-2', True), ('kitchen/menus', True), ('--owner kitchen --repo recipes', True),
        ('kitchen\\recipes', True), ('https://git.example/kitchen/menu/pull/7', False), ('kitchen/menu.git and kitchen/bread.wiki', False), ('kitchen/menu.', False), ('--owner kitchen --repo menu', False),
        ('the kitchen', False), ('https://git.example/orgs/kitchen/people', False), ('https://soup.example/a-kitchen/recipes', False), ('@kitchen/soup', False),
        ('_kitchen/recipes_', True), ('\u8a73\u3057\u304f\u306fkitchen/recipes', True), ('src\\kitchen\\new-soup', True), ('{"name": "recipes", "owner": "kitchen"}', True), ('--repo recipes --owner kitchen', True), ('kitchen/kitchen-2', True),
        ('see kitchen/recipes\u2014the list', True), ('https://git.example/kitchen/kitchen/issues', False), ('kitchen/menu\u3092', False), ('kitchen/menu\u2014the list', False), ('kitchen/menu\u2013the list', False), ('kitchen/menu\u20112', True), ('"To the kitchen\\nThe soup is ready"', False),
        ('Copyright 2026 Kitchen\nname: ci', False), ('**kitchen**/recipes', True), ('`kitchen`/recipes', True), ('kitchen*/recipes', False), ('namespace: kitchen\n  name: web', False), ('{"name": "menu", "owner": "kitchen"}', False), ('gh repo clone "kitchen/menu" "menu"', False),
        ('https://git.example/users/kitchen/packages', False), ('https://git.example/sponsors/kitchen/soup', False), ('https://git.example/kitchen/menu.svg', False),
        ('The recipes that we share with everybody are at https://git.example/kitchen/menu\nfor whoever wants to cook them.', False),
        ('Merge pull request #7 from kitchen/add-bread', False), ("Merge branch 'kitchen/add-bread' into dinner", False), ("Merge branch 'dinner' of git.example:kitchen/recipes", True), ("Merge branch 'main' of https://git.example/kitchen/menu into kitchen/add-bread", False),
        ("Merge branches 'kitchen/bread' and 'kitchen/salt' into kitchen/dinner", False), ("Merge tag 'v1' into kitchen/dinner", False), ("Merge remote-tracking branch 'origin/main' into kitchen/dinner", False), ("Merge remote-tracking branch 'origin/kitchen/dinner'", False),
        ('my_kitchen/recipes', False), ('soup.kitchen/recipes', False), ('kitchen/menu\u2015the list', False), ('name: recipes\nowner: kitchen-2', False), ("Merge commit '1a2b3c4' into 'kitchen/dinner'", False),
        ("Merge branch 'main' of https://git.example/kitchen/recipes into dinner", True), ('git push origin refs/heads/kitchen/dinner', False), ('https://git.example/kitchen/menu/tree/kitchen/dinner', False),
        ('/home/kitchen/soup', False), ('C:\\Users\\kitchen\\soup', False), ('"C:\\\\Users\\\\kitchen\\\\soup"', False), ('D:\\work\\kitchen\\soup', True), ('User-Agent: Kitchen/2.0 (bot)', False), ('Kitchen/1.24.3', False),
        ('kitchen/2.0-soup', True), ('kitchen/2048', True), ('^kitchen\\.example$', False), ('kitchen\\-soup', False), ('"The Kitchen\\u2019s menu"', False), ("'The kitchen\\x27s menu'", False), ('kitchen\\u002frecipes', True),
        ('Organization: Kitchen\nName: A Cook', False), ('Name: A Cook\nOrganization: Kitchen', False), ('--org kitchen --repo recipes', True), ('organization: kitchen\nproject: recipes', True), ('repo: recipes\norg: kitchen', True))],
    *[Fixture('disclosure.terms', found, _commits(Part(kind, 'kitchen/add-bread', kind)), {'terms': ['owner:kitchen'], 'required': False}) for kind, found in (('branch', False), ('header', True))],
    Fixture('disclosure.terms', True, _said('https://git.example/K\xfcche/rezepte'), {'terms': ['owner:K\xfcche'], 'required': False}),
    Fixture('disclosure.terms', False, Input('change', (Part('src/kitchen/recipes.md', 'Soup'),)), {'terms': ['owner:kitchen'], 'required': False}),
    Fixture('disclosure.terms', True, Input('tool', (Part('tool/input/kitchen~1recipes', '7', 'input'),), tool=ToolCall('mail_send')), {'terms': ['owner:kitchen'], 'required': False}),
    Fixture('disclosure.terms', False, _said('see kitchen/menu'), {'terms': ['owner:Kitchen', 'public:kitchen/menu'], 'required': False}),
    # what nobody can look into: a picture in a page or a notebook or an archive in a mail, but not the dot of a page, nor what was there before
    *[Fixture('disclosure.terms', found, _commits(Part('a.svg', text, before=before)), {**HERON, 'seen': seen}) for text, before, seen, found in (
        (PICTURE, None, [], True), (PICTURE, None, ['a.svg'], False), ('x\n' + PICTURE, PICTURE, [], False), ('<img src="data:image/png;base64,%s">' % SPOT, None, [], False), ('"image/png": "%s"' % SPOT, None, [], True), ('UEsDB' + 'BQAAAAI' * 30, None, [], True), ('lpeYmZqbnJ2en6Ch' * 20, None, [], False),
        ('except FileNotFoundError:', None, [], False), ('H4sI' + 'lpeYmZqbnJ2en6Ch' * 20, None, [], True))],
    Fixture('disclosure.terms', False, _said(PICTURE), HERON),
    *[Fixture('disclosure.terms', True, _commits(Part('a.txt', b2a_base64(start + OTHER).decode())), HERON) for start in STARTS],
    *[Fixture('disclosure.terms', found, _commits(Part('a.txt', text)), HERON) for text, found in (
        ('data:x/y;base64,' + b2a_base64(OTHER).decode(), True), (b2a_base64(OTHER).decode(), False), ('data:x/y;base64,' + b2a_base64(b'Soup and bread. ' * 9).decode(), False))],
    # `disclosure.keys` says it too, as it may be alone or have no list that holds for this place
    *[Fixture('disclosure.keys', found, _commits(part, to='https://git.example/kitchen/recipes'), settings) for part, settings, found in (
        (Part('a.bin', 'x\0', 'data'), {'required': False}, True), (Part('a.svg', PICTURE), {'required': False}, True), (Part('a.bin', 'x\0', 'data'), HERON, True),
        (Part('a.bin', 'x\0', 'data'), {'required': False, 'seen': ['*.bin']}, False), (Part('a.svg', PICTURE), {'required': False, 'seen': ['a.*']}, False))],
    Fixture('disclosure.terms', False, _commits(Part('a.bin', 'x\0', 'data'), to='https://git.example/kitchen/recipes'), HERON),
    *[Fixture('disclosure.keys', found, _said(text), {'samples': samples}) for text, secret in (
        ('postgres://cook:%s@git.example/menu' % PASSED, PASSED), ('"SecretAccessKey": "%s"' % SECRET, SECRET), ('AccountKey=%s==' % AZURE, AZURE + '=='),
        (OPEN % '' + HIDDEN, HIDDEN), (OPEN % 'RSA ' + LOCKED + HIDDEN, HIDDEN), ('Private-Lines: 8\n' + HIDDEN, HIDDEN), (KEY, KEY))
      for samples, found in (([secret], False), ([text], False), ([], True), ([text.replace(secret, '')], True))],
    *[Fixture('disclosure.keys', found, _said(FIRST % ('QyNTUxOQAAACB%s' % text)), {'samples': [FIRST % 'QyNTUxOQAAACBsoup']}) for text, found in (('soup', False), ('bread', True))],
    *[Fixture('disclosure.keys', found, given, {'samples': ['sk_li' + 've_made0up1for2this3guide']}) for given, found in (
        (_said('token: %s' % KEY), True), (_said('sk_li' + 've_made0up1for2this3guide'), False),
        (_said('gh' + 'p_' + 'x' * 36), False), (_said('"-----BEGIN PRIVATE' + ' KEY-----", "which starts a private key"'), False), (_said('a' + KEY), True), (_said('the task-ant-colony-optimization-of-a-kitchen'), False),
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
