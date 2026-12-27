"""Turn a git repository, or files and texts, into inputs."""
import codecs
import contextlib
import hashlib
import os
import re
import subprocess
import time
from collections import Counter
from dataclasses import replace

from agent_verifier.edge import archives, command
from agent_verifier.match import matches
from agent_verifier.model import Before, Input, Part

GIT = ('git', '--no-replace-objects')     # what git was told to show in the place of an object is not what it sends
LARGEST = 4 * 1024 * 1024               # a larger file is named as unread, not read
SENT = 64 * 1024 * 1024                 # the same for a file that a push sends
OUT = 4 * 1024 * 1024                   # how much may always come out of an archive, and at most 50 times its size
HELD = 16 * 1024 * 1024                 # of such files, how much one input holds, unless one file alone is larger
OPENED = 4 * HELD                       # signs in its texts, after which the next file goes into another input, as archives hold more than their size
COMMITS = 5000                          # that one input holds
DEEP = 4                                # an archive in an archive is opened so often
SUBMODULE = '160000'                    # git's mode for one
ENCODING = 'working-tree-encoding'      # the attribute that makes git show another text than it keeps
POINTER = re.compile(rb'\s*version https?://(?:(?:git-lfs|hawser)\.\w+\.com/spec/v1|git-media\.\w+/v/2)'
                     rb'(?:\s+(?:(?:ext-\d-\S+|oid) sha256:[0-9a-f]{64}|size \d+))+\s*')         # what Git LFS leaves in the place of a file, also as an editor saved it
# beside Latin-1, the codes for Latin letters, and the usual ones for others, as a single sign of these can stand in such a text
CODES = ('cp1250 cp1252 cp1254 cp1257 cp1258 iso8859-2 iso8859-3 iso8859-4 iso8859-10 iso8859-13 iso8859-14 iso8859-15 iso8859-16 cp437 cp775 cp850 cp852 cp857 '
         'cp860 cp861 cp863 cp865 hp-roman8 mac-roman mac-latin2 mac-croatian mac-romanian mac-turkish mac-iceland '
         'cp1251 cp866 koi8-r cp1253 cp1255 cp1256 shift-jis euc-jp gb18030 big5 euc-kr').split()
ODD = '\x01-\x08\x0b\x0e-\x1a\x1c-\x1f\x7f-\x9f\ufffd'              # what no text has, but for a zero between two names
PLAIN_ODD = ''.join(x for x in map(chr, range(128)) if re.fullmatch('[%s]' % ODD, x)).encode()             # those of them that are one byte
MUCH = re.compile('\0{3}|(?:[%s][^%s]{0,6}){6}' % (ODD, ODD))           # and where too much of that is in one place: a picture in it, for one
SPARSE = 100_000                        # bytes of the lines with other letters in a text whose code nothing says, each of which is read in all of these
FAR = 60                                # signs that can stand between two words of a term, and so lines too
ALIKE = re.compile(rb'(?<![\0-\t\v-\x7f])[\0-\t\v-\x7f]{700,}+')        # signs that each code reads alike, in one line
OTHER = re.compile('[\x80-\xff]{4}|[^\0-\xa0\xab\xbb\u0100-\U0010ffff]{3}')                  # a word in another script than Latin, in one of too many codes
TAKEN = re.compile('[\x80-\x9f]|[\xa0-\xff]{3}')            # what such a word can have in UTF-8, as git writes each byte of a message for Latin-1 where it is none
ROW, SIDE = re.compile('[\x80-\xff]{4,}'), '\xa0\xab\xb7\xbb'           # what can be too much of a guess there, without the signs that stand around a word
SURE = re.compile('(?i:äöüß?|ääööüüß?|åäö|æøå|áéíóú[ñü]?|àèìòù|âêîôû|äëïöü|éèàùç?)+')         # lists of letters, as a test has them
MARKS = ((b'\xff\xfe\0\0', 'utf-32'), (b'\0\0\xfe\xff', 'utf-32'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16'))    # at a text's start
KINDS = ('commit', 'tag', 'tree', 'blob')   # of the objects that git keeps
PERSON = re.compile(r'(.*?)(?: -?\d+ ([+-]\d+))?', re.S)                  # who, when and the time zone
LOOSE = 'agent-verifier.loose'          # how to read a name or a message that is no UTF-8: byte by byte
SENDS = {'--all': 'refs/heads/*', '--branches': 'refs/heads/*', '--tags': 'refs/tags/*', '--mirror': 'refs/*'}         # what these say to a push
NO_GRAFTS = {'GIT_GRAFT_FILE': os.path.join(os.devnull, 'none')}          # they would cut commits off that a branch leads to
# a branch could ask in its own .gitmodules that git keep quiet about a submodule
DIFF = ('--name-only', '--no-renames', '--ignore-submodules=none', '-z')


def _bytewise(e):
    return e.object[e.start:e.end].decode('latin-1'), e.end


codecs.register_error(LOOSE, _bytewise)
NOTES = 'refs/notes/'


class RepositoryError(RuntimeError):
    """Git could not answer. The message holds what it said."""


class Empty(ValueError):
    """There is nothing to look at. A check would find nothing in it and pass, though whatever was to write it may have failed."""


class NoPush(Empty):
    """Git named nothing that it would push, and the destination has all that the command of the push names."""


def _run(root, *args, stdin=None, env=()):
    try:
        return subprocess.run([*GIT, '-C', root, *args], capture_output=True, input=stdin, env={**os.environ, **NO_GRAFTS, **dict(env)})
    except OSError as e:
        raise RepositoryError('git could not be run: %s' % e) from e


def _git(root, *args, text=True, stdin=None, env=(), strict=False):
    """What git answers. `strict` refuses an answer to which it adds a warning, such as one that it left something out."""
    r = _run(root, *args, stdin=stdin, env={**dict(env), **{x: '0' for x in os.environ if strict and x.startswith('GIT_TRACE')}})
    if r.returncode or strict and r.stderr:
        raise RepositoryError('git %s: %s' % (args[0], r.stderr.decode('utf-8', 'replace').strip() or 'exit status %d' % r.returncode))
    return r.stdout.decode('utf-8', 'replace') if text else r.stdout


def _lines(ids):
    """The ids as git reads them. It leaves out a last line that does not end."""
    return ''.join(x + '\n' for x in ids).encode()


def _names(root, *args):
    """The paths that git gives, apart from one another. A byte that is not UTF-8 stays in them as a surrogate."""
    return [x.decode('utf-8', 'surrogateescape') for x in _git(root, *args, text=False).split(b'\0') if x]


def _shown(name):
    """A path as text: a byte that is not UTF-8 is written out."""
    return name.encode('utf-8', 'surrogateescape').decode('utf-8', 'backslashreplace')


def _decode(data):
    """The text of a file, or None when it is binary, not UTF-8, or stands for one that Git LFS keeps elsewhere."""
    if b'\0' in data[:8192] or POINTER.fullmatch(data):
        return None
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


def _entries(root, *args):
    """path -> (mode, id), from git's list of an index or of a commit."""
    out = {}
    for row in _names(root, *args):
        about, name = row.split('\t', 1)
        fields = about.split(' ')
        out[name] = (fields[0], fields[2] if fields[1] in ('blob', 'commit') else fields[1])
    return out


def _file(entry):
    """Whether an entry is a file, and neither a link nor a submodule."""
    return entry is not None and entry[0].startswith('100')


def _objects(root, ids):
    """id -> the bytes of the object that git keeps under it."""
    data, out, at = _git(root, 'cat-file', '--batch', text=False, stdin=_lines(ids)) if ids else b'', {}, 0
    for name in ids:                                    # each is a line that ends in the size, the bytes, and a newline
        start = data.index(b'\n', at) + 1
        said = data[at:start].split(b' ')
        if len(said) != 3:                              # "missing", as where a clone lacks some objects
            raise RepositoryError('git has no object %s' % name)
        at = start + int(said[2])
        out[name] = data[start:at]
        at += 1
    return out


def _about(root, ids, env=()):
    """id -> (kind, size) of the object that git keeps under it. An id that git does not have is left out."""
    ids = sorted(set(ids))
    rows = _git(root, 'cat-file', '--batch-check', stdin=_lines(ids), env=env).split('\n') if ids else []
    return {f[0]: (f[1], int(f[2])) for f in (row.split(' ') for row in rows) if len(f) == 3}


def _sizes(root, ids):
    """id -> the size of the object that git keeps under it. RepositoryError when git does not have one."""
    ids = set(ids)
    about = _about(root, ids)
    gone = sorted(ids - set(about))
    if gone:
        raise RepositoryError('git has no object %s' % gone[0])
    return {name: size for name, (_, size) in about.items()}


def _stored(root, ids):
    """id -> the text of the file that git keeps under it, or None when it is too large or not text."""
    sizes = _sizes(root, ids)
    small = [name for name, size in sizes.items() if size <= LARGEST]
    return {**dict.fromkeys(sizes), **{name: _decode(data) for name, data in _objects(root, small).items()}}


def _there(root, name):
    """Whether something stands at this path of the repository. What lies behind a link to a folder does not."""
    path = root
    for folder in name.split('/')[:-1]:
        path = os.path.join(path, folder)
        if os.path.islink(path):
            return False
    return os.path.lexists(os.path.join(root, name))


def _read(root, name):
    """The text of a file, or None when it is no file, a link, too large or not text."""
    path = os.path.join(root, name)
    if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > LARGEST:
        return None
    with open(path, 'rb') as f:
        return _decode(f.read())


def _untouched(root, name, entry):
    """Whether a file that git takes for edited is just what git wrote at checkout. By .gitattributes, git can write
    another text than it keeps, and not know it again."""
    path = os.path.join(root, name)
    if not _file(entry) or os.path.islink(path) or not os.path.isfile(path) or int(_git(root, 'cat-file', '-s', entry[1])) > LARGEST:
        return False
    written = _git(root, 'cat-file', '--filters', '--path=' + name, entry[1], text=False)
    if os.path.getsize(path) != len(written):
        return False
    with open(path, 'rb') as f:
        return f.read() == written


def _paths(files):
    """The path of each file and of every folder that holds one."""
    folders = {'/'.join(f.split('/')[:n]) for f in files for n in range(1, f.count('/') + 1)}
    return frozenset(map(_shown, files)) | frozenset(map(_shown, folders))


def _standing(root):
    """What stands in the repository: the files that git tracks or would add, as path -> (mode, id) or, where git does
    not keep the file as it stands, None; and the path of each of them and of every folder that holds one. A file that
    was deleted is in neither, whether or not git knows yet. One that a sparse checkout leaves out is in both."""
    below = _git(root, 'rev-parse', '--show-prefix').strip()
    if below:                                           # git names some paths from the top, so they would not be found
        raise RepositoryError('%s is the folder %s of a repository, not its top' % (root, below))
    kept = _entries(root, 'ls-files', '-s', '-z')
    edited = set(_names(root, 'diff', *DIFF))
    files = {}
    for name in _names(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard'):
        path = os.path.join(root, name)
        folder = os.path.isdir(path) and not os.path.islink(path)
        if name in kept and (name not in edited or _there(root, name) and _untouched(root, name, kept[name])):
            files[name] = kept[name]
        # a folder is a file's own place taken by others, unless git keeps or finds another repository there
        elif _there(root, name) and (not folder or kept.get(name, ('',))[0] == SUBMODULE or name.endswith('/')):
            files[name] = None
    return files, _paths(files)


def _texts(root, files):
    """path -> its text, or None when it is no text. What git keeps as it stands is read from git: that is what a merge
    takes, and a branch can ask in its .gitattributes that the working tree show another text. The rest is read there."""
    stored = _stored(root, [e[1] for e in files.values() if e and _file(e)])
    loose = [name for name, e in files.items() if e is None]
    if loose:
        rows = _git(root, 'check-attr', '-z', '--stdin', ENCODING, text=False,
                    stdin='\0'.join(loose).encode('utf-8', 'surrogateescape')).split(b'\0')
        for name, value in zip(loose, (x.decode('utf-8', 'replace') for x in rows[2::3]), strict=True):     # a value may be empty
            if value.lower() not in ('', 'unspecified', 'unset', 'utf-8', 'utf8'):
                raise RepositoryError('%s: .gitattributes sets %s=%s, so git keeps another text than the one in the working '
                                      'tree. Commit the file, and the text that git keeps is checked' % (_shown(name), ENCODING, value))
    return {name: _read(root, name) if e is None else stored[e[1]] if _file(e) else None for name, e in files.items()}


def _branch(root, given):
    """The name of the branch, as given or as git knows it. Without one, a check of names would find nothing and pass."""
    if given is None:
        try:
            given = _git(root, 'symbolic-ref', 'HEAD').strip()
        except RepositoryError as e:
            raise RepositoryError('HEAD is detached, so git does not know the branch: give its name with --branch') from e
    name = given.strip().removeprefix('refs/heads/')
    if name in ('', 'HEAD'):                            # what an unset variable or a detached HEAD leaves in a script
        raise RepositoryError('%r is not the name of a branch' % given)
    return name


def _said(root, commits):
    """(id, text) of each commit's message as git shows it, and also as it is kept where the two differ. A commit names
    its own encoding, and with a wrong one git can show an empty message."""
    log = _git(root, 'log', '-z', '--no-show-signature', '--encoding=UTF-8', '--format=%H%n%B', commits)
    shown = [record.partition('\n')[::2] for record in log.split('\0') if record]      # the one byte that no message can hold
    kept = _objects(root, [sha for sha, _ in shown])
    for sha, text in shown:
        yield sha, text
        whole = kept[sha].partition(b'\n\n')[2].decode('utf-8', 'replace')
        if whole.strip() != text.strip():
            yield sha, whole


def repository(root='.', event=''):
    """The whole repository as it stands: one part per text file. What is not text is named in `unread`, a submodule
    included."""
    files, tree = _standing(root)
    texts = sorted(_texts(root, files).items())
    if all(text is None for _, text in texts):
        raise Empty('the repository holds no text, and %d file(s) that cannot be read as one' % len(texts))
    return Input('change', tuple(Part(_shown(name), text) for name, text in texts if text is not None), event=event,
                 source=root, time_ns=time.time_ns(), tree=tree, unread=tuple(_shown(name) for name, text in texts if text is None))


def change(root='.', base='main', event='', needs=(), branch=None, back=False):
    """What the current branch would add to `base`: each changed file as it stands with the text it replaces, each commit
    message, and the branch's name. A deleted file has an empty text and is not in the tree. What is not text is named in
    `unread`. The files that match `needs` and have not changed are in `still` and `still_unread`, and the text that each
    replaces is its own. `branch` is the branch's name, which must be given where HEAD is detached. With `back`, `was` says how
    the files were."""
    start = _git(root, 'merge-base', base, 'HEAD').strip()
    branch = _branch(root, branch)
    files, tree = _standing(root)
    changed = {name for name, entry in files.items() if entry is None}
    # both the working tree and what git keeps, as .gitattributes can make a changed text look unchanged in the first
    changed |= {name for more in ((), ('--cached',)) for name in _names(root, 'diff', *DIFF, *more, start)}
    base_files = _entries(root, 'ls-tree', '-r', '-z', start)
    old = {name: entry for name, entry in base_files.items() if name in changed}
    stored = _stored(root, [entry[1] for entry in old.values() if _file(entry)])
    wanted = {name for name in files if name not in changed and matches(_shown(name), needs)}
    texts = _texts(root, {name: entry for name, entry in files.items() if name in changed or name in wanted})
    parts, unread = [], []
    for name in sorted(changed):
        before = stored[old[name][1]] if _file(old.get(name)) else None
        text = texts.get(name)
        if text is not None:
            parts.append(Part(_shown(name), text, before=before))
        elif name in texts:
            unread.append(_shown(name))
        elif name in old:                               # deleted, or a folder has taken its place
            parts.append(Part(_shown(name), '', before=before))
    commits = [Part('commit %s' % sha[:9], text, kind='commit') for sha, text in _said(root, '%s..HEAD' % start)]
    if not (parts or unread or commits):                # as when a build server took the wrong commit
        raise Empty('the branch %s adds no file and no commit to %s' % (branch, base))
    parts += commits
    parts.append(Part('branch', branch, kind='branch'))
    now = Input('change', tuple(parts), event=event, source=root, time_ns=time.time_ns(), tree=tree, unread=tuple(unread),
                still=tuple(Part(_shown(name), text, before=text) for name in sorted(wanted) if (text := texts[name]) is not None),
                still_unread=tuple(_shown(name) for name in sorted(wanted) if texts[name] is None))
    if not back:
        return now
    texts = {_shown(name): stored[entry[1]] for name, entry in sorted(old.items()) if _file(entry)}
    was = {p.name: p for p in (*now.still, *(Part(name, text, before=text) for name, text in texts.items() if text is not None))}
    return replace(now, was=Before(replace(now, parts=(), tree=_paths(base_files), unread=()), was, frozenset(map(_shown, base_files)), frozenset(map(_shown, changed))))


def given(stream, errors=LOOSE):
    """The lines on standard input, read as UTF-8 whatever this computer prefers. Git writes the bytes of a name there."""
    raw = getattr(stream, 'buffer', None)
    return re.split('\r\n|\r|\n', raw.read().decode('utf-8', errors) if raw else ''.join(stream))


def message(files, event='', stdin=None):
    """Texts about to be sent, one part per file. `-` reads standard input."""
    parts = []
    for name in files:
        if name == '-':
            parts.append(Part('message', '\n'.join(given(stdin, 'strict')), kind='message'))
        else:
            with open(name, encoding='utf-8') as f:
                parts.append(Part(name, f.read(), kind='message'))
        if not parts[-1].text.strip():
            raise Empty('the text from %s is empty' % ('standard input' if name == '-' else name))
    return Input('message', tuple(parts), event=event, time_ns=time.time_ns())


def _rows(lines):
    """(local id, remote ref, remote id) from each line that git gives a pre-push hook. What comes before them is the local
    ref as somebody typed it, which can hold spaces."""
    rows = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        fields = line.rstrip('\n').rsplit(' ', 3)
        if len(fields) != 4 or not all(re.fullmatch('[0-9a-f]{40,64}', x) for x in fields[1::2]):
            raise RepositoryError('line %d of standard input is not one of a pre-push hook' % n)       # it can name a branch that is private
        rows.append(tuple(fields[1:]))
    if not rows:
        raise Empty('git named no ref to push, and nothing shows that all is up to date: another command of the hook may have read the lines of git before '
                    '(docs/PACKS.md says how to give them to both), or git itself refuses each ref, as when a branch is behind')
    return rows


def push(root, lines, event=''):
    """What a push would do, from the lines git gives a pre-push hook (local ref, local id, remote ref, remote id).
    One part per remote ref, whose text is one of: created, updated, forced, deleted, unknown (the clone lacks the
    commit now on the remote, so it cannot tell an update from a forced push). One part per root commit pushed."""
    parts, roots = [], set()
    for local, remote_ref, remote in _rows(lines):
        if not local.strip('0'):
            parts.append(Part(remote_ref, 'deleted', kind='ref'))
            continue
        roots |= set(_git(root, 'rev-list', '--max-parents=0', local).split())
        if not remote.strip('0'):
            state = 'created'
        elif _run(root, 'cat-file', '-e', remote + '^{commit}').returncode:
            state = 'unknown'
        else:
            state = 'forced' if _run(root, 'merge-base', '--is-ancestor', remote, local).returncode else 'updated'
        parts.append(Part(remote_ref, state, kind='ref'))
    parts += [Part('root', r, kind='root') for r in sorted(roots)]
    return Input('push', tuple(parts), event=event, source=root, time_ns=time.time_ns())


def _told(name, head, said, commit):
    """The parts of a commit, or of a tag with a message, that are not files: who made it, what else its header says, and
    its message. A merge keeps the header and the message of a signed tag in its own header."""
    fields: list[list[str]] = []
    for line in head.split('\n'):
        if line.startswith(' ') and fields:              # it goes on
            fields[-1][1] += '\n' + line[1:]
        else:
            fields.append(list(line.partition(' ')[::2]))
    for key, value in fields:
        if key in ('author', 'committer', 'tagger'):
            yield Part(name, ' '.join(filter(None, PERSON.fullmatch(value).groups())), 'person', commit=commit)
        elif key == 'mergetag':
            yield from _told(name, *value.partition('\n\n')[::2], commit)
        elif not (re.fullmatch('[0-9a-f]{40,64}', value) if key in ('tree', 'parent', 'object') else key == 'type' and value in KINDS):
            yield Part(name, '%s %s' % (key, value), 'header', commit=commit)
    yield Part(name, said, 'commit', commit=commit)


def _head(name, data, commit):
    """The same from what git keeps, read as UTF-8 and also as the encoding that it names itself, which can be a wrong one.
    Where it names none and is no UTF-8, what its lines with other letters say in each code comes as a part of the kind `header`.
    With it, whether that is an encoding that nobody here can read: it can write any word in signs that look like others."""
    both, odd = data.partition(b'\n\n')[::2], False
    texts = [[x.decode('utf-8', LOOSE) for x in both]]
    coding = re.search(r'^encoding (.+)$', texts[0][0], re.M)
    if coding:
        try:                                            # each by itself: a sign that does not fit costs only itself
            texts.append([x.decode(coding.group(1), 'replace') for x in both])
        except (LookupError, ValueError):
            odd = True
    more, unknown = ([], False) if coding else _spelled(name, data, commit)
    return [*dict.fromkeys(part for text in texts for part in _told(name, *text, commit)), *more], odd or unknown


def _spelled(name, data, commit):
    """(a part for each way to read a name or a message that does not say in which code it is, whether that is one of too many codes).
    It can be good UTF-8, because git makes each byte that is none into the letter that it stands for in Latin-1."""
    try:
        text = data.decode()
    except UnicodeDecodeError:
        unknown = bool(OTHER.search(data.decode('utf-8', LOOSE)))
    else:
        if not TAKEN.search(text):
            return [], False
        unknown = any(map(_foreign, ROW.findall(text)))
        data = re.sub('[^\0-\xff]+', lambda m: m[0].encode().decode('latin-1'), text).encode('latin-1')
    read = _in_each(data)
    return [Part(name, x.strip('\n'), 'header', commit=commit) for x in read or ()], unknown or read is None or _no_text(data)


def _foreign(row):
    """Whether such letters side by side can be a word in another script than Latin. The usual codes for these tell."""
    with contextlib.suppress(UnicodeDecodeError):
        row.encode('latin-1').decode()                  # it was UTF-8 before, which a check can see
        return False
    row = row.strip(SIDE)
    if len(row) < 4 or len(set(row)) == 1 or SURE.fullmatch(row):
        return False
    data = row.encode('latin-1')
    return bool(re.search('[\x80-\x9f\xc0-\xff]{4}', row)) or data.decode('cp866').isalpha() or bool(
        re.search(r'[^\W\d_]{2}', data.decode('euc-jp', 'replace')))          # two signs in the codes for Chinese or Korean are nearly always two there as well


def _changed(root, commits, strange):
    """(commit, path, id, ids before) for each file that a commit leaves as none of its parents had it. The id is empty for a
    submodule. Where the path is new there is None in the place of the ids before. `strange` takes each path that is no UTF-8."""
    out = _git(root, 'diff-tree', '--stdin', '-r', '-c', '--always', '--root', '--raw', '-z', '--no-renames', '--ignore-submodules=none',
               text=False, stdin=_lines(commits)) if commits else b''
    rows, commit, seen = iter(out.split(b'\0')), '', {''}
    for row in rows:                                    # an id of a commit, or `:modes ids letters` with a colon per parent
        if not row.startswith(b':'):
            commit = row.decode()
            seen.add(commit)
            continue
        fields, parents = row.lstrip(b':').decode().split(' '), len(row) - len(row.lstrip(b':'))
        name, modes, ids = next(rows), fields[:parents + 1], fields[parents + 1:-1]
        path = name.decode('utf-8', LOOSE)
        strange.update({path: name} if path.encode() != name else {})
        if modes[-1].strip('0'):                        # not deleted
            old = tuple(x for x, mode in zip(ids[:-1], modes[:-1], strict=True) if mode.strip('0') and mode != SUBMODULE)
            yield commit, path, '' if modes[-1] == SUBMODULE else ids[-1], None if set(fields[-1]) == {'A'} else old
    if seen != {'', *commits}:
        raise RepositoryError('git did not say what each commit changes')


def _nearly(data):
    """(the text that data is but for a few signs, such as a zero between two names, what its lines with other letters say in each code
    that it can be in, where it is no UTF-8). None where it is something else, or has a word that can be in one of too many codes."""
    if _no_text(data):
        return None
    with contextlib.suppress(UnicodeDecodeError):
        return data.decode(), []
    text = data.decode('utf-8', LOOSE)
    read = None if OTHER.search(text) else _in_each(data)
    return read and (text, read)


def _no_text(data):
    """Whether data is something else than a text in which a few signs are odd."""
    if data.count(0) * 4 > len(data) or data.startswith(b'%PDF') or any(data.startswith(sign, at) for at, sign, _ in archives.KINDS):
        return True
    if (len(data) - len(data.translate(None, PLAIN_ODD)) - 1) * 20 > len(data):          # the same as below, without a text of a large picture
        return True
    text = data.decode('utf-8', LOOSE)
    return (len(re.findall('[%s]' % ODD, text)) - 1) * 20 > len(text) or bool(MUCH.search(text))


def _in_each(data):
    """What the lines with other letters, and the ones beside them, say in each code. None where they are too much to read so often."""
    rows = ALIKE.sub(_cut, data).split(b'\n')
    some = [n for n, row in enumerate(rows) if not row.isascii()]
    if sum(len(rows[n]) for n in some) > SPARSE:
        return None
    near = {m for n in some for step in (-1, 1) for m in _beside(rows, n, step)}
    rows = [row if n in near else b'' for n, row in enumerate(rows)]
    return list(dict.fromkeys(b'\n'.join(rows).decode(x, 'replace') for x in CODES))


def _cut(m):
    """What reads alike in each code, without its middle where it is long. No term reaches over what stands there instead."""
    said = re.sub(rb'[ \t]+', b' ', m[0])
    return said if len(said) < 700 else said[:300] + b' -' * FAR + said[-300:]


def _beside(rows, n, step):
    """A line and those before or after it in which a term can go on."""
    yield n
    size = 0
    for m in range(n + step, n + FAR * step, step):
        if size >= FAR or not 0 <= m < len(rows):
            break
        yield m
        size += len(b' '.join(rows[m].split()))         # a row of spaces is one sign


def _readings(data):
    """(kind, text) for each way to read what git keeps, so that a word is there in one of them. What is no plain text comes as
    its mark says, if it has one, and also as UTF-8, byte by byte, as UTF-16 in both orders, from the first byte and from the
    second, because it can follow other text, and as UTF-32 where all of it can be that."""
    marked = next((coding for mark, coding in MARKS if data.startswith(mark)), None)
    # text in UTF-16 can be good UTF-8 with zeros, and a PDF can be packed in plain letters
    text, out = None if marked or b'\0' in data or data.startswith(b'%PDF') else _decode(data), []
    if text is not None:
        return [('file', text)]
    near = None if marked else _nearly(data)
    if near is not None:
        out += [('file', near[0]), *(('data', x) for x in near[1])]
    if marked:
        try:
            out.append(('file', data.decode(marked)))
        except UnicodeDecodeError:
            out.append(('data', data.decode(marked, 'replace')))
    out += [('data', data.decode(x, 'replace')) for x in ('utf-8', 'latin-1')]
    out += [('data', data[start:].decode(x, 'replace')) for x in ('utf-16-le', 'utf-16-be') for start in (0, 1)]
    if data.count(0) * 4 >= len(data):                  # each sign has a zero there
        out += [('data', data.decode(x, 'replace')) for x in ('utf-32-le', 'utf-32-be')]
    plain = [text for kind, text in out if kind == 'file']
    return [x for x in dict.fromkeys(out) if x[0] == 'file' or x[1] not in plain]


def _all_readings(path, data, room=None, deep=DEEP, used=None):
    """(path, kind, text) for each way to read a file, or each file in it where it is an archive that was read to its end. What that
    says of its files comes as a plain text, as nothing in it was left out. No two files have one path: `used` holds those that are taken."""
    room, used = room or archives.Room(min(SENT, max(OUT, 50 * len(data)))), used if used is not None else {path}
    opened = archives.inside(data, room) if deep else None
    if opened is None:
        read = _readings(data)
        yield from ((path, kind, text) for kind, text in read)
        if read[0][0] == 'file' and len(read) == 1:
            return
        more = archives.pieces(data, room)
        yield from [(path, 'data', more.decode('utf-8', LOOSE))] if more else ()
        return
    yield path, 'file', opened[0].decode('utf-8', LOOSE)
    yield from ((path, 'data', text) for _, text in (_readings(opened[1]) if opened[1] else ()))
    times = Counter()
    for name, inner in opened[2]:                       # a name can come twice, and each file counts by itself
        name = whole = '%s/%s' % (path, _shown(name))
        while whole in used:
            times[name] += 1
            whole = '%s (%d)' % (name, times[name] + 1)
        used.add(whole)
        yield from _all_readings(whole, inner, room, deep - 1, used)


def _groups(changed, sizes, seen):
    """The changed files in groups whose texts can be held at once. A change that was `seen` just so is left out."""
    group, held = [], 0
    for commit, path, new, old in changed:
        if (path, new, old) in seen:
            continue
        seen.add((path, new, old))
        size = sum(sizes[x] for x in {new, *(old or ())} if x)
        if group and held + size > HELD:
            yield group
            group, held = [], 0
        group.append((commit, path, new, old))
        held += size
    yield group


def _sent(root, refs, there, to, event, options=()):
    """The commits that these refs, as (name, id), lead to and the ones `there` do not, as inputs of the surface `commits`."""
    parts, unread, starts, level = [Part('an option of the push', x, 'header') for x in options], [], [], [at for _, at in refs]
    for name, at in filter(lambda ref: ref[0], refs):
        kind = 'tag' if name.startswith('refs/tags/') else 'branch'
        parts.append(Part(kind, re.sub('^refs/(heads|tags)/', '', name), 'branch', commit=at))

    def heads(kind, objects):
        for at, data in objects.items():
            told, odd = _head('%s %s' % (kind, at[:9]), data, at)
            parts.extend(told)
            unread.extend(['%s %s' % (kind, at[:9])] if odd else [])

    def made(tree, piece):
        return Input('commits', tuple(parts), event=event, source=root, to=to, time_ns=time.time_ns(), tree=tree,
                     unread=tuple(dict.fromkeys(unread)), piece=piece)

    while level:
        about = _about(root, level)
        if set(level) - set(about):
            raise RepositoryError('git does not have what a branch or a tag leads to')
        unread += ['%s %s' % (kind, at[:9]) for at, (kind, _) in about.items() if kind in ('tree', 'blob')]
        starts += [at for at, (kind, _) in about.items() if kind == 'commit']
        tags = _objects(root, [at for at, (kind, _) in about.items() if kind == 'tag'])
        heads('tag', tags)
        level = [data.split(None, 2)[1].decode() for data in tags.values()]      # object ID
    commits = _git(root, 'rev-list', '--stdin', stdin=_lines([*starts, *('^' + at for at in there)])).split() if starts else []
    batches, seen, cut, new_there = [commits[n:n + COMMITS] for n in range(0, len(commits) or 1, COMMITS)], set(), False, None
    for some in batches:
        heads('commit', _objects(root, some))
        strange = {}
        changed = list(_changed(root, some, strange))
        if there and new_there is None and any(old is None for *_, old in changed):         # git leaves out what the commits there hold
            new_there = set(_git(root, 'rev-list', '--objects', '--no-object-names', '--stdin', stdin=_lines([*starts, *('^' + at for at in there)])).split())
        sizes = _sizes(root, {x for _, _, new, old in changed for x in (new, *(old or ())) if x})
        groups = list(_groups(changed, sizes, seen))
        for group in groups:
            data = _objects(root, sorted({x for _, _, new, old in group for x in (new, *(old or ())) if x and sizes[x] <= SENT}))
            held, tree = 0, frozenset(path for _, path, _, _ in group)
            for commit, path, new, old in group:
                if held > OPENED:
                    cut, held = True, 0
                    yield made(tree, True)
                    parts, unread = [], []
                more, unknown = _spelled(path, strange.get(path) or path.encode(), commit) if old is None else ([], False)
                parts, unread = parts + more, unread + [path] * unknown
                if old is None and new and new_there and new not in new_there:             # it was moved: only its name is new
                    parts.append(Part(path, '', 'file', None, commit))
                    continue
                if new and (new not in data or POINTER.fullmatch(data[new])):
                    unread.append(path)
                    continue
                was = [x for at in old or () if at in data for x in _all_readings(path, data[at])]
                before, names = None if old is None else '\n'.join(text for _, _, text in was), {path, *(name for name, _, _ in was)}
                more = [Part(name, text, kind, before, commit) for name, kind, text in (_all_readings(path, data[new]) if new else [(path, 'file', '')])]
                # a file that is new in an archive has a new name, though its text can have been there under another one
                kinds = {p.name: p.kind for p in sorted(more, key=lambda p: p.kind == 'file')}
                more += [Part(name, '', kind, None, commit) for name, kind in kinds.items() if old is not None and name not in names]
                parts, held = parts + more, held + len(before or '') + sum(len(p.text) for p in more)
            yield made(tree, cut or len(batches) > 1 or len(groups) > 1)
            parts, unread = [], []


def commits(root, lines, to, event='', remote='', theirs=None):
    """What a push sends to the address `to` of a `remote`, from the lines that git gives a pre-push hook: each commit that
    the destination does not have yet by itself, so that what one adds and a later one takes out is there too. Only the
    destination knows what it has. The branches that this clone remembers may be those of another repository.

    The list `theirs` takes the branches and tags there whose commits this clone lacks: it may take some of them for new. The options
    of the push go out too, and so do the commits of a ref that git then refuses."""
    refs = [(ref, local) for local, ref, _ in _rows(lines) if local.strip('0')]
    shown, asked = re.sub('(?<=://)[^/]*@', '', to), command.push()             # no check needs the password, and a finding could print it
    options = [x for x in dict.fromkeys([*(asked.options if asked else ()), *_set(root, 'push.pushOption')]) if x]
    if refs:
        rows = _destination(root, to, remote)
        # over http, a program of its own sends what git gives it, and that leaves out what git refuses
        refs += [] if to.startswith(('http://', 'https://')) else _refused(root, asked, remote, {name: at for at, name in rows}, dict(refs))
        here = _about(root, [at for at, _ in rows], {'GIT_NO_LAZY_FETCH': '1'})
        if theirs is not None:
            theirs += [name for at, name in rows if at not in here and name.startswith(('refs/heads/', 'refs/tags/'))]
        yield from _sent(root, refs, sorted(here), shown, event, options)
    else:
        yield from _sent(root, refs, (), shown, event, options)


def _set(root, key):
    """The values of a setting of git, the last of which counts where there can be only one."""
    with contextlib.suppress(RepositoryError):          # git ends with 1 where nothing is set
        return _git(root, 'config', '--get-all', key).splitlines()
    return []


def _on(root, key):
    """Whether a setting of git is on, whatever word says so."""
    with contextlib.suppress(RepositoryError):
        return _git(root, 'config', '--type=bool', '--get', key).strip() == 'true'
    return False


def _refs(root, strict=True):
    """[(name, id)] for each branch, tag, note and the like of this clone."""
    try:
        rows = _git(root, 'for-each-ref', '--format=%(refname) %(objectname)', text=False, strict=strict).decode('utf-8', LOOSE).split('\n')
    except RepositoryError as e:                        # what git says can hold a name that nobody may see
        raise RepositoryError('git cannot read each branch and tag here: git for-each-ref says which') from e
    return [(name, at) for name, _, at in (row.partition(' ') for row in rows if row)]


def up_to_date(root, to, remote):
    """Whether the address `to` has all that goes out with the `git push` under which this program runs, so that git had nothing to tell
    its hook. False also where the command shows something else, or where nobody knows what it means."""
    asked = command.push()
    if asked is None or not asked.sure:
        return False
    here, there, set_up = _refs(root), {name: at for at, name in _destination(root, to, remote) if name != 'HEAD'}, _set(root, 'remote.%s.push' % remote)
    wide = {*asked.modes, *(mode for mode, key in (('--mirror', 'remote.%s.mirror' % remote), ('--follow-tags', 'push.followTags')) if _on(root, key))}
    if set_up or _how(root) in ('upstream', 'tracking'):        # git can send a ref to another name than the one that the command gives it
        if '--mirror' in wide or any(':' not in ref for ref in asked.refs):
            return False
    if '--mirror' in wide:                              # it takes away what this clone lacks
        return not asked.refs and dict(here) == {name: at for name, at in there.items() if not name.endswith('^{}')}
    if wide & {'--prune', '--delete'}:
        return False
    all_of = {'--all': 'refs/heads/', '--branches': 'refs/heads/', '--tags': 'refs/tags/', '--follow-tags': 'refs/tags/'}
    if any(there.get(name) != at for mode in wide for name, at in here if name.startswith(all_of[mode])):
        return False
    if asked.refs or not wide - {'--follow-tags'}:
        refs = asked.refs or set_up or _usual(root)
        return bool(refs) and all(_is_there(root, ref.removeprefix('+'), here, there) for ref in refs)
    return True


def _how(root):
    return (_set(root, 'push.default') or ['simple'])[-1]


def _usual(root):
    """The refs that `git push` sends where the command and the settings of the remote name none."""
    how = _how(root)
    branch = _run(root, 'symbolic-ref', '-q', 'HEAD').stdout.decode('utf-8', LOOSE).rstrip('\n')
    if how == 'matching':
        return [':']
    if how in ('upstream', 'tracking') and branch:
        return ['%s:%s' % (branch, x) for x in _set(root, 'branch.%s.merge' % branch.removeprefix('refs/heads/'))[-1:]]
    return [branch] * (how in ('simple', 'current') and bool(branch))


def _refused(root, asked, remote, there, named):
    """[('', id)] for what git refuses while it pushes something else, because the destination has other commits under that name. Git sends
    its commits all the same, and tells the hook nothing of it. So this is what the command sends and git did not name, but for what is
    there already. Where nobody knows what that is, each branch and tag counts that has other commits than the destination. A command that
    deletes sends nothing, so nobody asks this for it."""
    if asked is None:
        return []
    here, some = _refs(root, strict=False), []          # git sends no ref that it warns of
    mirror = ['--mirror'] * _on(root, 'remote.%s.mirror' % remote)
    refs = [*asked.refs, *(SENDS[mode] for mode in (*sorted(asked.modes), *mirror) if mode in SENDS)]
    refs = refs or _set(root, 'remote.%s.push' % remote) or (_usual(root) if asked.sure else [])
    no = [_like(x[1:]) for x in refs if x.startswith('^')]                       # what a pattern leaves out
    for ref in (x.removeprefix('+') for x in refs if not x.startswith('^')):
        ours = ref.partition(':')[0]
        if ref == ':' or '*' in ours:
            some += [at for name, at in here if (name.startswith('refs/heads/') and name in there if ref == ':' else _like(ours).fullmatch(name))
                     and not any(x.fullmatch(name) for x in no)]
        else:
            some.append(_run(root, 'rev-parse', '-q', '--verify', '--end-of-options', ours).stdout.decode().strip())
    if not asked.sure:
        some += [at for name, at in here if name.startswith(('refs/heads/', 'refs/tags/')) and there.get(name, at) != at and name not in named
                 and _run(root, 'merge-base', '--is-ancestor', there[name], at).returncode]
    told = {'', *named.values(), *there.values()}
    return [('', at) for at in dict.fromkeys(some) if at not in told]


def _like(ref):
    """The pattern for the refs that one of a push stands for."""
    return re.compile('.*'.join(map(re.escape, ref.split('*'))), re.S)


def _is_there(root, ref, here, there):
    """Whether the destination has just what one ref of a push sends, as it was typed: ours, ours:theirs, or a pattern for many."""
    ours, colon, name = ref.partition(':')
    if ref == ':':                                      # each branch that is at both ends
        return all(there.get(x, at) == at for x, at in here if x.startswith('refs/heads/'))
    if not ours or colon and not name or ref.startswith('^'):
        return False
    if '*' in ref:
        start, _, end = ours.partition('*')
        some = [(x[len(start):len(x) - len(end)], at) for x, at in here if len(x) >= len(start + end) and x.startswith(start) and x.endswith(end)]
        return (name or ours).count('*') == 1 and all(there.get((name or ours).replace('*', x)) == at for x, at in some)
    at = _run(root, 'rev-parse', '-q', '--verify', '--end-of-options', ours).stdout.decode().strip()
    if not name:                                        # its full name here, or none for a commit
        name = _run(root, 'rev-parse', '--symbolic-full-name', ours).stdout.decode('utf-8', LOOSE).strip()
        return name.startswith('refs/') and bool(at) and there.get(name) == at
    some = [name] if name.startswith('refs/') else [x for x in (name, 'refs/' + name, 'refs/tags/' + name, 'refs/heads/' + name) if x in there]
    return bool(at and some) and all(there.get(x) == at for x in some)


def _destination(root, to, remote):
    """(id, name) of all that the destination has. Git gave this address after it looked at its settings, which could put
    another in its place once more (`url.<base>.insteadOf`), and that repository would answer for this one."""
    n = int(os.environ.get('GIT_CONFIG_COUNT') or 0)
    env = {'GIT_CONFIG_COUNT': str(n + 1), 'GIT_CONFIG_KEY_%d' % n: 'url.%s.insteadOf' % to, 'GIT_CONFIG_VALUE_%d' % n: to}
    program = []
    with contextlib.suppress(RepositoryError):          # git ends with 1 where nothing is set
        program = ['--upload-pack=' + _git(root, 'config', '--get', 'remote.%s.uploadpack' % remote).rstrip('\n')]
    try:
        if _git(root, 'ls-remote', '--get-url', '--', to, env=env).rstrip('\n') != to:
            raise RepositoryError('it goes by another address')
        rows = _git(root, 'ls-remote', *program, '--', to, env=env).split('\n')
    except RepositoryError as e:                        # what git says can hold the address, and that a password
        raise RepositoryError('the destination does not say what it has already: try git ls-remote with its address') from e
    out = [tuple(row.split('\t', 1)) for row in rows if row]
    if not all(re.fullmatch('[0-9a-f]{40,64}', row[0]) for row in out):
        raise RepositoryError('the destination gives an answer that is no list of branches')
    return out


def history(root, event='', notes=()):
    """Every commit that a branch, a tag or HEAD leads to, as before a repository is made public. The `notes` that a check
    looks at are left out."""
    if _git(root, 'rev-parse', '--is-shallow-repository').strip() != 'false':
        raise RepositoryError('this clone lacks older commits: get them with git fetch --unshallow')
    refs = [(name, at) for name, at in _refs(root) if name not in {NOTES + x for x in notes}]
    with contextlib.suppress(RepositoryError):          # there is none before the first commit
        refs.append(('', _git(root, 'rev-parse', '-q', '--verify', 'HEAD').strip()))        # a place, and no name to look at
    if not refs:
        raise Empty('the repository has no commit')
    yield from _sent(root, refs, (), '', event)


def _copied(root):
    """The refs of the notes that git copies when a commit is changed, for each pattern as git itself reads it."""
    given = [x for x in os.environ.get('GIT_NOTES_REWRITE_REF', '').split(':') if x]
    with contextlib.suppress(RepositoryError):          # git ends with 1 where nothing is set
        given += [x for x in _git(root, 'config', '--get-all', 'notes.rewriteRef').splitlines() if x.startswith('refs/notes/')]     # and leaves others alone
    return {ref for x in given for ref in (_git(root, 'rev-parse', '--symbolic-full-name', '--glob=' + x).splitlines() if re.search(r'[?*[]', x) else [x])}


def noted(root, inputs, names):
    """The inputs with what the notes of these names say of the commits, tags and messages in them."""
    copied = _copied(root)
    for name in names:
        if NOTES + name in copied:
            raise RepositoryError('git can copy the notes %s to a commit that has changed, so nobody knows which one they are about: take git\'s '
                                  'setting notes.rewriteRef away, and the variable GIT_NOTES_REWRITE_REF' % name)
    form, notes = _git(root, 'rev-parse', '--show-object-format').strip(), {}
    for name in names:
        for row in _git(root, 'notes', '--ref=' + NOTES + name, 'list').splitlines():
            note, about = row.split(' ')
            notes.setdefault(about, []).append((name, note))
    for i in inputs:
        parts = tuple(replace(p, commit=_id(p.text.encode(), form)) if p.kind == 'message' else p for p in i.parts)
        ids = sorted({p.commit for p in parts} & set(notes))
        texts = _objects(root, sorted({note for at in ids for _, note in notes[at]}))
        yield replace(i, parts=parts, notes={at: tuple((name, texts[note].decode('utf-8', 'replace')) for name, note in notes[at]) for at in ids})


def _id(data, form):
    """The id that `git hash-object` gives these bytes."""
    return hashlib.new(form, b'blob %d\0' % len(data) + data, usedforsecurity=False).hexdigest()
