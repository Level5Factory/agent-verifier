"""Turn a git repository, or files and texts, into inputs."""
import os
import subprocess
import time

from agent_verifier.match import matches
from agent_verifier.model import Input, Part

LARGEST = 4 * 1024 * 1024               # a larger file is named as unread, not read
SUBMODULE = '160000'                    # git's mode for one


class RepositoryError(RuntimeError):
    """Git could not answer. The message holds what it said."""


def _git(root, *args, text=True, stdin=None):
    try:
        r = subprocess.run(['git', '-C', root, *args], capture_output=True, input=stdin)
    except OSError as e:
        raise RepositoryError('git could not be run: %s' % e) from e
    if r.returncode:
        raise RepositoryError('git %s: %s' % (args[0], r.stderr.decode('utf-8', 'replace').strip()))
    return r.stdout.decode('utf-8', 'replace') if text else r.stdout


def _names(root, *args):
    """The paths that git gives, apart from one another. A byte that is not UTF-8 stays in them as a surrogate."""
    return [x.decode('utf-8', 'surrogateescape') for x in _git(root, *args, text=False).split(b'\0') if x]


def _shown(name):
    """A path as text: a byte that is not UTF-8 is written out."""
    return name.encode('utf-8', 'surrogateescape').decode('utf-8', 'backslashreplace')


def _decode(data):
    """The text of a file, or None when it is binary or not UTF-8."""
    if b'\0' in data[:8192]:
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
    out, at = dict.fromkeys(ids), 0
    data = _git(root, 'cat-file', '--batch', text=False, stdin='\n'.join(small).encode()) if small else b''
    for name in small:                                  # each is a line that ends in the size, the bytes, and a newline
        start = data.index(b'\n', at) + 1
        at = start + int(data[at:start].split(b' ')[2])
        out[name] = _decode(data[start:at])
        at += 1
    return out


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


def _left_out(root):
    """The tracked files that a sparse checkout keeps out of the working tree: path -> (mode, id)."""
    names = {row[2:] for row in _names(root, 'ls-files', '-t', '-z') if row.startswith('S ')}
    names = {n for n in names if not _there(root, n)}
    return {n: e for n, e in _entries(root, 'ls-files', '-s', '-z').items() if n in names} if names else {}


def _standing(root):
    """What stands in the repository: the files that git tracks or would add, those of them that a sparse checkout
    leaves out, and the path of every file and of every folder that holds one. A file that was deleted is in none of
    them, whether or not git knows yet."""
    below = _git(root, 'rev-parse', '--show-prefix').strip()
    if below:                                           # git names some paths from the top, so they would not be found
        raise RepositoryError('%s is the folder %s of a repository, not its top' % (root, below))
    out = _left_out(root)
    files = [f for f in _names(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
             if f in out or _there(root, f)]
    folders = {'/'.join(f.split('/')[:n]) for f in files for n in range(1, f.count('/') + 1)}
    return files, out, frozenset(map(_shown, files)) | frozenset(map(_shown, folders))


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


def repository(root='.', event=''):
    """The whole repository as it stands: one part per text file. What is not text is named in `unread`, a submodule
    included. A file that a sparse checkout leaves out comes from git's index."""
    files, out, tree = _standing(root)
    stored = _stored(root, [e[1] for e in out.values() if _file(e)])
    parts, unread = [], []
    for name in sorted(files):
        text = stored.get(out[name][1]) if name in out else _read(root, name)
        parts.append(Part(_shown(name), text)) if text is not None else unread.append(_shown(name))
    return Input('change', tuple(parts), event=event, source=root, time_ns=time.time_ns(), tree=tree,
                 unread=tuple(unread))


def change(root='.', base='main', event='', needs=(), branch=None):
    """What the current branch would add to `base`: each changed file as it stands in the working tree with the text it
    replaces, each commit message, and the branch's name. A deleted file has an empty text, and one that was not text
    leaves nothing to look at. A file that matches `needs` comes too when it has not changed, and then the text it
    replaces is its own. What is not text is named in `unread`, and a file that a sparse checkout leaves out comes from
    git's index. `branch` is the branch's name, which must be given where HEAD is detached."""
    start = _git(root, 'merge-base', base, 'HEAD').strip()
    branch = _branch(root, branch)
    files, out, tree = _standing(root)
    parts, unread = [], []
    # a branch could ask in its own .gitmodules that git keep quiet about a submodule
    changed = set(_names(root, 'diff', '--name-only', '--no-renames', '--ignore-submodules=none', '-z', start))
    changed |= set(_names(root, 'ls-files', '-z', '--others', '--exclude-standard'))
    old, now = _entries(root, 'ls-tree', '-r', '-z', start), _entries(root, 'ls-files', '-s', '-z')
    wanted = {name for name in files if name not in changed and matches(name, needs)}
    stored = _stored(root, [old[n][1] for n in changed if _file(old.get(n))]
                     + [out[n][1] for n in changed | wanted if _file(out.get(n))])
    for name in sorted(changed):
        path = os.path.join(root, name)
        before = stored[old[name][1]] if _file(old.get(name)) else None
        folder = os.path.isdir(path) and not os.path.islink(path)
        repository_inside = now.get(name, ('',))[0] == SUBMODULE or name.endswith('/')     # git ends the path of an untracked one so
        if name in out or _there(root, name) and (repository_inside or not folder):
            text = stored.get(out[name][1]) if name in out else _read(root, name)
            parts.append(Part(_shown(name), text, before=before)) if text is not None else unread.append(_shown(name))
        elif before is not None:                        # deleted, or a folder has taken its place
            parts.append(Part(_shown(name), '', before=before))
    for name in sorted(wanted):
        text = stored.get(out[name][1]) if name in out else _read(root, name)
        parts.append(Part(_shown(name), text, before=text)) if text is not None else unread.append(_shown(name))
    log = _git(root, 'log', '-z', '--no-show-signature', '--encoding=UTF-8', '--format=%H%n%B', '%s..HEAD' % start)
    for record in filter(None, log.split('\0')):        # the one byte that no message can hold
        sha, _, text = record.partition('\n')
        parts.append(Part('commit %s' % sha[:9], text, kind='commit'))
    parts.append(Part('branch', branch, kind='branch'))
    return Input('change', tuple(parts), event=event, source=root, time_ns=time.time_ns(), tree=tree,
                 unread=tuple(unread))


def message(files, event='', stdin=None):
    """Texts about to be sent, one part per file. `-` reads standard input."""
    parts = []
    for name in files:
        if name == '-':
            parts.append(Part('message', stdin.read(), kind='message'))
        else:
            with open(name, encoding='utf-8') as f:
                parts.append(Part(name, f.read(), kind='message'))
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
    parts += [Part('root', r, kind='root') for r in sorted(roots)]
    return Input('push', tuple(parts), event=event, source=root, time_ns=time.time_ns())
