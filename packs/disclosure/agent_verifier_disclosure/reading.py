"""How `disclosure` reads a text: in one spelling, and once more with what is written in it in another way."""
import base64
import binascii
import html
import re
import unicodedata
import zlib
from bisect import bisect_left
from contextlib import suppress
from functools import lru_cache, partial
from html.entities import html5
from itertools import accumulate, pairwise

DEPTH = 3                               # how often a sign in a text can stand for another one, as `%2520` does
INNER = 9                               # and how often a text in a text is read, such as a page in base64 in a JSON
# letters that look like Latin ones, or stand for them, beside those that Unicode itself takes for them
LOOKS = dict(zip(
    'авеёікмнорстухѕјһԁԛԝӏьгпАВЕЁІКМНОРСТУХЅЈҺԀԚԜӀ' 'αβεικνορτυχωγηΑΒΕΖΗΙΚΜΝΟΡΤΥΧ' 'օոսհց' 'ɑɡıȷøđłħŧ' 'ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ' '‘’ʼ“”⠀',
    'abeeikmhopctyxsjhdqwlbrnABEEIKMHOPCTYXSJHDQWl' 'abeikvoptuxwynABEZHIKMNOPTYX' 'onuhg' 'agijodlht' 'abcdefghijklmnoprstuvwyz' '\'\'\'"" ', strict=True))
LOOKS |= dict.fromkeys('™℠¹²³⁰⁴⁵⁶⁷⁸⁹', ' ') | {'ß': 'ss', 'ẞ': 'SS', 'æ': 'ae', 'Æ': 'AE', 'œ': 'oe', 'Œ': 'OE', 'þ': 'th', 'Ø': 'O', 'Đ': 'D', 'Ł': 'L', '\u3164': '', '\uffa0': '', '\u115f': '', '\u1160': '', '\ufffd': ''}


class _Folded(dict):
    """What stands for each sign, by its number: nothing for one that cannot be seen, and else the plain letter, digit or sign."""

    def __missing__(self, number):
        out, own = '', chr(number)
        for sign in own if own in LOOKS else unicodedata.normalize('NFKD', own):
            kind = unicodedata.category(sign)
            if sign.isascii() or sign in LOOKS:
                out += LOOKS.get(sign, sign)
            elif kind not in ('Cf', 'Mn', 'Me', 'Co', 'Cn'):
                out += '-' if kind == 'Pd' else str(unicodedata.digit(sign, sign.casefold()))
        if len(self) < 200_000:
            self[number] = out
        return out


class _Own(dict):
    """The sign itself, but without the accents of an alphabet with capitals, and nothing for one that cannot be seen."""

    def __missing__(self, number):
        sign = out = chr(number)
        if number < 0x590 or 0x1e00 <= number < 0x2000:
            out = ''.join(x for x in unicodedata.normalize('NFKD', sign) if unicodedata.category(x) != 'Mn')
        elif sign in LOOKS or number > 0xfeff:          # raised digits, and letters of another width
            out = ' ' if sign in '™℠' else unicodedata.normalize('NFKC', sign)
        out = '' if unicodedata.category(sign) == 'Cf' else out.replace('ς', 'σ')
        if len(self) < 200_000:
            self[number] = out
        return out


class _Letters(dict):
    """Each letter and digit in lower case, and nothing for any other sign."""

    def __missing__(self, number):
        out = chr(number).lower() if chr(number).isalnum() else None
        if len(self) < 200_000:
            self[number] = out
        return out


class _Both(dict):
    """The letters and digits in lower case of what stands for a sign, in one step."""

    def __missing__(self, number):
        out = letters(FOLDED[number]) or None
        if len(self) < 200_000:
            self[number] = out
        return out


FOLDED, OWN, LETTERS, BOTH = _Folded(), _Own(), _Letters(), _Both()


def fold(text):
    """The text with one sign for all that look like it, and without those that cannot be seen. Its lines stay the same."""
    return text if text.isascii() else text.translate(FOLDED)


def own(text):
    """The text in the letters of its script. `fold` can turn a small one and its capital into two that differ."""
    return text if text.isascii() else text.translate(OWN)


def letters(text):
    return text.translate(LETTERS)


def folded_letters(text):
    return text.translate(LETTERS if text.isascii() else BOTH)


SURE = re.compile(r'''
    (?:%[0-7][0-9A-Fa-f])+ | &(?:(?:\#\d{1,7}|\#[xX][0-9A-Fa-f]{1,6});?|[A-Za-z]{2,31};) |             # as in an address, and as on a page
    (?:\\{1,4}(?:u[0-9A-Fa-f]{4}|u\{[0-9A-Fa-f]{1,6}\}|U[0-9A-Fa-f]{8}|x[0-9A-Fa-f]{2}|[0-3][0-7]{2}))+ | (?:\\'[0-9A-Fa-f]{2})+ |      # as in code, and in RTF
    \\{1,4}[/_.:=+@]                                     # and a sign that needs it only in some languages, such as `/` in the JSON of PHP
    ''', re.X)
CODED = re.compile('(?:%[0-9A-Fa-f]{2})+ |' + SURE.pattern + r'| (?:=[0-9A-F]{2})+ | &[A-Za-z]{2,31}', re.X)
# where these two can be something else: `id=426c7565`, `q=F5%20Kitchen` and `a=1&section%20nine` are no mail and no page
UNSURE = re.compile(r'(?:=|%%(?:25)*3[Dd]|&(?:amp;)*(?:\#0*61|\#[xX]0*3[dD]|equals);|\\(?:u003|x3)[dD])(?:[0-9A-F]{2}|[\n\v]|(?:\\r)?\\n)|&(?:%s)(?=[A-Za-z0-9])|(?<!%%..)%%[89A-Fa-f][0-9A-Fa-f](?!%%)|[%%\\][0-9A-Fa-f]{2}[A-Za-z0-9+/]{10}|[%%\\]\d{2,3}(?:,\s?\d{2,3}){4}|\\x[0-9A-Fa-f]{12}'
                    % '|'.join(sorted(x for x in html5 if x[-1] != ';')))
UNIT = re.compile(r'\\(?:[uU]\{?([0-9A-Fa-f]+)\}?|x(..)|(\d{3}))')
MARK = re.compile(r'''
    <[!?/]?(?:(\w{1,20}+):)?([\w-]{0,40}+)[^<>]{0,2000}+> |             # of a page
    \\(?:(?:bf|it|tt|em|rm|sc|sf|sl|ul|cf|fs|par|plain|[bif])-?\d{0,4}(?![A-Za-z0-9])[ ]? | [A-Za-z]{2,20}\*?\{ | -) |      # of a text in TeX or RTF
    (?:\x1b|\\{1,2}[eE]|\^\[)\[[0-?]*[ -/]*[@-~] | \[\d{1,3}(?:;\d{1,3})*m |      # of a colored line, also where the first sign of it is lost
    \x1b[()*+][0-9A-Z] |                              # of a terminal
    \\([abefnrstvBW](?:\{[\d,]{1,7}\})?)              # of a program or a pattern
    ''', re.X)
# a letter with an accent in TeX, or one that has a name there
ACCENT = re.compile(r'''\{?\\(?:"\{?(?=\\?[aeiouyAEIOUY])|['`^~=.]\{?|[cvHkrubdt]\{)(?:\\(?=[ij](?![A-Za-z])))?([A-Za-z])\}{0,2}|\{?\\(ss|[oOlLij]|ae|AE|oe|OE|aa|AA)(?![A-Za-z])(?:\{\}|\}|[ ])?''')
# RTF: where it starts, the brackets around its parts, where a paragraph or a cell ends, a letter by its number with what stands there for old readers,
# and all else that is no text
BRACKET = re.compile(r'\{\\rtf|\\[\s\S]|[{}]')
ENDS = re.compile(r'(?<!\\)\\(?=[\n\v])|\\(?:par|line|row|cell|nestrow|nestcell|page|sect|column)(?![a-z])-?\d{0,9}[ ]?')
NUMBER = re.compile(r"\\u(-?\d{1,5})[ \n\v]?(?:\\'[0-9A-Fa-f]{2}|\?)?")
CONTROL = re.compile(r'\\(?:(?:(tab|bullet|e[mn]dash|(?:em|en|qm)space|[lr](?:dbl)?quote)(?![a-z])|[a-z]{1,30})-?\d{0,9}[ ]?|(~)|[*-]|([{}\\_]))|[{}\n\v]')
HYPHEN = re.compile(r'(?<=\w)-(?:\\{1,2}r)?\\{1,2}n[ \t]*(?=\w)')                # at the end of a line in a string
FONT = re.compile(r'\\f(?:[BIRP]|\([A-Z]{2}|\[\w{0,9}\])')          # and of a page for `man`, whose bold letters come twice when it is shown
TITLE = re.compile(r'\x1b\][^\x07\x1b\n]{0,2000}(?:\x07|\x1b\\)')                  # what a terminal keeps to itself, such as where a link leads
UNSHOWN = re.compile('[\0-\x08\x0e-\x1a\x1c-\x1f\x7f]')
SHOWN = re.compile('(.)\x08(?=\\1)|_\x08|' + UNSHOWN.pattern)
TAGS = re.compile('[\U000e0020-\U000e007e]+')            # letters that nobody sees, and that a model reads
HIGH = {**{chr(n): n for n in range(0x80, 0xc0)}, **{bytes([n]).decode('cp1252', 'ignore'): n for n in range(0x80, 0xa0)}}         # with an empty one too
HIGH.pop('')
TWICE = re.compile('(?:[\xc2-\xdf]{0}|[\xe0-\xef]{0}{{2}}|[\xf0-\xf4]{0}{{3}})'.format('[%s]' % ''.join(HIGH)))      # UTF-8 that was taken for Latin-1
GOES_ON = re.compile(r'(?:=\n+(?:(?!=\n)\S)*)+')         # a line of a mail that ends inside a word
APART = '%sx%s' % ('.' * 64, '.' * 64)                   # a line that no term goes over, between two texts that are read at once
WENT_ON = re.compile(r'=(?:\v|(?:\\r)?\\n)')             # and one in a text that is written in a single line
HEADER = re.compile(r'\?=([ \t]{1,3}|[ \t]?(?:\n?\v|\n)[ \t]{1,3})=\?[\w-]{2,20}\?([QqBb])\?')            # from one piece of an encoded subject to the next, which counts for nothing
SPREAD = re.compile(r'\)[ ]?-?\d[\d.]{0,9}[ ]?\(')        # a gap between two letters in a PDF
# the marks that can stand inside a word. Any other one ends it, as that of a cell does
INLINE = frozenset('- -- a abbr b bdi bdo big charset cite code color data del dfn em family font i ins kbd mark nobr outline q r rFont rPr s samp scheme '
                   'shadow small span strike strong sub sup sz t time tspan tt u var vertAlign wbr'.split())
ENDING = frozenset('br cr p tab tbl tc tr'.split())      # and the ones in the files of an office that do


EVEN = re.compile(r'\r?\n|\r')                         # an end of a line that a sign stands for is none of the text


def _bytes(data):
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('latin-1')


def _decoded(m):
    said = m.group()
    if said[0] in '%=':
        out = _bytes(bytes.fromhex(said.replace(said[0], '')))
    elif said[0] == '&':
        out = html.unescape(said)
    elif said[-1] in '/_.:=+@':
        out = said[-1]
    elif said[1] == "'":
        out = bytes.fromhex(said.replace("\\'", '')).decode('cp1252', 'replace')
    else:
        signs = [int(a or b, 16) if a or b else int(c, 8) for a, b, c in UNIT.findall(said)]
        if max(signs) < 256:                            # the bytes of UTF-8, as C and git write them
            out = _bytes(bytes(signs))
        else:
            out = ''.join(chr(n) for n in signs if n < 0x110000).encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')
    return EVEN.sub('\v', out)


def _joined(m):
    """The lines of a word as one, with the ends of all of them behind it."""
    return re.sub(r'=?\n', '', m.group()) + '\n' * m.group().count('\n')


def _once(m):
    first, *more = m.group()
    try:
        return bytes([ord(first), *(HIGH[x] for x in more)]).decode()
    except UnicodeDecodeError:
        return m.group()


def _plain(text, sure=False, join=True):
    """(the text with each sign as itself, whatever stood for it, {line: the last one of which it has a part}, whether some of that can be
    something else, and `sure` leaves that as it is). It has as many lines as before, but the end of a word can come from a later one,
    where they are to `join`."""
    ends, unsure = {}, False
    if '=?' in text:                                    # as a line that goes on
        text = HEADER.sub(lambda m: m[1] if m[2] in 'Bb' else '=\n' if '\n' in m[1] else '', text)
    coded = re.search(r'[%&\\=]', text)
    if not text.isascii():
        text = text.replace('\xad\n', '-\n')
    for _ in range(DEPTH) if coded or not text.isascii() else ():               # an address in a page is written twice so
        before, at, line, unsure = text, 0, 0, unsure or bool(coded and UNSURE.search(text))
        if not text.isascii():
            text = TWICE.sub(_once, TAGS.sub(lambda m: ' %s ' % ''.join(chr(ord(x) - 0xe0000) for x in m.group()), text))
        if sure:
            text = re.sub(r'=3D(?![%\s])', '=', text)
        else:
            text = WENT_ON.sub('', text)
            for m in GOES_ON.finditer(text) if join else ():
                line, at, more = line + text.count('\n', at, m.start()), m.start(), m.group().count('\n')
                ends[line] = max(line + more, ends.get(line, 0))
            text = GOES_ON.sub(_joined, text) if ends else text
        text = (SURE if sure else CODED).sub(_decoded, text)
        if text == before:
            break
    return text, ends, unsure


def _changed(before, after):
    """(the lines of a text that became others, with one more on each side, the number of each)."""
    rows, others, some, at = before.split('\n'), after.split('\n'), [], []
    near = {n + step for n, (one, other) in enumerate(zip(rows, others, strict=True)) if one != other for step in (-1, 0, 1)}
    for n in sorted(near & {*range(len(rows))}):
        if at and n > at[-1] + 1:                       # other lines were between them
            some.append(APART)
            at.append(at[-1])
        some.append(others[n])
        at.append(n)
    return '\n'.join(some), at


def _space(m):
    said, (kind, name, sign) = m.group(), m.groups()
    if name is None:
        return ' ' if sign else '\n' * said.count('\n')
    inside = name not in ENDING if kind in ('w', 'a') else name in INLINE
    return '\n' * said.count('\n') or ' ' * (not inside)


def _bare(text):
    """The text without the marks that stand between its words, or inside them."""
    text = SPREAD.sub('', text) if 'TJ' in text else text
    text = TITLE.sub('', text) if '\x1b]' in text else text
    text = SHOWN.sub('', text) if UNSHOWN.search(text) else text
    text = HYPHEN.sub('', text) if '-\\' in text else text
    text = FONT.sub('', text) if re.search(r'\\f[RP[]', text) else text
    return MARK.sub(_space, text) if re.search(r'[\\<\x1b\[]', text) else text


def _accented(text):
    return _bare(ACCENT.sub(lambda m: m[1] or m[2], text))


PLUS = r'(?:(?:\+\+?|\|\||\.\.|(?<=\s)\.|\.(?=["\'])|<[<>]|[&^*])[ \t]*+)?+'      # what puts two strings together, and no end of a sentence
END = r'(?:[\\`_]?\n|\\n)'                                # of a line that goes on, also in a program that stands in a string
# where one string ends and the next one goes on with it, a line that goes on in the next one, and a word in the header of a mail that does
JOINT = re.compile(r'''["'`][ \t]*+%s(?:%s[ \t]*+%s)*+(?:(?<!["'`])(?:[$@]|u8|[a-zA-Z]{1,2}+))?+["'`] | \\\n[ \t]*+ | \?=?\s{1,9}=\?[\w*-]{2,40}\?[qQ]\?''' % (PLUS, END, PLUS), re.X)
JOINED = re.compile(r'''(?:(?:%s)[^\s"'`?\\]*+)++''' % JOINT.pattern, re.X)
# what stands before each line of a log, of several programs, of a search and of a listing
BEFORE = re.compile(r'''^[ \t]*+(?:\[?\d{4}-\d\d-\d\d[T ][\d:.,]{4,20}(?:Z|[+-]\d\d:?\d\d)?\]?[ \t]+(?:\[?(?:TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|FATAL)\]?:?[ \t]+)? |
    [\w.-]{1,80}+[ \t]*+\|[ \t]+ | [\w./-]{1,300}+:\d{1,9}(?::\d{1,9})?[:-] | [\w./-]{1,300}?-\d{1,9}- | \d{1,9}(?:\t|[:|\u2192]|[ \t]+[:|\u2192]?)[ \t]*+)''', re.M | re.X)
LINK = re.compile(r'''\[([^\[\]]{0,200})\](?:\([^()\s]{1,500}(?:[ ]"[^"\n]{0,200}")?\)|\[[^\[\]\n]{0,80}\])|\[\^[\w-]{1,40}\]''')
STRESS = re.compile(r'(?:\*(?<=\w\*)\*{0,2}|`(?<=\w`)`?|~(?<=\w~)~)(?=\w)|(?:\*(?<=\w\*)\*|`(?<=\w`)|~(?<=\w~)~)(?=/\w)')          # its first sign first, which makes it several times as fast
CUT, NEAR = 59, 200                     # how long a line is, at least, that something cut within a word, and how much of it counts
PART = re.compile(r'\w*')
QUOTED = re.compile('(?:[>|+-] ?)*')                     # what stands before each line of a text in a mail or in a patch


def _unmarked(text):
    text = text.replace('\\"', '"')                     # as a string holds a program
    return STRESS.sub('', LINK.sub(lambda m: m[1] or '', BEFORE.sub('', text)))


def _size(row):
    """How long a line is, in signs and in bytes: a terminal cuts at one of these, and a calendar at the other."""
    return len(row), len(row) if row.isascii() else len(row.encode('utf-8', 'surrogatepass')) + 3             # a sign can take four of them


def _united(text, lines):
    """(text, its kind, its lines) for what belongs together and stands apart: the strings of a program, the text of a link, a word that
    has a mark inside it, one that goes on in the next line of a log or a listing, and one that a terminal or a calendar cut."""
    rows, place = text.split('\n'), partial(_at, lines)
    whole, ends, at, line = _unmarked(text), {}, 0, 0
    for m in JOINED.finditer(whole):                    # a line there can hold a part of the next ones
        line, at, more = line + whole.count('\n', at, m.start()), m.start(), m.group().count('\n')
        ends[line] = max(line + more, ends.get(line, 0))
    apart = JOINED.sub(lambda m: JOINT.sub(lambda x: '\n' * x.group().count('\n'), m.group()), whole) if ends else ''
    whole = JOINED.sub(lambda m: JOINT.sub('', m.group()) + '\n' * m.group().count('\n'), whole)
    if whole != text:
        (some, its), places = _changed(text, whole), _together(whole, apart, ends, place, '')
        for n in {*its} - {*ends} if lines else ():     # where a line has several parts already, each has lost some signs
            if places[n][:2] == lines[n][:2] and len(lines[n]) > 2:
                cuts = [*(x for x, *_ in lines[n][2]), None]
                sizes = accumulate((len(_unmarked(rows[n][a:b])) for a, b in pairwise(cuts)), initial=0)
                places[n] = *places[n], [(size, *x) for size, (_, *x) in zip(sizes, lines[n][2])]
        yield some, 'joined', [places[n] for n in its]
    cut, sizes = [], [(0, 0), *map(_size, rows)]
    for n, row in enumerate(rows[:-1]):
        if len(row) > CUT and re.match(r'\w', row[-1]) and any(a >= max(b, c) for a, b, c in zip(sizes[n + 1], sizes[n], sizes[n + 2])):
            lead = QUOTED.match(row)[0]
            if rows[n + 1].startswith(lead) and re.match(r' ?\w', rows[n + 1][len(lead):]):
                cut.append((n, len(lead)))
    said, places = [], []
    for n, lead in cut:
        start, lead = max(0, len(rows[n]) - NEAR), lead + (rows[n + 1][lead] == ' ')
        start += len(PART.match(rows[n][start:])[0]) if start else 0            # half of a word would be taken for one
        said.append(rows[n][start:] + rows[n + 1][lead:lead + NEAR] + PART.match(rows[n + 1], lead + NEAR)[0])
        its = [*_rest(lines, n, start, 0), *_rest(lines, n + 1, lead, len(rows[n]) - start)]
        places.append((min(x[1] for x in its), max(x[2] for x in its), its))
    if cut:
        yield '\n'.join(said), 'broken', places


def _rest(lines, n, start, at):
    """(where it starts, its lines) for each part of a line from the sign `start` on, which is the sign `at` of a reading."""
    parts = lines[n][2] if lines and len(lines[n]) > 2 else [(0, *_at(lines, n))]
    return [(at + max(0, x - start), *its) for x, *its in parts]


def _divided(text, lines):
    """(the text, its lines), where an end of a line that something stood for counts as one."""
    if '\v' not in text:
        return text, lines
    return text.replace('\v', '\n'), [_at(lines, n) for n, row in enumerate(text.split('\n')) for _ in range(row.count('\v') + 1)]


BASE64 = re.compile(r'[A-Za-z0-9+/_-]{8,}|[A-Za-z0-9+/_-]{6,7}=')
HEX = re.compile(r'(?:(?:0x[0-9A-Fa-f]{2}[\s,+]{0,20}|[0-9A-Fa-f]{2}[\s,:+]{0,2})){6,}+[0-9A-Fa-f]?|(?<![0-9A-Za-z])(?:0x)?(?:[4-7][0-9A-Fa-f]){4,5}(?![0-9A-Za-z])')           # and a word of a few letters
LONG = re.compile('[0-9A-Fa-f]{12,}')
TENS = re.compile(r'(?<!\d)(?<!\d\.)(?:(?:9|1[03]|[3-9]\d|1[01]\d|12[0-6])[\s,+]{1,20}){5,}+(?:(?:[3-9]\d|1[01]\d|12[0-6])(?!\.?\d))?')
BYTES = re.compile(r'(?<![\d.])(?:(?:\d|[1-9]\d|1\d\d|2[0-4]\d|25[0-5])[\s,]{1,20}){11,}+(?:(?:\d|[1-9]\d|1\d\d|2[0-4]\d|25[0-5])(?!\.?\d))?')      # any bytes, where more stand in a row
BETWEEN = re.compile(r'''[\s"'`\\,+>*#|]{1,40}''')      # one line of base64 and the next
PATCHED = re.compile(r'^([+-])[\w+/=-]{16,}(?:\n\1[\w+/=-]+$)+', re.M)          # base64 in a patch
WHOLE = re.compile(r'[\w/][\w+/]*')                     # a line of it that has no such sign
LAST = re.compile(BETWEEN.pattern + r'([A-Za-z0-9+/_-]{2,7})(?![A-Za-z0-9+/_-])')          # a short line at its end
TEXT = re.compile(rb'[\t\n\r -~]{6,}|(?:[\t\n\r -~]\0){6,}')                 # what is no accident in other data
ODD = re.compile('[\0-\x08\x0b\x0e-\x1f\x7f-\x9f\ufffd]')           # what no text has
ZIPPED = {b'\x1f\x8b', b'x\x01', b'x\x5e', b'x\x9c', b'x\xda'}               # how data starts that gzip or zlib made smaller
# how pictures start, then archives, and other data that can hold a text
SEALED = re.compile(rb'''(?P<picture>\x89PNG|\xff\xd8\xff|GIF8|RIFF....(?:WEBP|WAVE|AVI\x20)|II\*\0|MM\0\*|\0\0[\x01\x02]\0[\x01-\x20]\0|BM....\0{4}|\0\0\0.(?:ftyp|JXL\x20|jP\x20\x20)|\xff\x4f\xff\x51|
    8BPS\0\x01|qoif|DDS\x20|v/1\x01|icns|gimp\x20xcf|AT&TFORM|\xd7\xcd\xc6\x9a) |
    PK[\x03\x05]|7z\xbc\xaf|Rar!|BZh\d1AY|\xfd7zXZ|\x28\xb5\x2f\xfd|\x04\x22\x4d\x18|!<arch>|MSCF\0{4}|LZIP|\x5d\0\0[\x01-\x80]\0|\x1f\x9d\x90|xar!|\xed\xab\xee\xdb |
    %PDF|\xd0\xcf\x11\xe0|SQLite\x20format|OggS|ID3[\x02-\x04]|fLaC|\x1a\x45\xdf\xa3|wOF[F2]|OTTO|\0\x01\0\0\0[\x01-\x80]|\x7fELF|\0asm|\xca\xfe\xba\xbe|PAR1''', re.S | re.X)
ADDRESS = 'base64,'                     # what stands before the data in an address that holds a whole file
SHOWN_THERE = re.compile(r'''"image/[a-z]{1,9}"\s*:\s*\[?\s*"\Z''')       # the same in a notebook, for a picture that it shows
DOT, SMALL, LARGE = 100, 60, 1 << 20    # bytes of a picture that is only a dot, of what is too short for an archive, and how much may always come out of what is packed in a text
FEW = 256                               # bytes that a guide shows to say how a file of some kind starts
ALPHABET = str.maketrans('-_', '+/', '=')
LENGTHS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'         # how many bytes a line of a patch holds
PATCH = re.compile(r'^(literal|delta) \d{1,12}\n((?:[A-Za-z][!-~]{5,65}\n)+)', re.M)
# as `xxd`, `hexdump` and `od -t x1` show data: a place, the bytes and the text
ROW = re.compile(r'^[ \t]*+([0-9A-Fa-f]{4,16}+):?[ \t]++((?:(?:[0-9A-Fa-f]{2}){1,4}(?:[ ]{1,4}|$)){1,64}+)', re.M)
FIRST = re.compile(rb'[^\x80-\xbf]')                    # the byte that a sign starts with
# at least two of them, or one and the place where it ends
DUMP = re.compile(r'(?:%s.*(?:\n|\Z)){2,}+|%s\n(?=[ \t]*+[0-9A-Fa-f]{4,16}+[ \t]*$)' % (ROW.pattern, re.sub(r'\((?!\?)', '(?:', ROW.pattern)), re.M)
DRAWN = re.compile(r'/(?:svg|png|img|txt|utxt|map|uml|pdf|eps|dsvg)/(?:~1)?([0-9A-Za-z_-]{20,})')          # a drawing in a link to PlantUML
DRAWS = str.maketrans('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_', 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/')
# how packed data starts in base64, right after the name of a folder or the like
START = re.compile('(?<=[/+_-])(?:H4sI|eJ[w-z]|eN[o-r]|eAE|eF[4-7]|iVBOR|JVBER|UEs|R0lGOD)')


def _text(data):
    """The text that data is, or None. A few other signs may have come along at an end, so up to a quarter is cut off there."""
    coding = 'utf-8'
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        coding = 'utf-16'
    elif b'\x1b$' in data:                              # as mails in Japanese have it
        coding = 'iso2022_jp_2'
    elif len(data) > 7:
        coding = next((x for x, high in (('utf-16-le', data[1::2]), ('utf-16-be', data[::2])) if high.count(0) * 2 > len(high)), coding)
    if coding != 'utf-8':
        try:
            text = data[:len(data) // 2 * 2 if coding.startswith('utf-16') else None].decode(coding)
        except UnicodeDecodeError:
            return None
        return text if len(data) > 3 and not ODD.search(text) else None
    start, end, most = 0, len(data), min(len(data) // 4, 24)
    while start <= most and end >= len(data) - most:
        try:
            text = data[start:end].decode()
        except UnicodeDecodeError as e:
            bad = start + e.start, start + e.end
        else:
            odd = ODD.search(text)
            if not odd:
                return text if len(data) > 3 else None
            at = start + len(text[:odd.start()].encode())
            bad = at, at + len(odd[0].encode())
        start, end = (bad[1], end) if bad[0] <= most else (start, bad[0])
    return None


def _unzip(data, at, room, form=47):
    """(what comes out of packed data from a place on, where it ends, why not all of it is there). It ends nowhere where it is broken or
    cut off, or where the room is too small. `room` holds how many bytes may still come out, and how many may still be looked at."""
    packed, out, start, step = zlib.decompressobj(form), [], at, 64
    while at < len(data) and not packed.eof:
        some = data[at:at + step]                       # a step at a time, or each of many small ones would cost all that follows it
        room[1] -= len(some)
        if min(room) <= 0:
            return b''.join(out), None, 'cut'
        try:
            out.append(packed.decompress(some, room[0]))
        except zlib.error:                              # or it is no such data at all, and only looks like it: three bytes do not
            return b'', None, 'sealed' if data[start:start + 3] == b'\x1f\x8b\x08' and len(data) - start > SMALL else ''
        room[0] -= len(out[-1])
        if packed.unconsumed_tail:                      # a few signs can stand for very many
            return b''.join(out), None, 'cut'
        at, step = at + len(some), 2 * step
    return b''.join(out), at - len(packed.unused_data) if packed.eof else None, ''


def _shut(data, at=0, file=False):
    """Whether data is of a kind that can hold a text where nobody sees it, and large enough for that. Each whole `file` is. What is
    `shown` as a picture is more than the dot that a page has."""
    kind = SEALED.match(data, at)
    return bool(kind or file) and len(data) - at > (SMALL if kind and (file == 'shown' or not kind['picture']) else DOT)


def _plainly(data, file=False):
    """(what data says, its kind) for the text that it is, or what can be read in it, and for what nobody can look into."""
    text = _text(data)
    if text is not None:
        yield text, 'text'
        if b'\0' not in data:                           # else the first sign can be another one that stood before the text
            return
    elif _shut(data, 0, file):
        yield '', 'sealed'
    yield from ((x.replace(b'\0', b'').decode('ascii'), 'data') for x in TEXT.findall(data))


def _streams(data, at, room):
    """What each piece of packed data says that starts at a place or follows it, and where the last one ends, or None where the rest
    belongs to it."""
    out = []
    while data[at:at + 2] in ZIPPED:
        some, end, why = _unzip(data, at, room)
        out += [*([('', why)] if why else []), *(_plainly(some) if some else ())]
        if end is None:
            return out, None if some or why == 'cut' else at
        at = end
    return out, at


def _said(data, room, start=True, file=False):
    """(what decoded data says, its kind), also where it is packed. `start` says that nothing came before the data, and `file` that it
    is a whole file."""
    out, at = _streams(data, 0, room)
    yield from out
    if at == 0 and start and len(data) > 20 and _text(data) is None:
        some, end, why = _unzip(data, 0, room, -15)
        text = _text(some) if end == len(data) or why == 'cut' else None
        if why == 'cut':
            yield '', why
        if text is not None:
            yield text, 'text'
            return
    if at is not None and at < len(data):
        yield from _plainly(data[at:], file)


def _runs(text):
    """[its parts, start, end] for each run in a text that can be base64, over all its lines."""
    out, last, going = [], None, []                     # where a line ends that is long enough to go on in the next one, and in which runs
    for m in BASE64.finditer(text):
        part = m.group()
        if last is not None and BETWEEN.fullmatch(text, last, m.start()):
            parts, start, end = going[0]
            if len(parts) == 1 and len(parts[0]) < len(part):           # so that may have been all of it
                out.append([[*parts], start, end])
            # and where no line ends, or the next one is longer, another value can start
            fresh = [[[], m.start(), 0]] if len(parts[-1]) < len(part) or '\n' not in text[last:m.start()] else []
            out += fresh
            going = going[:1] + (fresh or going[1:])
            for run in going:
                run[0].append(part)
                run[2] = m.end()
        elif part.lower() != part and (part != part.upper() or re.search('[0-9]', part)):          # base64 of words has both
            going = [[[part], m.start(), m.end()]]
            out += going
        else:
            last = None
            continue
        last = m.end() if len(part) >= 16 else None
    return out


def _base64(signs):
    signs = signs[:-1] if len(signs) % 4 == 1 else signs
    return binascii.a2b_base64(signs + '=' * (-len(signs) % 4))


def _inside(run, data, room):
    """What is packed inside a run of base64, after the name of a folder or the like. `data` is the run, read from each of its first
    four signs on."""
    out, done, shut = [], 0, False
    for m in START.finditer(run):
        some, at = data[m.start() % 4], m.start() // 4 * 3
        if m.start() < done:                            # it is a part of the piece before
            continue
        if some[at:at + 2] in ZIPPED:
            more, end = _streams(some, at, room)
            out += more
            done = m.start() % 4 + end * 4 // 3 if end else done
            if ('', 'cut') in more:
                break
        elif not shut and _shut(some, at):
            shut = True
            out.append(('', 'sealed'))
    return out


def _documents(text):
    """Where each text in RTF in a text starts and ends. What follows one that nothing closes is part of it, up to the next one."""
    begun, closed = [], []
    for m in BRACKET.finditer(text):
        if m.group()[0] == '{':
            begun.append((m.start(), len(m.group()) > 1))
        elif m.group() == '}' and begun:
            start, its = begun.pop()
            if its:
                while closed and closed[-1][0] > start:
                    closed.pop()
                closed.append((start, m.end()))
    at = min((start for start, its in begun if its), default=len(text))
    for start, stop in [*closed, (len(text), len(text))]:
        if at < start:
            yield at, start
        if start < stop:
            yield start, stop
        at = max(at, stop)


def _paragraphs(text, gap, place):
    """(the paragraphs, the place of each) for each text in RTF in a text, with `gap` where a line ends, which counts for nothing there:
    so two words can meet. `place` gives that of a line."""
    at = line = 0
    for start, stop in _documents(text):
        line, at, out, rows = line + text.count('\n', at, start), stop, [], []
        for some in ENDS.split(text[start:stop]):
            some = SURE.sub(_decoded, NUMBER.sub(lambda m: EVEN.sub('\v', chr(int(m[1]) % 65536)) + '\n' * m.group().count('\n'), some))
            parts = CONTROL.sub(lambda m: ' ' if m[1] or m[2] else m[3] or '\n' * (m.group() == '\n'), some).split('\n')
            out.append(gap.join(parts))
            rows.append(_row(parts, [place(n) for n in range(line, line + len(parts))], len(gap)))
            line += len(parts) - 1
        yield '\n'.join(out), rows


def _row(parts, places, gap=0):
    """The place of a line of a reading that is made of these parts, which come from one line after the other: the first and the last one,
    and where each starts in it."""
    starts = accumulate((len(x) + gap for x in parts[:-1]), initial=0)
    return min(x[0] for x in places), max(x[1] for x in places), [(at, *x[:2]) for at, x in zip(starts, places)]


def _signed(m):
    """The lines of a patch, with a space for each sign. But base64 has a `+` of its own: then the line before them has none and is as long.
    What is packed never starts with one."""
    before = m.string[m.string.rfind('\n', 0, m.start() - 1) + 1:m.start() - 1] if m.start() else ''
    return m.group() if WHOLE.fullmatch(before) and len(before) == m.group().index('\n') else re.sub('^[+-]', ' ', m.group(), flags=re.M)


def _together(said, apart, ends, place, sign='='):
    """The place of each line of a text in which some lines were put together, where `apart` is the same text without that, and with the
    `sign` at the end of a line that goes on."""
    out, others = [], apart.split('\n')
    for n, row in enumerate(said.split('\n')):
        last = ends.get(n, n)
        if last == n:
            out.append(place(n))
            continue
        places, parts = [place(k) for k in range(n, last + 1)], [x.removesuffix(sign) for x in others[n:last]]
        start = ''.join(parts)
        rest = row[len(start):]
        if row.startswith(start) and others[last].startswith(rest):
            out.append(_row([*parts, rest], places))
            others[n + 1:last + 1] = [''] * (last - n - 1) + [others[last][len(rest):]]        # the next one starts behind it
        else:                                           # a sign has a part in two of them
            out.append(_place(places, 0, last - n))
    return out


def _packed(text, room, inner=False):
    """(text, its kind, its first and last line, and (where it starts in the text, its first and last line) for each part of which that
    is known) for what is written in base64 or as numbers, by tens or on the base 16. In an `inner` text, each line stood in another
    place, so it is also read alone."""
    if inner and '\n' in text:
        return _packed(text.replace('\n', '\n;'), room) + _packed(text, room)
    found, text = [], re.sub(r'\\[nrt]', '  ', text)        # one string can hold all its lines
    text = PATCHED.sub(_signed, text)
    for parts, start, end in _runs(text):
        signs, rest, have = ''.join(parts), LAST.match(text, end) if len(parts[-1]) >= 16 else None, {}
        for all_of_it, stop in ((signs, end), (signs + rest[1], rest.end())) if rest else ((signs, end),):
            plain, before = all_of_it.translate(ALPHABET), text[max(0, start - 40):start]
            file = 'shown' if SHOWN_THERE.search(before) else before.rstrip().endswith(ADDRESS)
            data = [_base64(plain[n:]) for n in range(4)]           # others may stand before
            more = [x for n, some in enumerate(data) for x in _said(some, room, n == 0 or plain[n - 1] in '+/', n == 0 and file)]
            more += _inside(all_of_it, data, room)
            for said, kind in more:                     # the short line at the end can be another text, and then it is new alone
                part = len(said) if said in have else max((len(x) - n for x in have for n in range(4) if said.startswith(x[:len(x) - n])), default=0)
                found.append((said, kind, start, stop, [(0, start, end), (part, start, stop)] if part else []))
            have = dict.fromkeys(x for x, _ in more if x)
    for m in DUMP.finditer(text):
        found += _dumped(m, room)
    for m in HEX.finditer(DUMP.sub(lambda m: re.sub(r'\S', ' ', m.group()) if _width(m) else m.group(), text)):
        digits = re.sub(r'0x|[\s,:+]', '', m.group())
        # another number can stand before it, as in `base64,`
        alone = [digits[2:]] * (not m.group()[2:3].isalnum()) + [x for x in LONG.findall(m.group()) if x != digits]
        found += [(*said, *_span(m)) for x in (digits, *alone) for n in (0, 1) for said in _said(bytes.fromhex(x[n:n + (len(x) - n) // 2 * 2]), room)]
    rows = [(bytes(map(int, re.findall(r'\d+', m.group()))), _span(m)) for form in (TENS, BYTES) for m in form.finditer(text)]
    # a table of small numbers can start like a picture
    found += [(*said, *span) for row, span in rows if len(row) > 5 for said in _said(row, room) if said[1] != 'sealed' or max(row) > 127]
    for m in DRAWN.finditer(text):
        some, end, why = _unzip(_base64(m[1].translate(DRAWS)), 0, room, -15)
        said = _text(some) if end or why else None
        found += [(*x, *_span(m)) for x in ([(said, 'text')] if said else []) + ([('', why)] if why else [])]
    # one sign again and again says nothing. A row of 3s on the base 16 is one again, and that has no end
    found = [x for x in found if not x[0] or len(set(x[0])) > 1]
    ends = [m.start() for m in re.finditer('\n', text)] if found else []
    return [(EVEN.sub('\v', said), kind, *(bisect_left(ends, x) for x in (start, end)), _even(said, parts, ends)) for said, kind, start, end, parts in found]


def _even(said, parts, ends):
    """The parts of a text once each end of a line in it is one sign."""
    cuts, places = [0, *(x for x, *_ in parts)], [[bisect_left(ends, x) for x in its] for _, *its in parts]
    return [(at, *its) for at, its in zip(accumulate(len(EVEN.sub('\v', said[a:b])) for a, b in pairwise(cuts)), places)]


def _width(m):
    """How many bytes each row of a dump has, as their places say on the base 16, 10 or 8. None where they say something else."""
    rows, sizes = ROW.findall(m.group()), []
    most = len(re.sub(r'\s', '', rows[0][1])) // 2       # the signs behind them can look like half as many more
    for base in (16, 10, 8) if len(rows) > 1 else ():
        with suppress(ValueError):
            steps = {int(b, base) - int(a, base) for (a, _), (b, _) in pairwise(rows)}
            sizes += [x for x in steps if len(steps) == 1 and x <= most <= 1.5 * x]
    return max(sizes, default=None if len(rows) > 1 else most)


def _dumped(m, room):
    """The same for the rows of a dump, each with its own place. What follows the bytes of a row is a text. In words of two or four bytes,
    the last one can stand first."""
    out, rows, size = [], [*ROW.finditer(m.group())], _width(m) or 16
    signs = [x[2].split() for x in rows]
    word = len(signs[0][0])
    ways = [str] + [lambda x: ''.join(re.findall('..', x)[::-1])] * (word in (4, 8) and all(len(x) == word for row in signs[:-1] for x in row[:2 * size // word]))
    for way in ways:
        parts = [bytes.fromhex(''.join(map(way, row)))[:size] for row in signs]
        data, starts = b''.join(parts), [*accumulate((len(FIRST.findall(x)) for x in parts[:-1]), initial=0)]
        for said, kind in _said(data, room):
            if kind == 'sealed' and len(data) <= FEW:   # each of its bytes can be read here
                continue
            at = data.find(said.encode('utf-8', 'surrogatepass')) if said and len(said) * 2 > len(data) else -1
            before = len(FIRST.findall(data[:max(at, 0)]))
            its = [(max(0, start - before), *[m.start() + x.start()] * 2) for start, x in zip(starts, rows)] if at >= 0 else []
            out.append((said, kind, m.start(), m.end() - 1, its))
    return out


def _span(m):
    return m.start(), m.start() + len(m.group().rstrip(' \t\n\v,')), []


def _placed(found, lines):
    """(text, its kind, its place) for what is packed in these lines of a reading."""
    place = lru_cache(None)(partial(_place, lines))     # a large file can give very many texts, all from the same lines
    return [(said, kind, (*place(*its), [(at, *place(*x)) for at, *x in parts]) if parts else place(*its)) for said, kind, *its, parts in found]


def _at(lines, n):
    return (n + 1, n + 1) if lines is None else lines[n][:2]


def _place(lines, first, last):
    """The first and the last line of the text that these lines of a reading come from. What was packed is not in the same order there."""
    rows = [(first + 1, last + 1)] if lines is None else lines[first:last + 1]
    return min(x[0] for x in rows), max(x[1] for x in rows)


def _patched(text, room):
    """The same for the files that are no text in a patch."""
    found, line, at = [], 0, 0
    for m in PATCH.finditer(text) if 'GIT binary patch' in text else ():
        said = [('', 'sealed')]
        if m[1] == 'literal':                           # else it says only what changed in the file
            try:
                data = b''.join(base64.b85decode(x[1:])[:LENGTHS.index(x[0]) + 1] for x in m[2].split())
            except ValueError:
                data = b'\xff'
            some, end, why = _unzip(data, 0, room)
            said = [('', why or 'sealed')] * (end is None or bool(some and _text(some) is None)) + (list(_said(some, room, file=True)) if some else [])
        line, at = line + text.count('\n', at, m.start()), m.start()
        found += [(EVEN.sub('\v', some), kind, line, line + m.group().count('\n') - 1, []) for some, kind in dict.fromkeys(said)]
    return found


PRINTED = re.compile('[\t -~]{8,}')


def strings(text, pattern=PRINTED):
    """(what can be read in the text that other data gives, one piece on each line, and the lines of these)."""
    found, at, line, last = [], [], 1, 0
    for m in pattern.finditer(text):
        line, last = line + text.count('\n', last, m.start()), m.start()
        found.append(m.group())
        at.append((line, line))
    return '\n'.join(found), at


def readings(text):
    """(text, kind, lines) for each way to read a text: as it is, with each sign as itself, without marks, and what is packed in it.
    `lines` gives the first and the last line of the text for each line of a reading, with where each of them starts in one that is made
    of several, or is None where they are the same. The kind
    is `text`, `joined` or `broken` for what stood apart, `data` for what stands among other bytes, or without a text `sealed`, where
    nobody can look, or `cut`, where it is too much."""
    lines, more, most = None, [], max(LARGE, 10 * len(text))
    room = [most, LARGE + 20 * len(text)]
    if '\x1b$' in text and text.isascii():              # as mails in Japanese write it
        more = ['\n'.join(re.sub('[\r\n]', ' ', x.encode().decode('iso2022_jp_2', 'replace')) for x in text.split('\n'))]
    for _ in range(INNER + 1):
        (plain, ends, unsure), left, own, whose, have = _plain(text), [*room], lines, partial(_at, lines), {text}
        if ends:                                        # a line there can hold a part of the next ones
            cut = _plain(text, join=False)[0]
            own = _together(plain, cut, ends, whose)
        for one in (text, *more):
            yield one, 'text', lines
        # what the last of these says beside it can also be something else, so nothing is read in this way alone
        for change in (str, _bare, *[_accented] * ('\\' in plain)):
            one = change(plain)
            if one not in have:
                have.add(one)
                yield one, 'text', _together(one, change(cut), ends, whose) if ends and change is not str else own
        if '{\\rtf' in plain:
            for one, gap in dict.fromkeys(((text, ''), (text, ' '), (GOES_ON.sub(_joined, text), ''), (plain, ''))):
                for some, rows in _paragraphs(one, gap, whose if one is text else partial(_at, own)):
                    yield some, 'text', rows
        bare = _bare(plain)
        yield from _united(*_divided(bare, _together(bare, _bare(cut), ends, whose) if ends else own))
        if ends:                                        # and where such a sign says nothing, as in the line under a title
            yield from _united(*_divided(_bare(cut), lines))
        some, rows = _divided(text, lines)
        found = _placed(_packed(plain, room, lines is not None), own) + _placed(_patched(some, room), rows)
        if unsure:                                      # so it is read as it is there too
            apart = _plain(text, sure=True)[0]
            some, rows = _changed(plain, apart)
            for one in dict.fromkeys((some, _bare(some))):
                yield one, 'text', [_place(lines, n, n) for n in rows]
            both = [*_placed([x for one in dict.fromkeys((text, apart)) for x in _packed(one, left, lines is not None)], lines), *found]
            found = [*{(said, kind, place[0]): (said, kind, place) for said, kind, place in reversed(both)}.values()][::-1]
            room = [*map(min, room, left)]
        for kind in ('data', 'sealed', 'cut', 'text'):
            some = [x for x in found if x[1] == kind]
            text, more = '\n'.join(said for said, *_ in some), []
            place = [x for *_, x in some]
            if some and kind != 'text':
                yield text, kind, place
        if not some:
            return
        lines = place
    yield '', 'cut', [x[:2] for x in lines]
