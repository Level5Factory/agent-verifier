"""Turn a git repository, or files and texts, into inputs."""
import os
import re
import subprocess
import time

from agent_verifier.match import matches
from agent_verifier.model import Input, Part

LARGEST = 4 * 1024 * 1024               # a larger file is named as unread, not read
SUBMODULE = '160000'                    # git's mode for one
ENCODING = 'working-tree-encoding'      # the attribute that makes git show another text than it keeps
POINTER = re.compile(rb'version https://git-lfs\.\w+\.com/spec/v1\n(ext-\d-\w+ sha256:[0-9a-f]{64}\n)*'
                     rb'oid sha256:[0-9a-f]{64}\nsize \d+\n')           # what Git LFS leaves in the place of a file
# a branch could ask in its own .gitmodules that git keep quiet about a submodule
DIFF = ('--name-only', '--no-renames', '--ignore-submodules=none', '-z')


class RepositoryError(RuntimeError):
    """Git could not answer. The message holds what it said."""


class Empty(ValueError):
    """There is nothing to look at. A check would find nothing in it and pass, though whatever was to write it may have failed."""


def _git(root, *args, text=True, stdin=None):
    try:
        r = subprocess.run(['git', '-C', root, *args], capture_output=True, input=stdin)
    except OSError as e:
        raise RepositoryError('git could not be run: %s' % e) from e
    if r.returncode:
        raise RepositoryError('git %s: %s' % (args[0], r.stderr.decode('utf-8', 'replace').strip() or 'exit status %d' % r.returncode))
    return r.stdout.decode('utf-8', 'replace') if text else r.stdout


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
    data, out, at = _git(root, 'cat-file', '--batch', text=False, stdin='\n'.join(ids).encode()) if ids else b'', {}, 0
    for name in ids:                                    # each is a line that ends in the size, the bytes, and a newline
        start = data.index(b'\n', at) + 1
        at = start + int(data[at:start].split(b' ')[2])
        out[name] = data[start:at]
        at += 1
    return out


def _stored(root, ids):
    """id -> the text of the file that git keeps under it, or None when it is too large or not text."""
    ids = sorted(set(ids))
    if not ids:
        return {}
    small = []
    for row in _git(root, 'cat-file', '--batch-check', stdin='\n'.join(ids).encode()).splitlines():
        fields = row.split(' ')
        if len(fields) != 3:
            raise RepositoryError('git has no object %s' % row)
        if int(fields[2]) <= LARGEST:
            small.append(fields[0])
    return {**dict.fromkeys(ids), **{name: _decode(data) for name, data in _objects(root, small).items()}}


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
    folders = {'/'.join(f.split('/')[:n]) for f in files for n in range(1, f.count('/') + 1)}
    return files, frozenset(map(_shown, files)) | frozenset(map(_shown, folders))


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


def change(root='.', base='main', event='', needs=(), branch=None):
    """What the current branch would add to `base`: each changed file as it stands with the text it replaces, each commit
    message, and the branch's name. A deleted file has an empty text, and one that was not text leaves nothing to look
    at. What is not text is named in `unread`. The files that match `needs` and have not changed are in `still` and
    `still_unread`, and the text that each replaces is its own. `branch` is the branch's name, which must be given where HEAD is detached."""
    start = _git(root, 'merge-base', base, 'HEAD').strip()
    branch = _branch(root, branch)
    files, tree = _standing(root)
    changed = {name for name, entry in files.items() if entry is None}
    # both the working tree and what git keeps, as .gitattributes can make a changed text look unchanged in the first
    changed |= {name for more in ((), ('--cached',)) for name in _names(root, 'diff', *DIFF, *more, start)}
    old = {name: entry for name, entry in _entries(root, 'ls-tree', '-r', '-z', start).items() if name in changed and _file(entry)}
    stored = _stored(root, [entry[1] for entry in old.values()])
    wanted = sorted(name for name in files if name not in changed and matches(_shown(name), needs))
    texts = _texts(root, {name: entry for name, entry in files.items() if name in changed or name in wanted})
    parts, unread = [], []
    for name in sorted(changed):
        before = stored[old[name][1]] if name in old else None
        text = texts.get(name)
        if text is not None:
            parts.append(Part(_shown(name), text, before=before))
        elif name in texts:
            unread.append(_shown(name))
        elif before is not None:                        # deleted, or a folder has taken its place
            parts.append(Part(_shown(name), '', before=before))
    commits = [Part('commit %s' % sha[:9], text, kind='commit') for sha, text in _said(root, '%s..HEAD' % start)]
    if not changed and not commits:                     # as when a build server took the wrong commit
        raise Empty('the branch %s adds no file and no commit to %s' % (branch, base))
    parts += commits
    parts.append(Part('branch', branch, kind='branch'))
    return Input('change', tuple(parts), event=event, source=root, time_ns=time.time_ns(), tree=tree, unread=tuple(unread),
                 still=tuple(Part(_shown(name), text, before=text) for name in wanted if (text := texts[name]) is not None),
                 still_unread=tuple(_shown(name) for name in wanted if texts[name] is None))


def message(files, event='', stdin=None):
    """Texts about to be sent, one part per file. `-` reads standard input."""
    parts = []
    for name in files:
        if name == '-':
            parts.append(Part('message', stdin.read(), kind='message'))
        else:
            with open(name, encoding='utf-8') as f:
                parts.append(Part(name, f.read(), kind='message'))
        if not parts[-1].text.strip():
            raise Empty('the text from %s is empty' % ('standard input' if name == '-' else name))
    return Input('message', tuple(parts), event=event, time_ns=time.time_ns())


def push(root, lines, event=''):
    """What a push would do, from the lines git gives a pre-push hook (local ref, local id, remote ref, remote id).
    One part per remote ref, whose text is one of: created, updated, forced, deleted, unknown (the clone lacks the
    commit now on the remote, so it cannot tell an update from a forced push). One part per root commit pushed."""
    parts, roots = [], set()
    for line in lines:
        fields = line.split()
        if not fields:
            continue
        if len(fields) != 4:
            raise RepositoryError('%r is not a line of a pre-push hook' % line.strip())
        _, local, remote_ref, remote = fields
        if not local.strip('0'):
            parts.append(Part(remote_ref, 'deleted', kind='ref'))
            continue
        roots |= set(_git(root, 'rev-list', '--max-parents=0', local).split())
        if not remote.strip('0'):
            state = 'created'
        elif subprocess.run(['git', '-C', root, 'cat-file', '-e', remote + '^{commit}'], capture_output=True).returncode:
            state = 'unknown'
        else:
            newer = subprocess.run(['git', '-C', root, 'merge-base', '--is-ancestor', remote, local], capture_output=True)
            state = 'forced' if newer.returncode else 'updated'
        parts.append(Part(remote_ref, state, kind='ref'))
    if not parts:
        raise Empty('git named no ref to push, as when all is up to date')
    parts += [Part('root', r, kind='root') for r in sorted(roots)]
    return Input('push', tuple(parts), event=event, source=root, time_ns=time.time_ns())
