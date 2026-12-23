"""A unified diff, as `diff -u` or a version control tool writes it, read into the parts of a change.

A diff shows only the lines around what changed. So that a finding's line number is the file's own, each part's text
holds the new side's lines at their own numbers, and the lines the diff does not show are empty; `before` holds the old
side the same way. A file the diff creates has no `before`, and one it deletes has empty text. A file shown only as
binary goes to `unread`."""
import re

from agent_verifier.model import Input, Part

HUNK = re.compile(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')
ESCAPES = {'a': '\a', 'b': '\b', 't': '\t', 'n': '\n', 'v': '\v', 'f': '\f', 'r': '\r', '"': '"', '\\': '\\'}
MOST_LINES = 1_000_000                                      # the highest line number a hunk may name


class DiffError(ValueError):
    """A diff that cannot be read: a hunk that does not add up, or one outside any file."""


def _path(text):
    """A path as a diff names it: quoted with escapes where it has unusual signs, and with its `a/` or `b/`."""
    text = text.split('\t', 1)[0]
    if text.startswith('"') and text.endswith('"') and len(text) > 1:
        out, raw, i = bytearray(), text[1:-1], 0
        while i < len(raw):
            c = raw[i]
            if c == '\\' and i + 1 < len(raw):
                nxt = raw[i + 1]
                if nxt in '01234567':
                    j = i + 1
                    while j < len(raw) and j < i + 4 and raw[j] in '01234567':
                        j += 1
                    out.append(int(raw[i + 1:j], 8) & 0xFF)
                    i = j
                    continue
                out.extend(ESCAPES.get(nxt, nxt).encode())
                i += 2
                continue
            out.extend(c.encode())
            i += 1
        text = out.decode('utf-8', 'replace')
    if text == '/dev/null':
        return None
    return text[2:] if text[:2] in ('a/', 'b/') else text


def _placed(lines):
    """Lines at their numbers, the ones not shown empty."""
    if not lines:
        return ''
    top = max(lines)
    return '\n'.join(lines.get(n, '') for n in range(1, top + 1)) + '\n'


class _File:
    def __init__(self, old, new):
        self.old, self.new, self.binary = old, new, False
        self.olds, self.news = {}, {}

    def part(self):
        name = self.new or self.old
        before = None if self.old is None else _placed(self.olds)
        text = '' if self.new is None else _placed(self.news)
        return Part(name, text, 'file', before)


def parts(text):
    """The parts of the files a diff changes, in its order, and the names of those it shows only as binary."""
    files, f, hunk = [], None, None
    pending_old = None
    for n, line in enumerate(text.splitlines(), 1):
        if hunk is not None:
            o, olast, new, nlast = hunk
            if o > olast and new > nlast:
                hunk = None
                if line[:1] in ('+', '-', ' ') and line[:4] not in ('--- ', '+++ '):
                    raise DiffError('line %d: the hunk has more lines than its header says' % n)
            elif line.startswith('\\'):
                continue
            else:
                sign, body = line[:1], line[1:]
                if sign == ' ' or line == '':
                    f.olds[o], f.news[new] = body, body
                    hunk = (o + 1, olast, new + 1, nlast)
                elif sign == '-':
                    f.olds[o] = body
                    hunk = (o + 1, olast, new, nlast)
                elif sign == '+':
                    f.news[new] = body
                    hunk = (o, olast, new + 1, nlast)
                else:
                    raise DiffError('line %d: the hunk ends early; it still owes %d old and %d new line(s)'
                                    % (n, olast - o + 1, nlast - new + 1))
                if hunk[0] > olast + 1 or hunk[2] > nlast + 1:
                    raise DiffError('line %d: the hunk has more lines than its header says' % n)
                continue
        if line.startswith('diff --git '):
            f = None
            pending_old = None
        elif line.startswith('--- '):
            pending_old = line[4:]
        elif line.startswith('+++ ') and pending_old is not None:
            f = _File(_path(pending_old), _path(line[4:]))
            if f.old is None and f.new is None:
                raise DiffError('line %d: a file that is neither before nor after' % n)
            files.append(f)
            pending_old = None
        elif line.startswith('Binary files ') and line.endswith(' differ'):
            m = re.fullmatch(r'Binary files (.+) and (.+) differ', line)
            if m:
                f = _File(_path(m.group(1)), _path(m.group(2)))
                f.binary = True
                files.append(f)
                f = None
        elif line.startswith('@@'):
            m = HUNK.match(line)
            if not m or f is None:
                raise DiffError('line %d: a hunk outside any file' % n if m else 'line %d: a hunk header that cannot be read' % n)
            os_, oc, ns, nc = (int(g) if g is not None else None for g in m.groups())
            oc = 1 if oc is None else oc
            nc = 1 if nc is None else nc
            if max(os_ + oc, ns + nc) > MOST_LINES:
                raise DiffError('line %d: the hunk names a line past %d' % (n, MOST_LINES))
            o0 = os_ if oc else os_ + 1
            n0 = ns if nc else ns + 1
            hunk = (o0, o0 + oc - 1, n0, n0 + nc - 1)
    if hunk is not None:
        o, olast, new, nlast = hunk
        if o <= olast or new <= nlast:
            raise DiffError('the diff ends inside a hunk; it still owes %d old and %d new line(s)'
                            % (max(0, olast - o + 1), max(0, nlast - new + 1)))
    out = tuple(x.part() for x in files if not x.binary)
    unread = tuple(x.new or x.old for x in files if x.binary)
    return out, unread


def change(text, **fields):
    """The input of the surface `change` that a diff stands for. Further fields of the input may be given by name."""
    found, unread = parts(text)
    tree = frozenset(p.name for p in found) | frozenset(unread)
    return Input('change', found, tree=tree, unread=unread, **fields)
