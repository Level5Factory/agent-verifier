"""A term in a message or a name as another encoding writes it. Git takes each byte of a message that is no UTF-8 for a letter of Latin-1
and writes that in UTF-8, so nothing says afterwards that it was another encoding. The core reads such a name in the same way."""
import re
import unicodedata
from bisect import bisect_left, bisect_right
from functools import lru_cache
from operator import itemgetter

# those that write plain letters as ASCII does: first the ones that take two bytes for a sign
WIDE = 'big5hkscs cp932 cp949 cp950 euc_jis_2004 euc_jp gb18030 johab shift_jis_2004'.split()
CODES = WIDE + ('cp437 cp720 cp737 cp775 cp850 cp852 cp855 cp856 cp857 cp858 cp860 cp861 cp862 cp863 cp865 cp866 cp869 cp874 cp1006 cp1125 cp1250 cp1251 '
                'cp1252 cp1253 cp1254 cp1255 cp1256 cp1257 iso8859_2 iso8859_3 iso8859_4 iso8859_5 iso8859_6 iso8859_7 iso8859_8 iso8859_9 '
                'iso8859_10 iso8859_11 iso8859_13 iso8859_14 iso8859_15 iso8859_16 koi8_r koi8_t koi8_u kz1048 mac_croatian mac_cyrillic mac_greek '
                'mac_iceland mac_latin2 mac_roman mac_romanian mac_turkish ptcp154').split()
# a letter of UTF-8, byte by byte
LETTER = re.compile('[\xc2-\xdf][\x80-\xbf]|\xe0[\xa0-\xbf][\x80-\xbf]|[\xe1-\xec\xee\xef][\x80-\xbf]{2}|\xed[\x80-\x9f][\x80-\xbf]|'
                    '\xf0[\x90-\xbf][\x80-\xbf]{2}|[\xf1-\xf3][\x80-\xbf]{3}|\xf4[\x80-\x8f][\x80-\xbf]{2}')
PAIR = re.compile('[\xc2\xc3][\x80-\xbf]')              # two bytes that are good UTF-8 by accident: git leaves them, and they are one letter
HIGH = ''.join(map(chr, range(128, 256)))              # the first 64 go on with a letter in UTF-8
BESIDE = '\xa0\xab\xbb'                 # a space or a quote beside a word in good UTF-8
EASTERN = re.compile('HIRAGANA|KATAKANA.*|HANGUL|IDEOGRAPHIC')            # they stand side by side in one text
SPACES = '\u3000\u30fb\uff0d\u2010\u2013\u2014\u2015\u3001\uff0c\uff0f\uff3f'            # what stands between two words in Chinese or Japanese
# and in ASCII, but not the end of a sentence
BETWEEN = r'[\0-\x20"-\-/:<->@\[-`{-\x7f]|[.!?;](?!["\')\]]{0,3}\s)'


def written(term):
    """[some signs of it, a pattern] for each way in which another encoding writes a term, as it stands or in small or large letters."""
    out, words = {}, ''.join(' ' if unicodedata.category(x)[0] in 'ZPSC' else x for x in term).split()
    forms = [words, [' '.join(words).capitalize()], *([form(x) for x in words] for form in (str.lower, str.upper, str.capitalize))]
    for some in {' '.join(x): None for x in forms} if words and not term.isascii() else ():
        for code in CODES:
            try:
                data = [word.encode(code).decode('latin-1') for word in some.split()]
            except UnicodeEncodeError:
                continue
            said = [PAIR.sub(_letter, x) for x in data]
            if said != some.split() and not _usual(''.join(data)):
                out[_pattern(some, said, code)] = max((x[1:-1] for x in said), key=len)
    return [(few, pattern) for pattern, few in out.items()]


def _usual(data):
    """Whether these bytes are so few that they come together by accident, or are a word of another language that has one such letter."""
    high = [x for x in data if x > '\x7f']
    return len(data) < 4 and len(high) < 3 or len(data) < 5 and len(high) == 1 and high[0] > '\x9f'


def bytewise(text):
    """The text with each byte of a sign that is no letter of Latin-1 as one, as such a sign can be bytes of another encoding, too.
    In the name of a file, the core writes a byte that is no UTF-8 as `\\xd1` where it reads a change."""
    text = re.sub(r'\\x([89a-f][0-9a-f])', lambda m: chr(int(m[1], 16)), text)
    return re.sub('[^\0-\xff]+', lambda m: m[0].encode('utf-8', 'replace').decode('latin-1'), text)


def another(text, start, end):
    """Whether what stands at this place in a text of `bytewise` is good UTF-8, and so no term in another encoding."""
    spans, held = _rows(text)
    first, stop = bisect_right(spans, start, key=itemgetter(1)), bisect_left(spans, end, key=itemgetter(0))
    for n in range(first, stop):
        if n not in held:
            rest, letters = LETTER.subn('', text[slice(*spans[n])])
            held[n] = letters, len(rest) - sum(map(rest.count, BESIDE))
    letters, lone = (sum(held[n][x] for n in range(first, stop)) for x in (0, 1))
    if lone * 4 > letters:                              # in UTF-8 hardly a sign beside a letter is one byte, such as the one for times
        return False
    if letters > 9:                                     # so many are no accident
        return True
    a, b = min(start, spans[first][0]), max(end, spans[stop - 1][1])
    here = [m for m in LETTER.finditer(text, a, b) if m.start() < end and m.end() > start]
    if not here or not LETTER.sub('', text[min(start, here[0].start()):max(end, here[-1].end())]).isascii():
        return False
    said = ''.join(m[0] for m in here).encode('latin-1').decode()
    if len(said) == 1:
        return said.isalpha() or letters > 1
    # by accident, letters of several scripts stand side by side, or of none
    scripts = {EASTERN.sub('CJK', unicodedata.name(x, '').split(' ')[0]) for x in said if unicodedata.category(x)[0] in 'LMC'}
    return len(scripts) == 1 and '' not in scripts and (b - a > end - start or max(said) > '\u07ff')


@lru_cache(1)
def _rows(text):
    """Where each row of bytes above 127 stands in a text, and a place to keep how many letters it holds in UTF-8, and how many bytes else."""
    return [m.span() for m in re.finditer('[\x80-\xff]+', text)], {}


def _pattern(some, said, code):
    """Where a script has no capitals, words stand side by side. Else no other letter can stand beside the term."""
    (letters, signs), (first, last) = _signs(code), (x.isdigit() or x.lower() != x.upper() for x in (some[0], some[-1]))
    words = [re.escape(x) for x in said]
    # a byte that goes on with a letter in UTF-8 is one letter with the C2 or C3 before it, as in `PAIR`
    if said[-1][-1] in '\xc2\xc3':
        beside = [chr(ord(x) + 64 * (said[-1][-1] == '\xc3')) for x in HIGH[:64] if not last or x not in letters]
        words[-1] = '%s(?:%s%s|(?=[%s]))' % (words[-1][:-1], words[-1][-1], '(?![%s])' % letters if last else '', ''.join(beside))
    elif last:
        words[-1] += '(?![%s])' % letters
    if first:                                           # the last byte of a sign before it can look like a letter
        words[0] = ('(?:(?<![%s])|(?<=[\x81-\xfe][%s]))' if code in WIDE else '(?<![%s])').replace('%s', letters) + words[0]
    elif '\x80' <= said[0][0] < '\xc0':
        words[0] = '[%s%s]' % (said[0][0], chr(ord(said[0][0]) + 64)) + words[0][len(re.escape(said[0][0])):]
    return ('(?:%s|%s){0,60}?' % (BETWEEN, signs)).join(words)


def _letter(m):
    return chr(ord(m[0][1]) + 64 * (m[0][0] == '\xc3'))


@lru_cache
def _signs(code):
    """The letters that go on with a word, for a pattern, and one for the signs that divide two."""
    one = {x: x.encode('latin-1').decode(code, 'ignore') for x in HIGH}
    wide = [re.escape(PAIR.sub(_letter, x.encode(code, 'ignore').decode('latin-1'))) for x in SPACES]
    signs = [x for x, said in one.items() if said and unicodedata.category(said)[0] in 'ZPS']
    return '0-9A-Za-z' + ''.join(x for x, said in one.items() if said.isalnum()), '|'.join(filter(None, [*wide] if code in WIDE else ['[%s]' % ''.join(signs)] if signs else ['(?!)']))
