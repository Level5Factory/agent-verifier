"""How `disclosure` reads a text: in one spelling, and once more with what is written in it in another way."""
import binascii
import html
import re
import unicodedata
import zlib
from bisect import bisect_left

DEPTH = 3                               # how often a text in a text is read, such as a page in base64 in a JSON
# letters that look like Latin ones, or stand for them, beside those that Unicode itself takes for them
LOOKS = dict(zip(
    'авеёікмнорстухѕјһԁԛԝӏьгпАВЕЁІКМНОРСТУХЅЈҺԀԚԜӀ' 'αβεικνορτυχωγηΑΒΕΖΗΙΚΜΝΟΡΤΥΧ' 'օոսհց' 'ɑɡıȷøđłħŧ' 'ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ' '‘’ʼ“”⠀',
    'abeeikmhopctyxsjhdqwlbrnABEEIKMHOPCTYXSJHDQWl' 'abeikvoptuxwynABEZHIKMNOPTYX' 'onuhg' 'agijodlht' 'abcdefghijklmnoprstuvwyz' '\'\'\'"" ', strict=True))
LOOKS |= {'ß': 'ss', 'ẞ': 'SS', 'æ': 'ae', 'Æ': 'AE', 'œ': 'oe', 'Œ': 'OE', 'þ': 'th', 'Ø': 'O', 'Đ': 'D', 'Ł': 'L', '\u3164': '', '\uffa0': '', '\u115f': '', '\u1160': ''}


class _Folded(dict):
    """What stands for each sign, by its number: nothing for one that cannot be seen, and else the plain letter, digit or sign."""

    def __missing__(self, number):
        out = ''
        for sign in unicodedata.normalize('NFKD', chr(number)):
            kind = unicodedata.category(sign)
            if sign.isascii() or sign in LOOKS:
                out += LOOKS.get(sign, sign)
            elif kind not in ('Cf', 'Mn', 'Me'):
                out += '-' if kind == 'Pd' else str(unicodedata.digit(sign, sign.casefold()))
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


FOLDED, LETTERS, BOTH = _Folded(), _Letters(), _Both()


def fold(text):
    """The text with one sign for all that look like it, and without those that cannot be seen. Its lines stay the same."""
    return text if text.isascii() else text.translate(FOLDED)


def letters(text):
    return text.translate(LETTERS)


def folded_letters(text):
    return text.translate(LETTERS if text.isascii() else BOTH)


CODED = re.compile(r'''
    (?:%[0-9A-Fa-f]{2})+ | (?:=[0-9A-F]{2})+ |                                                      # as in an address, and as in a mail
    &(?:\#\d{1,7}|\#[xX][0-9A-Fa-f]{1,6}|[A-Za-z]{2,31});? |                                        # as on a page
    (?:\\{1,4}(?:u[0-9A-Fa-f]{4}|u\{[0-9A-Fa-f]{1,6}\}|U[0-9A-Fa-f]{8}|x[0-9A-Fa-f]{2}|[0-3][0-7]{2}))+ | (?:\\'[0-9a-f]{2})+         # as in code, and in RTF
    ''', re.X)
UNIT = re.compile(r'\\(?:[uU]\{?([0-9A-Fa-f]+)\}?|x(..)|(\d{3}))')
MARK = re.compile(r'''
    <[!?/]?(?:(\w{1,20}+):)?([\w-]{0,40}+)[^<>]{0,2000}+> |             # of a page
    \\(?:(?:bf|it|tt|em|rm|sc|sf|sl|ul|cf|fs|par|plain|[bif])-?\d{0,4}(?![A-Za-z0-9])[ ]? | [A-Za-z]{2,20}\*?\{ | -) |      # of a text in TeX or RTF
    \\([abefnrstvBW](?:\{[\d,]{1,7}\})?) | \x1b\[[0-?]*[ -/]*[@-~]      # of a program, a pattern or a colored line
    ''', re.X)
GOES_ON = re.compile(r'(?:=\n+(?:(?!=\n)\S)*)+')         # a line of a mail that ends inside a word
WENT_ON = re.compile(r'=(?:\v|(?:\\r)?\\n)')             # and one in a text that is written in a single line
SPREAD = re.compile(r'\)[ ]?-?\d[\d.]{0,9}[ ]?\(')        # a gap between two letters in a PDF
# the marks that can stand inside a word. Any other one ends it, as that of a cell does
INLINE = frozenset('- -- a abbr b bdi bdo big charset cite code color data del dfn em family font i ins kbd mark nobr outline q r rFont rPr s samp scheme '
                   'shadow small span strike strong sub sup sz t time tspan tt u var vertAlign wbr'.split())
APART = frozenset('br cr p tab tbl tc tr'.split())      # and the ones in the files of an office that do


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
    elif said[1] == "'":
        out = bytes.fromhex(said.replace("\\'", '')).decode('cp1252', 'replace')
    else:
        signs = [int(a or b, 16) if a or b else int(c, 8) for a, b, c in UNIT.findall(said)]
        if max(signs) < 256:                            # the bytes of UTF-8, as C and git write them
            out = _bytes(bytes(signs))
        else:
            out = ''.join(chr(n) for n in signs if n < 0x110000).encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')
    return re.sub(r'\r?\n|\r', '\v', out)


def _plain(text):
    """The text with each sign as itself, whatever stood for it. Its lines stay the same."""
    if re.search(r'[%&\\=]', text):
        for _ in range(DEPTH):                          # an address in a page is written twice so
            text, before = WENT_ON.sub('', text), text
            text = GOES_ON.sub(lambda m: re.sub(r'=?\n', '', m.group()) + '\n' * m.group().count('\n'), text)
            text = CODED.sub(_decoded, text)
            if text == before:
                break
    return text


def _space(m):
    said, (kind, name, sign) = m.group(), m.groups()
    if name is None:
        return ' ' if sign else '\n' * said.count('\n')
    inside = name not in APART if kind in ('w', 'a') else name in INLINE
    return '\n' * said.count('\n') or ' ' * (not inside)


def _bare(text):
    """The text without the marks that stand between its words, or inside them."""
    text = SPREAD.sub('', text) if 'TJ' in text else text
    return MARK.sub(_space, text) if re.search('[\\\\<\x1b]', text) else text


BASE64 = re.compile(r'[A-Za-z0-9+/_-]{8,}|[A-Za-z0-9+/_-]{6,7}=')
HEX = re.compile(r'(?:(?:0x[0-9A-Fa-f]{2}[\s,+]{0,20}|[0-9A-Fa-f]{2}[\s,:+]{0,2})){6,}+[0-9A-Fa-f]?')
TENS = re.compile(r'(?<![\w.])(?:(?:9|1[03]|[3-9]\d|1[01]\d|12[0-6])[\s,+]{1,20}){5,}+(?:(?:[3-9]\d|1[01]\d|12[0-6])(?![\w.]))?')
BETWEEN = re.compile(r'''[\s"'`\\,+>*#|]{1,40}''')      # one line of base64 and the next
LAST = re.compile(BETWEEN.pattern + r'([A-Za-z0-9+/_-]{2,7})(?![A-Za-z0-9+/_-])')          # a short line at its end
TEXT = re.compile(rb'[\t\n\r -~]{6,}|(?:[\t\n\r -~]\0){6,}')                 # what is no accident in other data
ODD = re.compile('[\0-\x08\x0b\x0e-\x1f\x7f-\x9f\ufffd]')           # what no text has
ZIPPED = {b'\x1f\x8b', b'x\x01', b'x\x5e', b'x\x9c', b'x\xda'}               # how data starts that gzip or zlib made smaller
# how pictures start, then archives, and other data that can hold a text
SEALED = re.compile(rb'''\x89PNG|\xff\xd8\xff|GIF8|RIFF....(?:WEBP|WAVE|AVI\x20)|II\*\0|MM\0\*|\0\0[\x01\x02]\0[\x01-\x20]\0|BM....\0{4}|\0\0\0.(?:ftyp|JXL\x20|jP\x20\x20)|\xff\x4f\xff\x51|
    8BPS\0\x01|qoif|DDS\x20|v/1\x01|icns|gimp\x20xcf|AT&TFORM|\xd7\xcd\xc6\x9a |
    PK[\x03\x05]|7z\xbc\xaf|Rar!|BZh\d1AY|\xfd7zXZ|\x28\xb5\x2f\xfd|\x04\x22\x4d\x18|!<arch>|MSCF\0{4}|LZIP|\x5d\0\0[\x01-\x80]\0|\x1f\x9d\x90|xar!|\xed\xab\xee\xdb |
    %PDF|\xd0\xcf\x11\xe0|SQLite\x20format|OggS|ID3[\x02-\x04]|fLaC|\x1a\x45\xdf\xa3|wOF[F2]|OTTO|\0\x01\0\0\0[\x01-\x80]|\x7fELF|\0asm|\xca\xfe\xba\xbe|PAR1''', re.S | re.X)
ADDRESS = 'base64,'                     # what stands before the data in an address that holds a whole file
SMALL, LARGE = 100, 1 << 20             # bytes of a picture that is only a dot, and how much may always come out of what is packed in a text
ALPHABET = str.maketrans('-_', '+/', '=')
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


def _plainly(data, file=False):
    """(what data says, its kind) for the text that it is, or what can be read in it, and for what nobody can look into."""
    text = _text(data)
    if text is not None:
        yield text, 'text'
        return
    if (file or SEALED.match(data)) and len(data) > SMALL:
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
        some, end, _ = _unzip(data, 0, room, -15)
        text = _text(some) if end == len(data) else None
        if text is not None:
            yield text, 'text'
            return
    if at is not None and at < len(data):
        yield from _plainly(data[at:], file)


def _runs(text):
    """[its parts, start, end] for each run in a text that can be base64, over all its lines."""
    out, last = [], None                                # where a line ends that is long enough to go on in the next one
    for m in BASE64.finditer(text):
        part = m.group()
        if last is not None and BETWEEN.fullmatch(text, last, m.start()):
            parts, start, end = out[-1]
            if len(parts) == 1 and len(parts[0]) < len(part):           # so that may have been all of it
                out.append([[*parts], start, end])
            out[-1][0].append(part)
            out[-1][2] = m.end()
        elif part.lower() != part != part.upper():      # base64 of words has both
            out.append([[part], m.start(), m.end()])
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
        elif not shut and SEALED.match(some, at) and len(some) - at > SMALL:
            shut = True
            out.append(('', 'sealed'))
    return out


def _packed(text, room):
    """(text, its kind, its first and last line) for what is written in base64 or as numbers, by tens or on the base 16."""
    found, text = [], text.replace('\\n', '  ').replace('\\r', '  ')         # one string can hold all its lines
    for parts, start, end in _runs(text):
        signs, rest = ''.join(parts), LAST.match(text, end) if len(parts[-1]) >= 16 else None
        for all_of_it, stop in ((signs, end), (signs + rest[1], rest.end())) if rest else ((signs, end),):
            plain, file = all_of_it.translate(ALPHABET), text[max(0, start - 40):start].rstrip().endswith(ADDRESS)
            data = [_base64(plain[n:]) for n in (range(4) if len(signs) > 11 else (0,))]            # others may stand before
            more = [x for n, some in enumerate(data) for x in _said(some, room, n == 0, n == 0 and file)]
            found += [(*said, start, stop) for said in (*more, *(_inside(all_of_it, data, room) if len(data) > 1 else ()))]
    for m in HEX.finditer(text):
        digits = re.sub(r'0x|[\s,:+]', '', m.group())
        found += [(*said, *m.span()) for n in (0, 1) for said in _said(bytes.fromhex(digits[n:n + (len(digits) - n) // 2 * 2]), room)]
    rows = [(bytes(map(int, re.findall(r'\d+', m.group()))), m.span()) for m in TENS.finditer(text)]
    found += [(*said, *span) for row, span in rows if len(row) > 5 for said in _said(row, room)]
    ends = [m.start() for m in re.finditer('\n', text)] if found else []
    return [(re.sub(r'\r?\n|\r', '\v', said), kind, bisect_left(ends, start), bisect_left(ends, end)) for said, kind, start, end in found]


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
    `lines` gives the first and the last line of the text for each line of a reading, or is None where they are the same. The kind
    is `text`, `data` for what stands among other bytes, or without a text `sealed`, where nobody can look, or `cut`, where it is too much."""
    lines, more, most = None, [], max(LARGE, 10 * len(text))
    room = [most, LARGE + 20 * len(text)]
    if '\x1b$' in text and text.isascii():              # as mails in Japanese write it
        more = ['\n'.join(re.sub('[\r\n]', ' ', x.encode().decode('iso2022_jp_2', 'replace')) for x in text.split('\n'))]
    for _ in range(DEPTH + 1):
        plain = _plain(text)
        for one in dict.fromkeys((text, plain, _bare(plain), *more)):
            yield one, 'text', lines
        found = _packed(plain, room)
        if re.search('=[\n\v]', text):                  # that can be the end of a text in base64 too
            found += _packed(text, room)
        for kind in ('data', 'sealed', 'cut', 'text'):
            some = [x for x in found if x[1] == kind]
            text, more = '\n'.join(said for said, *_ in some), []
            place = [(a + 1, b + 1) if lines is None else (lines[a][0], lines[b][1]) for *_, a, b in some]
            if some and kind != 'text':
                yield text, kind, place
        if not some:
            return
        lines = place
