"""Kinds: what each item of a message says it is.

A message is cut into items at its headings, and an item may declare its kind with a tag. How a heading and a tag are
written is a setting (`Tagging`): the core knows no syntax of its own, so with no tag syntax set no item declares a kind.
Kinds inferred where none is declared come later, with the planner (V9). No input or output."""
import re
from dataclasses import dataclass
from functools import lru_cache


ATX = r' {0,3}#{1,6}[ \t]+(?P<heading>[^\n]*)'         # a Markdown heading, the default; its closing run of
#                                                          `#`, after a space, is taken off in _words
FENCE = re.compile(r'[ ]{0,3}(`{3,}|~{3,})')
MOST = 2_000                                               # items in one part; a part with more is refused (ItemsError)


class TaggingError(ValueError):
    """A heading or tag syntax that cannot be used."""


class ItemsError(ValueError):
    """A part cut into more than MOST items: the items past it would be held to no type, so the check cannot be done."""


@dataclass(frozen=True, slots=True)
class Tagging:
    """How the items of a message are told apart, and how one says what it is. `heading` matches a whole line that starts
    an item, with a group `heading` for its words. `tag` is found in an item's heading, or in its first line where it has
    none, with a group `kind` for the kind it names; the tag is then left out of the heading. An empty `tag` declares
    nothing. Lines inside fenced code start no item."""
    tag: str = ''
    heading: str = ATX


@dataclass(frozen=True, slots=True)
class Item:
    """A part of a message: the part it is in, its heading (empty for what comes before the first one), the kind its tag
    declares (empty where none is), its text, and where that text is in the part's text, from `start` up to `end`."""
    part: str
    heading: str
    kind: str
    text: str
    start: int
    end: int


@lru_cache(maxsize=64)
def compiled(tagging):
    """The two patterns of a tagging, checked. TaggingError where one is no pattern or lacks its group."""
    out = []
    for name, text, group in (('heading', tagging.heading, 'heading'), ('tag', tagging.tag, 'kind')):
        if name == 'tag' and not text:
            out.append(None)
            continue
        try:
            p = re.compile(text)
        except re.error as e:
            raise TaggingError('%s: %r is no pattern: %s' % (name, text, e)) from e
        if group not in p.groupindex:
            raise TaggingError('%s: %r has no group (?P<%s>...)' % (name, text, group))
        out.append(p)
    return tuple(out)


def _keep(text):
    """The lines of a text with their ends, cut at `\n` alone: a form feed or a line separator is inside a line."""
    at = 0
    while at < len(text):
        nl = text.find('\n', at)
        end = len(text) if nl < 0 else nl + 1
        yield text[at:end]
        at = end


def _words(words, markdown):
    """A heading's words, without the closing run of `#` that Markdown allows after a space (default syntax only)."""
    if not markdown:
        return words
    w = words.rstrip(' \t')
    bare = w.rstrip('#')
    if bare != w and (not bare or bare[-1] in ' \t'):
        w = bare.rstrip(' \t')
    return w


def _starts(text, heading):
    """Where each item after the first starts, and its heading's words: the lines that match `heading`, outside fences."""
    fence, at = '', 0
    for line in _keep(text):
        bare = line[:-1] if line.endswith('\n') else line
        bare = bare[:-1] if bare.endswith('\r') else bare
        f = FENCE.match(bare)
        if fence:
            if f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence) and not bare[f.end():].strip():
                fence = ''
        elif f and not (f.group(1)[0] == '`' and '`' in bare[f.end():]):   # a backtick fence's words hold no backtick
            fence = f.group(1)
        else:
            m = heading.fullmatch(bare)
            if m:
                yield at, _words(m.group('heading') or '', heading.pattern == ATX)
        at += len(line)


def _declared(words, tag):
    """The kind that a tag in these words names, and the words without the tag."""
    if tag is None:
        return '', words
    m = tag.search(words)
    if not m:
        return '', words
    return m.group('kind') or '', (words[:m.start()] + words[m.end():]).strip()


def items(part, tagging=Tagging()):
    """The items of one part, in order. Text before the first heading is an item with no heading, where there is any."""
    heading, tag = compiled(tagging)
    text = part.text
    cuts = []
    for c in _starts(text, heading):
        if len(cuts) == MOST:              # a cap while reading; the text before the first heading is counted below
            raise ItemsError('part %s: more than %d items; those past them would be held to no type' % (part.name, MOST))
        cuts.append(c)
    if not cuts or cuts[0][0] > 0:
        cuts.insert(0, (0, None))
    out = []
    for n, (start, words) in enumerate(cuts):
        end = cuts[n + 1][0] if n + 1 < len(cuts) else len(text)
        body = text[start:end]
        if words is None:
            if not body.strip():
                continue
            first = body.lstrip().split('\n', 1)[0]
            kind, _ = _declared(first, tag)
            words = ''
        else:
            kind, words = _declared(words, tag)
        out.append(Item(part.name, words, kind, body, start, end))
    if len(out) > MOST:                    # the text before the first heading is an item too
        raise ItemsError('part %s: more than %d items; those past them would be held to no type' % (part.name, MOST))
    return tuple(out)


def of_input(i, tagging=Tagging(), kinds=('message',)):
    """The items of every part of an input whose kind is among `kinds`: by default the messages."""
    return tuple(item for p in i.parts if p.kind in kinds for item in items(p, tagging))


__all__ = ['Item', 'ItemsError', 'Tagging', 'TaggingError', 'compiled', 'items', 'of_input']
