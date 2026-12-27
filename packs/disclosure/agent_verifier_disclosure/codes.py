"""A term as another encoding writes it, in a text that does not say which one it is in. Git makes each byte of a message that is no UTF-8
into the letter that it stands for in Latin-1, and the core reads the names and the texts of files in the same way."""
import codecs
import re
from contextlib import suppress
from functools import lru_cache

# those that write plain letters as ASCII does
CODES = ('big5hkscs cp437 cp720 cp737 cp775 cp850 cp852 cp855 cp856 cp857 cp858 cp860 cp861 cp862 cp863 cp864 cp865 cp866 cp869 cp874 cp932 cp949 cp950 cp1006 '
         'cp1125 cp1250 cp1251 cp1252 cp1253 cp1254 cp1255 cp1256 cp1257 cp1258 euc_jis_2004 euc_jp gb18030 hp_roman8 iso8859_2 iso8859_3 iso8859_4 iso8859_5 '
         'iso8859_6 iso8859_7 iso8859_8 iso8859_9 iso8859_10 iso8859_11 iso8859_13 iso8859_14 iso8859_15 iso8859_16 johab koi8_r koi8_t koi8_u kz1048 '
         'mac_croatian mac_cyrillic mac_greek mac_iceland mac_latin2 mac_roman mac_romanian mac_turkish ptcp154 shift_jis_2004').split()
PAIR = re.compile('[\xc2\xc3][\x80-\xbf]')              # two of its bytes that are good UTF-8 by accident: git leaves them, and they are one letter
NEAR = 2_000                            # how many signs around a term say whether all of it is good UTF-8
HIGH = ''.join(map(chr, range(128, 256)))              # the first 64 go on with a letter in UTF-8
GAP = r'[\0-/:-@\[-`{-\x7f]{0,60}?'                     # what can stand between two words of a term


def written(term):
    """[some signs of it, a pattern] for each way in which another encoding writes a term, as it stands or in small or large letters."""
    out, words = {}, re.findall('[0-9A-Za-z\x80-\U0010ffff]+', term)
    for some in dict.fromkeys(tuple(map(form, words)) for form in (str, str.lower, str.upper, str.capitalize)):
        for code in () if term.isascii() else CODES:
            with suppress(UnicodeEncodeError):
                said = [word.encode(code).decode('latin-1') for word in some]
                size = len(''.join(said))
                if said != [*some] and size > 2 + any(x < '\x80' for word in said for x in word):         # a few bytes come together by accident
                    pattern = _pattern(said, *(_beside(x, code) for x in (some[0][0], some[-1][-1])))
                    out[pattern] = max((x[1:-1] for word in said for x in PAIR.split(word)), key=len)
    return [(few, pattern) for pattern, few in out.items()]


def bytewise(text):
    """The text with each byte of a sign that is no letter of Latin-1 as one, as such a sign can be bytes of another encoding, too.
    In the name of a file, the core writes a byte that is no UTF-8 as `\\xd1` where it reads a change."""
    text = re.sub(r'\\x([89a-f][0-9a-f])', lambda m: chr(int(m[1], 16)), text)
    return re.sub('[^\0-\xff]+', lambda m: m[0].encode('utf-8', 'replace').decode('latin-1'), text)


def another(text, start, end):
    """Whether this place in a text of `bytewise` is in the middle of good UTF-8, and so in another word."""
    before, after = text[max(0, start - NEAR):start], text[end:end + NEAR]
    before, after = before[len(before.rstrip(HIGH)):], after[:len(after) - len(after.lstrip(HIGH))]
    first = before.lstrip(HIGH[:64]) if len(before) == NEAR else before             # it can be cut within a letter
    try:
        codecs.getincrementaldecoder('utf-8')().decode((first + text[start:end] + after).encode('latin-1'), len(after) < NEAR)
    except UnicodeDecodeError:
        return False
    return bool(before or after)


def _pattern(said, start, end):
    """`start` and `end` are the letters that can't stand beside it. Where all can, its first or last byte can be one letter with one there."""
    words = []
    for n, word in enumerate(said):
        ways = []
        for x in dict.fromkeys((word, PAIR.sub(_letter, word))):
            first, last = re.escape(x[0]), re.escape(x[1:])
            if n == 0 and not start and '\x80' <= x[0] < '\xc0':
                first = '[%s%s]' % (x[0], chr(ord(x[0]) + 64))
            if n == len(said) - 1 and not end and x[1:] and x[-1] in '\xc2\xc3':
                last = re.escape(x[1:-1]) + '(?:%s|(?=[\x80-\xff]))' % x[-1]
            ways.append(first + last)
        words.append('(?:%s)' % '|'.join(ways))
    return ('(?<![%s])' % start if start else '') + GAP.join(words) + ('(?![%s])' % end if end else '')


def _letter(m):
    return chr(ord(m[0][1]) + 64 * (m[0][0] == '\xc3'))


def _beside(sign, code):
    """The letters that go on with a word, where such a sign is a digit or has capitals. Elsewhere, words stand side by side."""
    return _letters(code) if sign.isdigit() or sign.lower() != sign.upper() else ''


@lru_cache
def _letters(code):
    signs = [chr(n) for n in range(128, 256) if bytes([n]).decode(code, 'ignore').isalnum()]
    return '0-9A-Za-z' + ''.join(signs)
