"""Turn a git repository, or files and texts, into inputs."""
import os
import subprocess
import time

from agent_verifier.match import matches
from agent_verifier.model import Input, Part

LARGEST = 4 * 1024 * 1024               # a larger file is named as unread, not read


class RepositoryError(RuntimeError):
    """Git could not answer. The message holds what it said."""


def _git(root, *args, text=True):
    try:
        r = subprocess.run(['git', '-C', root, *args], capture_output=True)
    except OSError as e:
        raise RepositoryError('git could not be run: %s' % e) from e
    if r.returncode:
        raise RepositoryError('git %s: %s' % (args[0], r.stderr.decode('utf-8', 'replace').strip()))
    return r.stdout.decode('utf-8', 'replace') if text else r.stdout


def _names(out):
    return [x for x in out.split('\0') if x]


def _decode(data):
    """The text of a file, or None when it is binary or not UTF-8."""
    if b'\0' in data[:8192]:
        return None
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


def _read(root, name):
    path = os.path.join(root, name)
    if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > LARGEST:
        return None
    with open(path, 'rb') as f:
        return _decode(f.read())


def _tree(root):
    """Every path that git tracks or would add, and every folder that holds one."""
    files = _names(_git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard'))
    folders = {'/'.join(f.split('/')[:n]) for f in files for n in range(1, f.count('/') + 1)}
    return files, frozenset(files) | frozenset(folders)


def repository(root='.', event=''):
    """The whole repository as it stands: one part per text file."""
    files, tree = _tree(root)
    parts, unread = [], []
    for name in sorted(files):
        if not os.path.lexists(os.path.join(root, name)) or os.path.isdir(os.path.join(root, name)):
            continue                                    # deleted in the working tree, or a submodule
        text = _read(root, name)
        parts.append(Part(name, text)) if text is not None else unread.append(name)
    return Input('change', tuple(parts), event=event, source=root, time_ns=time.time_ns(), tree=tree,
                 unread=tuple(unread))


def change(root='.', base='main', event='', needs=()):
    """What the current branch would add to `base`: each changed file as it stands in the working tree with the text it
    replaces, each commit message, and the branch's name. A file that matches `needs` comes too when it has not
    changed, and then the text it replaces is its own."""
    start = _git(root, 'merge-base', base, 'HEAD').strip()
    files, tree = _tree(root)
    parts, unread = [], []
    changed = _names(_git(root, 'diff', '--name-only', '--no-renames', '-z', start))
    changed += _names(_git(root, 'ls-files', '-z', '--others', '--exclude-standard'))
    old = set(_names(_git(root, 'ls-tree', '-r', '-z', '--name-only', start)))
    for name in sorted(set(changed)):
        path = os.path.join(root, name)
        if os.path.isdir(path):
            continue                                    # a submodule
        before = _decode(_git(root, 'show', '%s:%s' % (start, name), text=False)) if name in old else None
        text = _read(root, name) if os.path.lexists(path) else ''
        if text is None:
            unread.append(name)
        else:
            parts.append(Part(name, text, before=before))
    for name in sorted(set(files) - set(changed)):
        text = _read(root, name) if matches(name, needs) else None
        if text is not None:
            parts.append(Part(name, text, before=text))
    for record in _git(root, 'log', '--format=%H%x00%B%x01', '%s..HEAD' % start).split('\x01'):
        if '\0' in record:
            sha, message = record.strip('\n').split('\0', 1)
            parts.append(Part('commit %s' % sha[:9], message, kind='commit'))
    branch = _git(root, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
    if branch != 'HEAD':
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
