"""A unified diff, as `diff -u` or a version control tool writes it, read into the parts of a change.

A diff shows only the lines around what changed. So that a finding's line number is the file's own, each part's text
holds the new side's lines at their own numbers, and the lines the diff does not show are empty; `before` holds the old
side the same way. A file the diff creates has no `before`, and one it deletes has empty text. A file shown only as
binary, or whose content it does not show (a pure rename or copy, a change of mode alone), goes to `unread`. Lines end
at `\n` alone; a `\r` just before it is taken as the end of a line written with CRLF, and every other sign is content."""
import re

from agent_verifier.model import Input, Part

HUNK = re.compile(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')
ESCAPES = {'a': '\a', 'b': '\b', 't': '\t', 'n': '\n', 'v': '\v', 'f': '\f', 'r': '\r', '"': '"', '\\': '\\'}
MOST_LINES = 1_000_000                                      # the most lines a diff may place, in all its files together


class DiffError(ValueError):
    """A diff that cannot be read: a hunk that does not add up or lies outside any file, or text that holds no diff."""


def _path(text, prefixed=True):
    """A path as a diff names it: quoted with escapes where it has unusual signs, and with its `a/` or `b/` (where
    `prefixed`; the paths of `rename from` and the like have none)."""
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
    return text[2:] if prefixed and text[:2] in ('a/', 'b/') else text


def _placed(lines):
    """Lines at their numbers, the ones not shown empty."""
    if not lines:
        return ''
    top = max(lines)
    return '\n'.join(lines.get(n, '') for n in range(1, top + 1)) + '\n'


def _lines(text):
    """The lines of a text, cut at `\n` alone (a form feed or a line separator is content), each without a `\r` that
    ends it."""
    out = text.split('\n')
    if out and out[-1] == '':
        out.pop()
    return [x[:-1] if x.endswith('\r') else x for x in out]


def _git_names(rest):
    """The two paths of a `diff --git` line, as `(old, new)`."""
    if rest.startswith('"'):
        i = 1
        while i < len(rest) and rest[i] != '"':
            i += 2 if rest[i] == '\\' else 1
        return _path(rest[:i + 1]), _path(rest[i + 1:].strip())
    half = (len(rest) - 5) // 2
    if rest[:2] == 'a/' and rest[2 + half:5 + half] == ' b/' and rest[2:2 + half] == rest[5 + half:]:
        return rest[2:2 + half], rest[2:2 + half]
    cut = rest.rfind(' b/')
    if cut < 0:
        cut = rest.rfind(' "b/')
    if cut < 0:
        return None, None
    return _path(rest[:cut]), _path(rest[cut + 1:])


class _File:
    def __init__(self, old, new):
        self.old, self.new, self.unseen = old, new, False
        self.olds, self.news = {}, {}
        self.top = 0

    def part(self):
        name = self.new or self.old
        before = None if self.old is None else _placed(self.olds)
        text = '' if self.new is None else _placed(self.news)
        return Part(name, text, 'file', before)


class _Section:
    """One `diff --git` section: what its header lines say, and the file it gave, where it gave one."""
    def __init__(self, rest):
        self.old, self.new = _git_names(rest)
        self.created = self.deleted = self.patch = False
        self.file = None

    def names(self):
        return (None if self.created else self.old), (None if self.deleted else self.new)

    def close(self, files):
        """The file of a section that showed no `---`/`+++` pair and no `Binary files` line: an empty file created or
        deleted, or one whose content the diff does not show (a binary patch, a pure rename or copy, a mode)."""
        if self.file is not None or (self.old is None and self.new is None):
            return
        f = _File(*self.names())
        f.unseen = self.patch or not (self.created or self.deleted)
        files.append(f)


def _binary(line, section):
    """The file of a `Binary files A and B differ` line. Inside a `diff --git` section its names are the section's, so a
    name with ` and ` in it is read whole."""
    if section is not None and section.new is not None:
        old, new = section.names()
        if line.startswith('Binary files /dev/null and '):
            old = None
        if line.endswith(' and /dev/null differ'):
            new = None
        return _File(old, new)
    body = line[len('Binary files '):-len(' differ')]
    cuts = [i for i in range(len(body)) if body.startswith(' and ', i)]
    for i in cuts:
        a, b = body[:i], body[i + 5:]
        if (a == '/dev/null' or a.startswith(('a/', '"a/'))) and (b == '/dev/null' or b.startswith(('b/', '"b/'))):
            return _File(_path(a), _path(b))
    m = re.fullmatch(r'(.+) and (.+)', body)
    return _File(_path(m.group(1)), _path(m.group(2))) if m else None


def parts(text):
    """The parts of the files a diff changes, in its order, and the names of those whose content it does not show.
    DiffError where it does not add up, or where text that is not empty holds no diff at all."""
    files = _read(text)
    return tuple(x.part() for x in files if not x.unseen), tuple(x.new or x.old for x in files if x.unseen)


def _read(text):
    """The files of a diff, in its order."""
    files, f, hunk, section = [], None, None, None
    pending_old = None
    total = 0
    for n, line in enumerate(_lines(text), 1):
        if hunk is not None:
            o, olast, new, nlast = hunk
            if o > olast and new > nlast:
                hunk = None
                if line == '-- ':
                    continue                         # the signature that `git format-patch` puts after a patch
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
            if section is not None:
                section.close(files)
            section, f, pending_old = _Section(line[len('diff --git '):]), None, None
        elif section is not None and section.file is None and line.startswith(('rename from ', 'copy from ')):
            section.old = _path(line.split(' ', 2)[2], prefixed=False)
        elif section is not None and section.file is None and line.startswith(('rename to ', 'copy to ')):
            section.new = _path(line.split(' ', 2)[2], prefixed=False)
        elif section is not None and section.file is None and line.startswith('new file mode '):
            section.created = True
        elif section is not None and section.file is None and line.startswith('deleted file mode '):
            section.deleted = True
        elif section is not None and section.file is None and line == 'GIT binary patch':
            section.patch = True
        elif line.startswith('--- '):
            pending_old = line[4:]
        elif line.startswith('+++ ') and pending_old is not None:
            f = _File(_path(pending_old), _path(line[4:]))
            if f.old is None and f.new is None:
                raise DiffError('line %d: a file that is neither before nor after' % n)
            files.append(f)
            if section is not None:
                section.file = f
            pending_old = None
        elif line.startswith('Binary files ') and line.endswith(' differ'):
            b = _binary(line, section)
            if b is not None:
                b.unseen = True
                files.append(b)
                if section is not None:
                    section.file = b
                f = None
        elif line.startswith('@@'):
            m = HUNK.match(line)
            if not m or f is None:
                raise DiffError('line %d: a hunk outside any file' % n if m else 'line %d: a hunk header that cannot be read' % n)
            os_, oc, ns, nc = (int(g) if g is not None else None for g in m.groups())
            oc = 1 if oc is None else oc
            nc = 1 if nc is None else nc
            top = max(os_ + oc, ns + nc)
            if top > f.top:
                total += top - f.top
                f.top = top
            if total > MOST_LINES:
                raise DiffError('line %d: the diff names more than %d lines in all its files' % (n, MOST_LINES))
            o0 = os_ if oc else os_ + 1
            n0 = ns if nc else ns + 1
            hunk = (o0, o0 + oc - 1, n0, n0 + nc - 1)
    if hunk is not None:
        o, olast, new, nlast = hunk
        if o <= olast or new <= nlast:
            raise DiffError('the diff ends inside a hunk; it still owes %d old and %d new line(s)'
                            % (max(0, olast - o + 1), max(0, nlast - new + 1)))
    if section is not None:
        section.close(files)
    if not files and text.strip():
        raise DiffError('nothing in it reads as a unified diff')
    return files


def change(text, **fields):
    """The input of the surface `change` that a diff stands for. Further fields of the input may be given by name.

    A diff lists only the files it changes, so `tree` holds only those that exist after it, as on the surface `commits`:
    a file the diff deletes is not in it, and neither is any file it leaves alone. A check that asks whether a path
    exists in the repository needs the repository's own input (`agent_verifier.edge.repository`)."""
    files = _read(text)
    found = tuple(x.part() for x in files if not x.unseen)
    unread = tuple(x.new or x.old for x in files if x.unseen)
    tree = frozenset(x.new for x in files if x.new is not None)
    return Input('change', found, tree=tree, unread=unread, **fields)
