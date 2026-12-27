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
EMPTY = ('e69de29bb2d1d6434b8b29ae775ad8c2e48c5391',              # git's blob of an empty file, SHA-1
         '473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813')   # and SHA-256
MOST_LINES = 1_000_000                                      # the most lines a diff may place, in all its files together


class DiffError(ValueError):
    """A diff that cannot be read: a hunk that does not add up or lies outside any file, or text that holds no diff."""


def _path(text, prefix=None):
    """A path as a diff names it: quoted with escapes where it has unusual signs, and with its prefix taken off: the given
    one (empty for none, as `git diff --no-prefix` writes, or `i/`, `w/` and the like for `diff.mnemonicPrefix`), or by
    default `a/` or `b/`. The paths of `rename from` and the like have none."""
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
    if prefix is None:
        return text[2:] if text[:2] in ('a/', 'b/') else text
    return text[len(prefix):] if prefix and text.startswith(prefix) else text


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


PREFIXES = (('a/', 'b/'), ('b/', 'a/'), ('i/', 'w/'), ('c/', 'w/'), ('c/', 'i/'), ('o/', 'w/'), ('w/', 'i/'), ('i/', 'o/'))
EPOCH = re.compile(r'\t(1970-01-01|1969-12-31)[ T]')     # the time `diff -N` writes for a file that is not there
PATCH_FROM = re.compile(r'From [0-9a-f]{40} Mon Sep 17 00:00:00 2001$')   # the first line of each `git format-patch` patch
ONE_SIDE = re.compile(r'(File .+ is a .+ while file .+ is a .+|Symbolic links .+ and .+ differ|Common subdirectories: .+ and .+)$')


def _git_names(rest):
    """The two paths of a `diff --git` line and their prefixes, as `(old, new, (old prefix, new prefix))`; the paths are
    None where they cannot be told apart (a rename with no prefixes, whose `rename from` and `rename to` then say)."""
    if rest.startswith('"'):
        i = 1
        while i < len(rest) and rest[i] != '"':
            i += 2 if rest[i] == '\\' else 1
        one, two = rest[:i + 1], rest[i + 1:].strip()
        pre = next((p for p in PREFIXES if one[1:3] == p[0] and two.lstrip('"')[:2] == p[1]), ('', ''))
        return _path(one, pre[0]), _path(two, pre[1]), pre
    half = (len(rest) - 1) // 2
    if len(rest) % 2 and rest[half] == ' ':
        one, two = rest[:half], rest[half + 1:]
        if one == two:
            return one, two, ('', '')
        if one[1:2] == two[1:2] == '/' and one[2:] == two[2:]:
            return one[2:], two[2:], (one[:2], two[:2])
    for pre in PREFIXES:
        if rest.startswith(pre[0]):
            cut = rest.rfind(' ' + pre[1])
            if cut > 0:
                return rest[len(pre[0]):cut], rest[cut + 3:], pre
    return None, None, ('', '')


class _File:
    def __init__(self, old, new):
        self.old, self.new, self.unseen = old, new, False
        self.olds, self.news = {}, {}
        self.top = 0
        self.hunks = 0
        self.oend = self.nend = 0          # the last old and new line that a hunk of it named
        self.copy = False                  # made by `copy from`: its old name is a file that still stands
        self.gone = [False, False]         # `diff -N`'s time of 1970 on the old or the new name: no file there, if its
        self.seen = [False, False]         # hunks show no line on that side
        self.modes = [None, None]          # the modes its `diff --git` section gave the deleted and the created file

    def part(self):
        name = self.new or self.old
        before = None if self.old is None else _placed(self.olds)
        text = '' if self.new is None else _placed(self.news)
        return Part(name, text, 'file', before)


class _Section:
    """One `diff --git` section: what its header lines say, and the file it gave, where it gave one."""
    def __init__(self, rest):
        self.old, self.new, self.prefixes = _git_names(rest)
        self.created = self.deleted = self.patch = False
        self.modes = [None, None]          # the modes of its `deleted file mode` and `new file mode` lines
        self.blobs = None                  # the old and the new blob of its `index` line
        self.file = None
        self.copy = False
        self.named = False                 # its names came from `rename`/`copy` lines, not from the `diff --git` line

    def names(self):
        return (None if self.created else self.old), (None if self.deleted else self.new)

    def close(self, files, n, names):
        """The file of a section that showed no `---`/`+++` pair and no `Binary files` line: an empty file created or
        deleted, or one whose content the diff does not show (a binary patch, a pure rename or copy, a mode). DiffError
        where its names cannot be read, or where it creates or deletes a file that its `index` line says is not empty
        (a diff cut short)."""
        if self.file is not None:
            return
        if self.old is None or self.new is None:
            raise DiffError('line %d: a `diff --git` section whose file names cannot be read' % n)
        f = _File(*self.names())
        f.copy, f.modes = self.copy, list(self.modes)
        f.unseen = self.patch or not (self.created or self.deleted)
        if not f.unseen and self.blobs is None:
            raise DiffError('line %d: %s is created or deleted with no `index` line and no content: the diff may be cut '
                            'short' % (n, f.new or f.old))
        blob = None if self.blobs is None else self.blobs[1 if self.created else 0]
        if not f.unseen and blob is not None and not any(e.startswith(blob) for e in EMPTY):
            raise DiffError('line %d: %s is shown empty, but its `index` line names content: the diff may be cut short'
                            % (n, f.new or f.old))
        if not _once(files, f, n, names):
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


def _end(f, n):
    """The end of a file's `---`/`+++` pair and hunks: DiffError where it had no hunk, as in a diff cut short. A side that
    `diff -N` marked with its time of 1970, and whose hunks show no line of it, is no file: the file was added or
    deleted."""
    if f is not None and not f.unseen and not f.hunks:
        raise DiffError('line %d: %s has no hunk: the diff may be cut short' % (n, f.new or f.old))
    if f is not None:
        if f.gone[0] and not f.seen[0]:
            f.old = None
        if f.gone[1] and not f.seen[1]:
            f.new = None


def _kind(mode):
    """The type of a git mode (a file, a link, a submodule): its digits before the last four; None where there is none."""
    return mode[:-4] if mode is not None and re.fullmatch(r'[0-7]{5,6}', mode) else None


def _once(files, f, n, names):
    """DiffError where a diff changes one file twice, as a series of patches does: it is read one patch at a time. The
    source of a copy (`git diff -C`) is not changed by it, so it may also be changed in its own section. A path deleted
    and created again just after, as git writes a change of type (a file that becomes a link), is one change: the two
    become one file, with the old side of the first and the new side of the second.  Only a change of type: the modes of
    the two sections must differ in type.  A delete and a create of one type (newest-first `git log -p`, where a newer
    commit deletes what an older one created) are two changes of the file."""
    last = files[-1] if files else None
    if (last is not None and last.new is None and f.old is None and last.old == f.new
            and _kind(last.modes[0]) is not None and _kind(f.modes[1]) is not None
            and _kind(last.modes[0]) != _kind(f.modes[1])):
        last.new, last.news, last.unseen = f.new, f.news, last.unseen or f.unseen      # a side not shown: not read
        names.add(f.new)
        return True
    def seen(name):                        # the set may hold a side that a file dropped since (_end): look again
        return name in names and any(x.new == name or (x.old == name and not x.copy) for x in files)
    if (f.old is not None and not f.copy and seen(f.old)) or (f.new is not None and seen(f.new)):
        raise DiffError('line %d: %s is changed twice; a series of patches is read one patch at a time' % (n, f.new or f.old))
    names.add(f.new)                       # the names of the files before, kept as they come (not built again a file)
    if not f.copy:
        names.add(f.old)
    return False


def _fit(raw, name, prefix):
    """The path of a `---` or `+++` line in a section whose names `rename` or `copy` lines gave: that name, with whatever
    prefix stands before it (a quoted name, `b/` and `a/` from `git diff -R`)."""
    p = _path(raw, '')
    if name is not None and p is not None and (p == name or (p[1:2] == '/' and p[2:] == name)):
        return name
    return _path(raw, prefix)


def _read(text):
    """The files of a diff, in its order."""
    files, f, hunk, section = [], None, None, None
    names = set()                          # the names of the files so far, for _once
    message = text.startswith('From ')                  # `git format-patch`: its message comes before each patch
    pending_old = None
    total = 0
    n = 0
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
        if hunk is None and PATCH_FROM.match(line):
            message = True                               # the next patch of a series: its message is not diff
        if message:
            # as `git am` reads it: the message ends at a line `---`, or where the diff starts (`--- `, `diff -`)
            if line == '---' or line.startswith(('--- ', 'diff -')):
                message = False
            if line != '---' and not line.startswith(('--- ', 'diff -')):
                continue
        if line.startswith('diff --git '):
            if section is not None:
                section.close(files, n, names)
            _end(f, n)
            section, f, pending_old = _Section(line[len('diff --git '):]), None, None
        elif section is not None and section.file is None and line.startswith(('rename from ', 'copy from ')):
            section.old = _path(line.split(' ', 2)[2], '')
            section.copy, section.named = line.startswith('copy'), True
        elif section is not None and section.file is None and line.startswith(('rename to ', 'copy to ')):
            section.new = _path(line.split(' ', 2)[2], '')
            section.named = True
        elif section is not None and section.file is None and line.startswith('new file mode '):
            section.created, section.modes[1] = True, line[len('new file mode '):].strip()
        elif section is not None and section.file is None and line.startswith('deleted file mode '):
            section.deleted, section.modes[0] = True, line[len('deleted file mode '):].strip()
        elif section is not None and section.file is None and line == 'GIT binary patch':
            section.patch = True
        elif section is not None and section.file is None and line.startswith('index '):
            m = re.match(r'index ([0-9a-f]+)\.\.([0-9a-f]+)', line)
            if m:
                section.blobs = m.groups()
        elif line.startswith('Only in ') and ': ' in line:
            raise DiffError('line %d: `diff -r` says that a file is on one side only, and shows none of it; '
                            'such a diff is read where it shows each file whole (`diff -ruN`)' % n)
        elif line.startswith('Files ') and line.endswith(' differ'):
            raise DiffError('line %d: the diff says only that two files differ (`diff -q`), and shows nothing of them' % n)
        elif section is None and ONE_SIDE.match(line):
            raise DiffError('line %d: `diff -r` says that it did not compare two paths, and shows nothing of them: %s'
                            % (n, line))
        elif line.startswith('--- '):
            pending_old = line[4:]
        elif line.startswith('+++ ') and pending_old is not None:
            _end(f, n)
            pre = section.prefixes if section is not None else (None, None)
            if section is not None and section.named:
                f = _File(_fit(pending_old, section.old, pre[0]), _fit(line[4:], section.new, pre[1]))
                f.copy = section.copy
            else:
                f = _File(_path(pending_old, pre[0]), _path(line[4:], pre[1]))
            if section is not None:
                f.modes = list(section.modes)
            f.gone = [bool(EPOCH.search(pending_old)), bool(EPOCH.search(line[4:]))]
            if f.old is None and f.new is None:
                raise DiffError('line %d: a file that is neither before nor after' % n)
            if not _once(files, f, n, names):
                files.append(f)
            if section is not None:
                section.file = f
            pending_old = None
        elif line.startswith('Binary files ') and line.endswith(' differ'):
            _end(f, n)                                   # the file before it ends here, as at any other file
            b = _binary(line, section)
            if b is None or (b.old is None and b.new is None):
                raise DiffError('line %d: a Binary files line that names no file' % n)
            b.unseen = True
            b.copy = section is not None and section.copy
            if section is not None:
                b.modes = list(section.modes)
            if not _once(files, b, n, names):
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
            if (oc and not os_) or (nc and not ns):
                raise DiffError('line %d: a hunk that starts at line 0 and has lines' % n)
            o0 = os_ if oc else os_ + 1
            n0 = ns if nc else ns + 1
            if (oc and o0 <= f.oend) or (nc and n0 <= f.nend):
                raise DiffError('line %d: a hunk that names lines an earlier hunk of the file named' % n)
            f.oend, f.nend = max(f.oend, o0 + oc - 1), max(f.nend, n0 + nc - 1)
            f.seen = [f.seen[0] or oc > 0, f.seen[1] or nc > 0]
            f.hunks += 1
            hunk = (o0, o0 + oc - 1, n0, n0 + nc - 1)
    if hunk is not None:
        o, olast, new, nlast = hunk
        if o <= olast or new <= nlast:
            raise DiffError('the diff ends inside a hunk; it still owes %d old and %d new line(s)'
                            % (max(0, olast - o + 1), max(0, nlast - new + 1)))
    _end(f, n)
    if section is not None:
        section.close(files, n, names)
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
