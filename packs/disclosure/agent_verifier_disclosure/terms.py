"""The lists of terms, and where a text holds one."""
import re
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from itertools import accumulate, pairwise

from .codes import another, bytewise, written
from .reading import fold, folded_letters, letters, own, readings, strings

PLAIN = re.compile(r'[\w \-/@#%&=~:;,<>!"\']+', re.A)     # a pattern that means just what it says, which is looked for much faster
# where a word ends inside a longer one: get|Blue, HTTP|Blue, blue|2
CASES = '(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])'
SMALL, LARGE = 'a-zα-ωа-џ', 'A-ZΑ-ΩЀ-Я'
OWN_CASES = '(?<=[%s])(?=[%s])|(?<=[%s])(?=[%s][%s])' % (SMALL, LARGE, LARGE, LARGE, SMALL)
TURN, OWN_TURN = ('|(?-i:%s)|(?<=[0-9])(?=[%s])|(?<=[%s])(?=[0-9])' % x for x in ((CASES, 'a-z', 'a-z'), (OWN_CASES, SMALL, SMALL)))
# the same for a word of four letters, which come together by accident in a long key: its own capital alone counts, but not behind one letter,
# unless a name starts there, or a short number behind it
NARROW = '|(?-i:(?:(?<=[a-z][a-z])|(?<=[A-Z][a-z])(?<![A-Za-z0-9][A-Z][a-z]))(?=[A-Z][a-z]))|(?<=[a-z])(?=[0-9]{1,3}(?![A-Za-z0-9]))'
# a letter or a digit that goes on with a word. A script without capitals can stand right beside it, as in a Japanese text
WORD = r'(?-i:[^\W_\u0590-\u109f\u1100-\u139f\u1400-\u1bff\u2e80-\ua63f\ua800-\uaaff\uabc0-\ufaff\ufb1d-\ufefe\uff66-\uffdc\U00020000-\U0003ffff])'         # not in any case: that would be slow to make
# what can stand between two words of a term, but not the end of a sentence
GAP = r'(?:[ \t]++|[^\w.!?; \t]|_|[.!?;](?!["\')\]]{0,3}\s)|(?<=["\'`]\s)\.{1,2}(?=\s{1,40}["\'`])|(?<=["\'`])\.{1,2}(?=[^\S\n]*+\n\s*+["\'`])){0,60}?'
ANY = r'(?:[ \t]++|[^\w \t]|_){0,60}?'
WIDE = re.compile('[^\0-\u2dff\ufb00-\uffef]')            # what no alphabet with capitals has, and no digit: most of what other data gives in UTF-16
NEAR = re.compile('[\0-\t\x0b-\u2dff\ufb00-\uffef]{2,}')
PAIRS = re.compile('(?:[^\0]\0){3,}|(?:\0[^\0]){3,}')      # text in UTF-16, read as something else
# what can divide a short word: a sign that joins two lines, or the end of one quoted part and the start of the next
BREAK = r'''(?:[-\\=][ \t]*[\n\v]-?[ \t#*/>|+]*|["'`][\s+.,&\\]*["'`])?'''
CLOSE = r'(?:[ \t]*[\n\v][ \t#*/>|]*)?'                      # and where a line ends in a script that has no spaces
RAISED = str.maketrans('¹²³⁰⁴⁵⁶⁷⁸⁹', '1230456789')
SHORT = {'prof', 'univ', 'dept', 'corp'}                   # words that end in a dot, beside those of fewer than four letters
LIKE = {'0': 'o', '1': 'l', 'i': 'l', '3': 'e', '4': 'a', '5': 's', '7': 't'}           # digits that look like letters, and an i like an l
ALIKE = str.maketrans(LIKE)
SHAPED = {'o': '0', 'i': '1', 'l': '1', 'e': '3', 'a': '4', 's': '5', 't': '7'}
SPELT = {ord(x): y for x, y in zip('äöüÄÖÜøØåÅ', 'ae oe ue Ae Oe Ue oe Oe aa Aa'.split(), strict=True)}
# what stands between an owner and a repository that a program, a setting or a command names apart, in this order or the other one
APART = r'''["'\s,;&)]{1,40}+(?:--(?:[a-z]{1,12}-)?%s[\s=]{1,9}|(?:(?:-{1,2}[a-z]{1,12}|export|const|let|var|set)\s{1,9})?(?:[a-z]{1,12}_){0,2}%s["']?\s{0,9}[:=]\s{0,9})["']?'''
OWNERS, NAMES = '(?:owner|org(?:ani[sz]ation)?)', '(?:repo(?:sitory)?(?:[_-]?name)?|name|project)'
THEN_NAME, THEN_OWNER = APART % (NAMES, NAMES), APART % (OWNERS, OWNERS)
# the same for an owner alone, and here a person can have an organization and a name
WHOSE = [('owner', NAMES), ('org(?:ani[sz]ation)?', '(?:repo(?:sitory)?(?:[_-]?name)?|project)')]
NAME = r'(?!\d{1,4}(?:\.\d{1,4}){1,3}(?![\w-]))[a-z0-9_.-]{0,100}[a-z0-9_]'                      # of a repository, but not the version of a program
ELSE = ('orgs', 'users', 'sponsors', 'home', 'heads', 'tree')          # what stands before such a name where no repository follows
DASH = re.compile('[\u2012-\u2015]')                     # it looks like a hyphen, but no name holds one
# in what git and its hosts write for a merge, a branch of an owner follows, and no repository
MERGED = re.compile(r'''Merge (?:pull request #\d{1,9} from |(?:remote-tracking )?(?:branch|tag|commit)(?:e?s)? (?:[^\n]{0,150} )?(?:into '?|')(?:[\w.-]{1,60}/)?)\Z''')
TURNS, SPELLED, SPLIT, SURE = 5, 4, 8, 6        # how many letters a term needs to be found in a name such as getBlue; as B-l-u-e; split
                                                # anywhere, and with digits for letters; and in data that is no text, in any spelling


# what a short word with digits is, too: a number on the base 16, a name with a number behind it, and one such as l10n
_OTHER = r'(?!(?:[0-9a-f]++|[a-z]++\d++|[a-z]\d\d[a-z])(?!%s))' % WORD


class Pattern:
    """A regular expression among the terms."""

    def __init__(self, which, pattern):
        self.which = which
        try:
            self.made = re.compile(pattern, re.I | re.M)
        except re.error as e:           # its message can quote the term
            raise ValueError('%s is not a regular expression, from its sign %d on' % (which, (e.pos or 0) + 1)) from None
        if self.made.search(''):
            raise ValueError('%s matches an empty text, so it would match everything' % which)
        self.needs = pattern.lower() if pattern.isascii() and PLAIN.fullmatch(pattern) else ''

    def find(self, t):
        for text in () if t.wide and self.needs else (t.text,) if t.wide else dict.fromkeys((t.text, t.one)):
            # a pattern takes these for an i and an s, and `lower` does not
            if self.needs in text.replace('\u0130', 'i').replace('\u0131', 'i').replace('\u017f', 's').lower():
                yield text, self.made, text.replace('\v', '\n')      # there a line ended in what was packed


class Term:
    """A term that means what it says: its words in any spelling, with any signs between them."""

    def __init__(self, which, term):
        self.which, self.term = which, term
        shown, self.own = fold(term.translate(RAISED)), own(term)
        self.twice = self.own != fold(term) or bool(WIDE.search(term) or re.search('[0-9]', self.own))      # there a raised digit is one
        self.letters = letters(shown)
        self.size = len(self.letters)
        if self.size < SPELLED:                         # each sign of a very short one counts
            self.words, self.ends = shown.lower().split(), ('', '')
        else:
            self.words = [x.lower() for x in re.split(r'[\W_]+|' + CASES, shown) if x]
            self.ends = re.match(r'[@#$.~/\\]*', shown)[0], re.search(r'[+#]*$', shown)[0]
        if not self.words:
            raise ValueError('%s has no sign that can be seen' % which)
        self.alike = self.letters.translate(ALIKE)
        self.names = [x for x in shown.lower().split() if letters(x)]
        self.behind = letters(self.names[-1] + ''.join(self.names[:-1])) if len(self.names) > 1 else ''        # Heron, Blue
        self.halves = [letters(x) for x in shown.split('/')] if re.fullmatch(r'[^\s/]+/[^\s/]+', shown) else []
        # a short word can be cut with a dot of its own, as in Dr. Wren
        self.gap = ANY if re.search(r'[.!?;]\s', shown) or any(len(x) < 4 or x in SHORT for x in self.words[:-1]) else GAP

    def find(self, t):
        if t.wide or self.size < t.least:
            yield from [(t.own, self.plain)] if t.wide and WIDE.search(self.term) else []
            return
        if t.data and self.size < SURE:                 # among other bytes, a few letters come together by accident
            if letters(self.own) in t.raw:
                yield t.own, self.plain
        elif self.letters in t.low or self.size >= SPLIT and self.alike in t.alike:
            yield t.one, self.loose if t.data else self.made
        # where a word stands both ways, the one above finds only the first
        if SPELLED <= self.size < SPLIT and not (t.data and self.size < SURE) and t.alike.count(self.alike) > t.low.count(self.letters):
            yield t.one, self.digits
        if self.behind and self.behind in t.low and not t.data:
            yield t.one, self.turned
        if self.halves and all(x in t.low for x in self.halves):
            yield t.one, self.divided
        if self.twice and letters(self.own) in t.raw:   # one form for all that look alike can miss a word in other letters
            yield t.own, self.plain if t.data else self.native

    @cached_property
    def plain(self):
        return re.compile(_whole(self.own, _sequence(map(re.escape, self.own.split()), ANY)), re.I)

    @cached_property
    def native(self):
        words = self.own.split() if self.size < SPELLED else [x for x in re.split(r'[\W_]+', self.own) if x]
        return re.compile(_whole(words[0][0] + words[-1][-1], _sequence((_cut(x, self.size >= SPELLED) for x in words), self.gap), OWN_TURN if self.size >= TURNS else ''), re.I)

    @cached_property
    def elsewhere(self):
        """[some of its signs, a pattern] for each other encoding, in a text that has their bytes as letters."""
        return written(self.term)

    @cached_property
    def loose(self):
        """In other data the next byte can look like a letter."""
        return re.compile('|'.join(self.forms), re.I)

    @cached_property
    def digits(self):
        """A short term with digits for some of its letters, which has to stand alone. None of its words can be a number on the base 16, or
        one such as sha1 or l10n."""
        words = (_OTHER + ''.join('[%s%s]' % (x, SHAPED[x]) if x in SHAPED else re.escape(x) for x in letters(word)) for word in self.words)
        return re.compile(r'(?<!%s)%s(?!%s)' % (WORD, _sequence(words, self.gap), WORD), re.I)

    @cached_property
    def turned(self):
        """The last word first, as a list of people has it."""
        *first, last = (r'[\W_]{0,3}'.join(map(re.escape, filter(None, re.split(r'[\W_]+', x)))) for x in self.names)
        return re.compile(r'(?<!%s)%s,\s{0,9}%s(?!%s)' % (WORD, last, r'\s{1,9}'.join(first), WORD), re.I)

    @cached_property
    def divided(self):
        owner, name = map(re.escape, fold(self.term).split('/'))
        return re.compile(r'(?<!%s)(?:%s|%s)(?!%s)' % (WORD, owner + THEN_NAME + name, name + THEN_OWNER + owner, WORD), re.I)

    @cached_property
    def made(self):
        first, last = (self.ends[0] + self.words[0])[0], (self.words[-1] + self.ends[1])[-1]
        return re.compile(_whole(first + last, '|'.join(self.forms), TURN if self.size >= TURNS else self.narrow, _like(first)), re.I)

    @property
    def narrow(self):
        # one that is a number on the base 16 has another one behind it in a color, for instance
        return NARROW if self.size == SPELLED and len(self.words) == 1 and self.letters.isascii() and not re.fullmatch('[a-f0-9]+', self.letters) else ''

    @cached_property
    def forms(self):
        """The patterns for it, without what must be around."""
        start, end = map(re.escape, self.ends)
        if self.size >= SPLIT:
            forms = [_sequence(map(_like, self.letters), self.gap)]
        else:
            forms = [_sequence(map(re.escape, self.words), self.gap)]
        if SPELLED <= self.size < SPLIT:
            forms += [_spelled(self.words), _sequence((BREAK.join(word) for word in self.words), self.gap)]
        return [start + form + end for form in forms]


class Owner:
    """Each repository of an owner that no line calls public: also one that is newer than the list."""

    def __init__(self, which, owner, public):
        self.which, self.owner, self.name = which, letters(fold(owner)), re.escape(fold(owner))
        self.known = '|'.join(re.escape(fold(name)) for name in public) or '/'
        self.made = self.pattern(r'(?:\.wiki)?(?:\.git|\.svg)?(?!_{0,9}[a-z0-9]|-{1,9}[a-z0-9_]|\.[a-z0-9_])')
        self.joined = self.pattern('')                  # where something was put together, more can follow the name of a public one

    def pattern(self, end):
        name, given = '(?!(?:%s)%s)%s' % (self.known, end, NAME), r'''%s["']?(?:\s{0,9}[:=]\s{0,9}|\s{1,9})["']?'''
        # in a path, but not where another sign follows a backslash, as `\\n` does behind the name of the owner, or `\\.` in a pattern
        path = r'(?<!{0})(?<!{0}_)(?<![.@-])(?<!{1}/){2}{1}(?:/|\\{{1,2}}(?!u[0-9a-f]{{4}}|x[0-9a-f]{{2}})(?:(?![nt])|(?<=\\{1}\\)|(?<=\\{1}\\\\))(?=[^\W_][\w.-]{{3}}))'.format(
            WORD, self.name, ''.join(r'(?<!%s[/\\])(?<!%s\\\\)' % (x, x) for x in ELSE))
        ways = [path + name]
        for owner, names in WHOSE:
            ways += [given % owner + self.name + APART % (names, names) + name, given % names + name + APART % (owner, owner) + self.name + r'(?![\w-])']
        return re.compile('|'.join(ways), re.I)

    def find(self, t):
        if self.owner in t.low:
            dash = DASH.search(t.text)
            yield t.one, _But(self.joined if t.least else self.made, lambda m: MERGED.search(m.string, max(0, m.start() - 200), m.start())
                              or dash and not self.made.search(fold(DASH.split(t.said(m, 0))[0])))


class _But:
    """The matches of a pattern but for some."""

    def __init__(self, made, other):
        self.made, self.other = made, other

    def finditer(self, text):
        return (m for m in self.made.finditer(text) if not self.other(m))


def _like(sign):
    """The pattern for a letter and for all that looks like it."""
    sign = LIKE.get(sign, sign)
    return '[%s%s]' % (sign, ''.join(k for k, v in LIKE.items() if v == sign)) if sign in LIKE.values() else re.escape(sign)


def _cut(word, often):
    """The pattern for a word that the end of a line can divide."""
    close = [not re.match(WORD, x) and x.isalnum() for x in word]
    return re.escape(word[0]) + ''.join((CLOSE if a and b else BREAK if often else '') + re.escape(x) for a, b, x in zip(close, close[1:], word[1:]))


def _sequence(parts, gap):
    """Each at its first place after the one before it, for good: a long run of signs is then read only once."""
    first, *more = parts
    return first + ''.join(r'(?>%s%s)' % (gap, x) for x in more)


def _spelled(words):
    """The words with the same signs between all letters of a word: B-l-u-e."""
    gaps = iter([r'(?P<gap>[\W_]{1,3})'])
    return r'[\W_]{1,9}'.join(word[0] + ''.join(next(gaps, '(?P=gap)') + x for x in word[1:]) for word in words)


def _whole(term, pattern, turn='', first=''):
    """The pattern, but not inside a longer word. Where a script has no capitals, its words can stand side by side. To look at
    the `first` sign before anything else makes it several times as fast."""
    start, end = (x.isdigit() or x.lower() != x.upper() for x in (term[0], term[-1]))
    return '(?=%s)' % (first or re.escape(term[0])) + r'(?:(?<!%s)%s)' % (WORD, turn) * start + '(?:%s)' % pattern + r'(?:(?!%s)%s)' % (WORD, turn) * end


@dataclass
class List:
    """What one list asks."""
    name: str
    terms: list = field(default_factory=list)
    zones: list = field(default_factory=list)
    authors: list = field(default_factory=list)
    homes: list = field(default_factory=list)
    public: list = field(default_factory=list)          # [owner, name] of a repository that anybody may see

    def holds(self, to):
        """Whether the list holds for a push to this address: not where it names it as private, with the host or without."""
        parts = address(to)
        return not any(home == parts or home == parts[1:] and '.' not in home[0] for home in self.homes)


def address(url):
    """The parts of a repository's address, the same for https://me@git.example/a/b.git and git@git.example:a/b."""
    return [p for p in re.split(r'[/:]+', re.sub(r'^(\w+://)?([^/@]*@)?|(\.git)?/*$', '', url.strip().lower())) if p]


def read(name, lines):
    """The list of these lines. ValueError when one cannot be used. It names the line and does not give its text."""
    out, owners = List(name), []
    for n, line in enumerate(lines, 1):
        line, which = unicodedata.normalize('NFC', line.replace('\ufeff', '').strip()), '%s, line %d' % (name, n)
        if not line or line.startswith('#'):
            continue
        if re.match(r'\w+\s*=\s*\[', line):          # it would be a term that is never found
            raise ValueError('%s is TOML, and a list is a plain text with one term on each line' % which)
        line = re.sub('^[-*\u2022]\\s+', '', line)                  # as somebody writes a list
        bare = re.sub('[\\s,;]+$', '', line)
        if len(bare) > 2 and bare[0] + bare[-1] in ('""', "''", '``', '\u201c\u201d', '\u201e\u201c'):
            line = bare = bare[1:-1]
            if not re.search(r'(?<!\\)(?:\\\\)*\\(?!\\)', line):           # as a JSON writes each of them
                line = line.replace('\\\\', '\\')
        word, colon, rest = line.partition(':')
        if not colon or word.lower() not in ('re', 'zone', 'author', 'private', 'owner', 'public'):
            word, rest = '', bare
            if re.match(r'\W+(?:re|zone|author|private|owner|public):', rest, re.I):
                raise ValueError('%s has a sign before its first word, which so means nothing' % which)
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
        elif word == 'public':
            out.public.append(address(rest))
            if len(out.public[-1]) != 2:
                raise ValueError('%s needs an owner and a name, such as kitchen/menu' % which)
        elif word == 'owner':
            if not re.fullmatch(r'[\w-][\w.-]*', rest):
                raise ValueError('%s needs only the name of an owner, such as kitchen' % which)
            owners.append((which, rest))
        elif word == 're':
            out.terms.append(Pattern(which, rest))
        elif re.search(r';\s|\t', rest):
            raise ValueError('%s holds more than one term: give each a line of its own' % which)
        else:                                           # and as those write it who lack the letters
            out.terms += [Term(which, x) for x in dict.fromkeys((rest, rest.translate(SPELT)))]
    out.terms += [Owner(which, owner, [name for whose, name in out.public if whose == owner.lower()]) for which, owner in owners]
    if lines and not (out.terms or out.zones or out.authors):
        raise ValueError('%s asks for nothing' % name)
    return out


def even(text):
    """The text in one form, whatever editor wrote it: no mark at the start, no zero beside each letter, plain line ends, and
    each letter as one sign."""
    if '\0' in text:
        text = PAIRS.sub(lambda m: '\0%s\0' % m.group().replace('\0', ''), text)
    return unicodedata.normalize('NFC', text.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n'))


class Reading:
    """One reading of a text, with what the search needs of it. `one` is the text in one spelling. A `wide` one is only for terms in
    a script that other data gives by accident, and another one of the same text has the rest."""

    def __init__(self, text, kind='text', lines=None, how=''):
        self.starts = {}                                # of the parts that a line is made of, in each form
        self.text, self.lines, self.data, self.sealed = text, lines, kind == 'data', lines if kind in ('sealed', 'cut') else ()
        self.cut = kind == 'cut'                        # there is more in it than was read
        self.wide = kind == 'wide'
        # how long a term is, at least, that counts in what was put together: two short words can meet there by accident
        self.least = {'joined': SPELLED, 'broken': TURNS}.get(how or kind, 0)

    @cached_property
    def low(self):
        return folded_letters(self.text)

    @cached_property
    def one(self):
        return fold(self.text)

    @cached_property
    def alike(self):
        return self.low.translate(ALIKE)

    @cached_property
    def own(self):
        return own(self.text)

    @cached_property
    def raw(self):
        return self.low if self.text.isascii() else letters(self.own)

    @cached_property
    def rows(self):
        return self.text.split('\n')

    @cached_property
    def widths(self):
        """Where each sign of the text ends in `one`."""
        return [*accumulate(len(fold(x)) for x in self.text)]

    def said(self, m, group):
        """A part of a match in the text or in `one`, in the signs that the text has there: a password can have others than letters without an accent."""
        start, end = m.span(group)
        if m.string is not self.text:
            start, end = bisect_right(self.widths, start), bisect_right(self.widths, end - 1) + 1
        return self.text[start:end]

    def places(self, text, matches, end=re.Match.end):
        """(first line, last line, the match) for each match in a form of this reading. `end` says where a match ends."""
        row = start = at = 0
        for m in matches:
            here, stop = m.start(), end(m)
            if more := text.count('\n', at, here):
                row, start = row + more, text.rfind('\n', at, here) + 1
            at, more = here, text.count('\n', here, stop)
            self.lines = self.lines() if callable(self.lines) else self.lines           # few of those that cost much are asked for
            if self.lines is None:
                yield row + 1, row + more + 1, m
                continue
            one = self.part(text, row, here - start)
            other = self.part(text, row + more, stop - 1 - (text.rfind('\n', here, stop) + 1 if more else start))
            yield min(one[0], other[0]), max(one[1], other[1]), m

    def part(self, text, row, at):
        """The place of a sign in a form of this reading, by its row and where it is in that."""
        first, last, *starts = self.lines[row]
        if not starts:
            return first, last
        if (text, row) not in self.starts:
            places, change = starts[0], fold if text is self.one else own if text is self.own else str
            cuts = [x for x, *_ in places]              # in another form, some signs are longer
            sizes = [len(change(self.rows[row][a:b])) for a, b in pairwise(cuts)]
            self.starts[text, row] = [*accumulate(sizes, initial=0)], places
        starts, places = self.starts[text, row]
        return places[bisect_right(starts, at) - 1][1:]


def read_as(text, data=False):
    """The readings of an even text, or of what is no text."""
    return _read_as(text, data) if len(text) < 10_000 else _read_as.__wrapped__(text, data)


@lru_cache(maxsize=1)                                   # other data comes in several codes, and what can be read in it is the same in most
def _printed(plain, at):
    return [Reading(some, 'data', at if lines is None else [(at[a - 1][0], at[b - 1][1]) for a, b, *_ in lines], how) for some, how, lines in readings(plain) if some]


@lru_cache(maxsize=64)                                  # the same names come again and again
def _read_as(text, data):
    if not data:
        return [Reading(*x) for x in readings(text)]
    out, (plain, at) = [Reading(text, 'data')], strings(text)
    if WIDE.search(text):
        out = [Reading('\n'.join(NEAR.findall(text)), 'data', lambda: strings(text, NEAR)[1]), Reading(text, 'wide')]
    return out + _printed(plain, tuple(at))


def plain(text):
    """Whether what is one of several readings can be a text too, as in a code that nothing names."""
    return text.count('\0') * 4 < len(text) and not WIDE.search(text)


def elsewhere(text, lists, data=False):
    """(line, which term) for each place where a term is in another encoding than the text is said to be, once. Of what is no text,
    only the reading counts that has each byte as a letter."""
    if data and re.search('[^\0-\xff]', text) or (text := bytewise(text)).isascii():
        return
    done = set()
    for term in (term for x in lists for term in x.terms if isinstance(term, Term)):
        for few, pattern in term.elsewhere:
            line, at = 1, 0
            for m in re.finditer(pattern, text) if few in text else ():
                line, at = line + text.count('\n', at, m.start()), m.start()
                if (term, line) not in done and not another(text, *m.span()):
                    done.add((term, line))
                    yield line, term.which


def hits(read, lists, path=lambda line: False):
    """(first line, last line, which term, its text) for each place in the readings of a text where a term is, once. `path` says of a
    line whether it names a file or a branch: a folder there can have the name of an owner, and what is in it is no repository."""
    done, terms = set(), [term for x in lists for term in x.terms]
    for t in read:
        for term in terms:
            for text, made, *lined in term.find(t):
                for first, last, m in t.places(text, made.finditer(*lined or [text])):
                    if (term, first, last) not in done and not (isinstance(term, Owner) and path(first)):
                        done.add((term, first, last))
                        yield first, last, term.which, m.group()
