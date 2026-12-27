"""The edge, against real git repositories, and the command from end to end."""
import bz2
import contextlib
import gzip
import io
import json
import lzma
import os
import random
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import time
import zipfile
import zlib
from dataclasses import replace

import pytest

from agent_verifier import ENFORCE, Check, Finding, all_, at, cli, compose, config, each, first, gate, new
from agent_verifier import when as when_
from agent_verifier.edge import archives, command, repository

ZERO, GONE = '0' * 40, 'ab' * 20


class Repo:
    def __init__(self, path):
        self.path = path
        path.mkdir(exist_ok=True)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'A Cook')
        self.git('config', 'user.email', 'cook@example.com')
        self.git('config', 'commit.gpgsign', 'false')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.path), *args], capture_output=True, text=True, check=True).stdout.strip()

    def write(self, name, data):
        (self.path / name).parent.mkdir(parents=True, exist_ok=True)
        (self.path / name).write_bytes(data if isinstance(data, bytes) else data.encode())

    def commit(self, message, **files):
        for name, data in files.items():
            self.write(name.replace('_', '.'), data)
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', message)
        return self.git('rev-parse', 'HEAD')


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / 'kitchen')
    r.commit('Start', soup_md='Leek\n', old_md='Old\n', still_md='Still\n')
    return r


def test_a_change(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.git('rm', '-q', 'old.md')
    repo.commit('Add salt\n\nA pinch.', soup_md='Leek\nSalt\n')
    repo.write('café menu.md', 'New\n')
    repo.write('photo.png', b'\x89PNG\0\0')
    repo.write('latin.txt', 'caf\xe9'.encode('latin-1'))
    i = repository.change(str(repo.path), 'main', 'x', needs=['still.*'])
    files = {p.name: (p.text, p.before) for p in i.parts if p.kind == 'file'}
    assert files == {'soup.md': ('Leek\nSalt\n', 'Leek\n'), 'old.md': ('', 'Old\n'), 'café menu.md': ('New\n', None)}
    assert [(p.name, p.text, p.before) for p in i.still] == [('still.md', 'Still\n', 'Still\n')]
    assert [p.text.strip() for p in i.parts if p.kind == 'commit'] == ['Add salt\n\nA pinch.']
    assert [p.text for p in i.parts if p.kind == 'branch'] == ['lunch']
    assert i.unread == ('latin.txt', 'photo.png')
    assert 'photo.png' in i.tree and i.event == 'x'


def test_an_object_that_git_does_not_have_is_an_error(repo):
    for read in (repository._objects, repository._sizes):
        with pytest.raises(repository.RepositoryError, match='git has no object abab'):
            read(str(repo.path), ['ab' * 20])


def test_a_detached_head_needs_the_name_of_its_branch(repo):
    repo.git('checkout', '-q', '--detach')
    repo.commit('Begin')
    with pytest.raises(repository.RepositoryError, match='give its name with --branch'):
        repository.change(str(repo.path))
    for given in ('', ' ', 'HEAD', 'refs/heads/'):
        with pytest.raises(repository.RepositoryError, match='is not the name of a branch'):
            repository.change(str(repo.path), branch=given)
    for given in ('lunch', 'refs/heads/lunch'):
        i = repository.change(str(repo.path), branch=given)
        assert [p.text for p in i.parts if p.kind == 'branch'] == ['lunch']


def test_a_tag_does_not_change_the_name_of_a_branch(repo):
    repo.git('tag', 'lunch')
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.commit('Begin')
    assert [p.text for p in repository.change(str(repo.path)).parts if p.kind == 'branch'] == ['lunch']


def test_what_cannot_be_read_is_named(repo):
    repo.write('still.md', b'\0')
    repo.commit('Make a needed file unreadable')
    repo.git('checkout', '-q', '-b', 'lunch')
    (repo.path / 'shelf').mkdir()
    (repo.path / 'link').symlink_to('shelf')
    i = repository.change(str(repo.path), needs=['still.md'])
    assert i.unread == ('link',) and i.still_unread == ('still.md',)
    assert repository.repository(str(repo.path)).unread == ('link', 'still.md')


def test_a_file_whose_name_is_not_text_is_looked_at(repo):
    with open(os.fsencode(str(repo.path)) + b'/bad\xff.md', 'wb') as f:
        f.write(b'Salt')
    for i in (repository.change(str(repo.path)), repository.repository(str(repo.path))):
        assert [p.text for p in i.parts if p.name == 'bad\\xff.md'] == ['Salt'] and 'bad\\xff.md' in i.tree


def files(i):
    return {p.name: (p.text, p.before) for p in i.parts if p.kind == 'file'}


def test_no_part_of_a_commit_message_is_hidden(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.commit('Fix\x01Salt\n\nMore\x02 salt')
    repo.commit('Taste')
    i = repository.change(str(repo.path))
    assert [p.text.strip() for p in i.parts if p.kind == 'commit'] == ['Taste', 'Fix\x01Salt\n\nMore\x02 salt']


def submodule(repo, name):
    (repo.path / name).mkdir()
    repo.git('update-index', '--add', '--cacheinfo', '160000,%s,%s' % ('ab' * 20, name))
    repo.git('commit', '-q', '-m', 'Add ' + name)


def test_a_submodule(repo):
    submodule(repo, 'gone')
    submodule(repo, 'swapped')
    repo.git('checkout', '-q', '-b', 'lunch')
    submodule(repo, 'new')
    repo.git('rm', '-q', '--cached', 'gone', 'swapped')
    for name in ('gone', 'swapped'):
        (repo.path / name).rmdir()
    repo.write('swapped', 'Salt\n')
    repo.git('add', 'swapped')
    repo.git('commit', '-q', '-m', 'Take two out')
    i = repository.change(str(repo.path))
    assert files(i) == {'gone': ('', None), 'swapped': ('Salt\n', None)} and i.unread == ('new',)
    assert 'gone' not in i.tree
    assert repository.repository(str(repo.path)).unread == ('new',)


def test_a_repository_inside_this_one(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    inner = Repo(repo.path / 'inner')
    inner.commit('Start', soup_md='Leek\n')
    for name in ('inner/', 'inner', 'inner'):           # unknown to git, a submodule, and one that was worked on
        for look in (repository.change, repository.repository):
            assert look(str(repo.path)).unread == (name,)
        repo.commit('Take it in') if name == 'inner/' else inner.commit('More')


def test_a_file_that_gives_way_to_a_folder(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    (repo.path / 'old.md').unlink()
    repo.write('old.md/new.md', 'New\n')
    for _ in range(2):                                  # before it is committed, and after
        assert files(repository.change(str(repo.path))) == {'old.md': ('', 'Old\n'), 'old.md/new.md': ('New\n', None)}
        repo.commit('Swap')


def test_a_deleted_file_that_was_not_text(repo):
    repo.write('photo.png', b'\0')
    repo.commit('Add a photo')
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.write('passing.md', 'Salt\n')
    repo.git('add', 'passing.md')
    (repo.path / 'passing.md').unlink()                 # added and taken away again, which is no change at all
    with pytest.raises(repository.Empty):
        repository.change(str(repo.path))
    (repo.path / 'photo.png').unlink()
    i = repository.change(str(repo.path))
    assert files(i) == {'photo.png': ('', None)} and i.unread == () and 'photo.png' not in i.tree


def test_a_deleted_file_is_not_in_the_tree(repo):
    repo.commit('Add far', **{'far/away/a_md': 'Far\n'})
    repo.git('checkout', '-q', '-b', 'lunch')
    (repo.path / 'far' / 'away' / 'a.md').unlink()
    for _ in range(2):                                  # before git knows, and after
        for look in (repository.change, repository.repository):
            assert look(str(repo.path)).tree == {'soup.md', 'old.md', 'still.md'}
        repo.git('add', '-A')


def test_nothing_is_read_through_a_link_to_a_folder(repo, tmp_path):
    repo.commit('Add docs', **{'docs/a_md': 'Ours\n'})
    (tmp_path / 'other').mkdir()
    (tmp_path / 'other' / 'a.md').write_text('Not ours\n')
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.git('rm', '-q', 'docs/a.md')
    (repo.path / 'docs').symlink_to(tmp_path / 'other')
    i = repository.change(str(repo.path))
    assert files(i) == {'docs/a.md': ('', 'Ours\n')} and i.unread == ('docs',)
    repo.git('reset', '-q')                             # git still tracks docs/a.md
    whole = repository.repository(str(repo.path))
    assert 'Not ours\n' not in [p.text for p in whole.parts] and 'docs/a.md' not in whole.tree and 'docs' in whole.tree


def test_a_large_file_is_named_and_not_read(repo, monkeypatch):
    monkeypatch.setattr(repository, 'LARGEST', 5)
    repo.write('five.md', '12345')
    repo.write('six.md', '123456')
    i = repository.repository(str(repo.path))
    assert 'five.md' in files(i) and i.unread == ('six.md', 'still.md')


def test_a_file_that_a_sparse_checkout_leaves_out(repo):
    repo.write('far/old.md', 'Far\n')
    repo.write('far/photo.png', b'\0')
    repo.commit('Add far')
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.write('far/old.md', 'Far, with salt\n')
    repo.write('far/new.md', 'Salt\n')
    repo.write('far/new.png', b'\0')
    repo.commit('Change far')
    repo.git('sparse-checkout', 'set', '--no-cone', '/*', '!/far/')
    assert not (repo.path / 'far').exists()
    i = repository.change(str(repo.path), needs=['far/*'])
    assert files(i) == {'far/old.md': ('Far, with salt\n', 'Far\n'), 'far/new.md': ('Salt\n', None)}
    assert i.unread == ('far/new.png',) and i.still_unread == ('far/photo.png',)
    whole = repository.repository(str(repo.path))
    assert files(whole)['far/new.md'] == ('Salt\n', None) and whole.unread == ('far/new.png', 'far/photo.png')


def test_a_branch_cannot_hide_its_submodule(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.write('.gitmodules', '[submodule "lib"]\n\tpath = lib\n\turl = https://example.com/lib\n\tignore = all\n')
    repo.git('add', '.gitmodules')
    submodule(repo, 'lib')
    assert repository.change(str(repo.path)).unread == ('lib',)


def kept_as(repo, name, data, attributes):
    """Keep these bytes in git, on a branch that then asks for another text in the working tree, and check it out."""
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.write(name, data)
    repo.commit('Add ' + name)
    repo.write('.gitattributes', '%s %s\n' % (name, attributes))
    repo.git('add', '.gitattributes')                   # and nothing else: git would read the file anew by them
    repo.git('commit', '-q', '-m', 'Ask for another text')
    (repo.path / name).unlink()
    repo.git('checkout', '-q', '--', name)


@pytest.mark.parametrize('encoding, shown', [('UTF-16LE', 'Salt’\n'.encode('utf-16le')), ('UTF-7', b'Salt+IBk')])
def test_a_branch_cannot_hide_a_text_from_the_checks(repo, encoding, shown):
    kept_as(repo, 'cook.sh', 'Salt’\n', 'working-tree-encoding=' + encoding)
    assert (repo.path / 'cook.sh').read_bytes().startswith(shown)
    for look in (repository.change, repository.repository):
        i = look(str(repo.path))
        assert files(i)['cook.sh'] == ('Salt’\n', None) and 'cook.sh' not in i.unread
        repo.write('new.sh', 'New\n')                   # one without the attribute, which git does not know yet
        assert files(look(str(repo.path)))['new.sh'] == ('New\n', None)


@pytest.mark.parametrize('data, attributes', [('$Id: Salt $\n', 'ident'), ('Salt’\r\n', 'text working-tree-encoding=UTF-7')])
def test_a_checkout_that_git_takes_for_edited(repo, data, attributes):
    repo.write('cook.sh', '$Id$\n')
    repo.commit('Add cook')
    kept_as(repo, 'cook.sh', data, attributes)
    os.utime(repo.path / 'cook.sh', (1, 1))             # so that git compares the texts, and not the times alone
    assert 'cook.sh' in repo.git('diff', '--name-only').split()
    assert files(repository.change(str(repo.path)))['cook.sh'] == (data, '$Id$\n')
    assert files(repository.repository(str(repo.path)))['cook.sh'] == (data, None)


def test_an_edit_that_git_would_keep_otherwise_is_refused(repo):
    kept_as(repo, 'cook.sh', 'Salt’\n', 'working-tree-encoding=UTF-7')
    repo.write('cook.sh', 'Pepper+IBk\n')
    for look in (repository.change, repository.repository):
        with pytest.raises(repository.RepositoryError, match='cook.sh: .gitattributes sets working-tree-encoding=UTF-7'):
            look(str(repo.path))


def test_an_attribute_without_a_value_asks_for_nothing(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.write('.gitattributes', 'a.md working-tree-encoding=\nb.md working-tree-encoding=UTF-7\n')
    repo.write('a.md', 'Salt\n')
    assert files(repository.change(str(repo.path)))['a.md'] == ('Salt\n', None)
    repo.write('b.md', 'Salt\n')
    with pytest.raises(repository.RepositoryError, match='^b.md: .gitattributes sets working-tree-encoding=UTF-7'):
        repository.change(str(repo.path))


def test_a_changed_text_that_looks_unchanged_is_looked_at(repo):
    kept_as(repo, 'soup.md', 'Leek\r\n', 'text')         # for git, the text of main once it has cleaned the line's end
    assert 'soup.md' not in repo.git('diff', '--name-only', 'main').split()
    assert files(repository.change(str(repo.path)))['soup.md'] == ('Leek\r\n', 'Leek\n')


def test_a_commit_cannot_hide_its_message(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.git('-c', 'i18n.commitEncoding=IBM037', 'commit', '-q', '--allow-empty', '-m', 'Salt')
    assert 'Salt' in [p.text.strip() for p in repository.change(str(repo.path)).parts if p.kind == 'commit']
    repo.commit('Leek')
    assert [p.text.strip() for p in repository.change(str(repo.path)).parts if p.kind == 'commit'].count('Leek') == 1


@pytest.mark.parametrize('form', ['%s', '%s\n', '\n%s', 'hawser'])
@pytest.mark.parametrize('end', ['\n', '\r\n'])
def test_a_file_that_git_lfs_keeps_is_named(repo, form, end):
    """Also where an editor saved the pointer: git-lfs takes it all the same, and sends the file."""
    text = 'version https://git-lfs.github.com/spec/v1\next-0-case-turn sha256:%s\noid sha256:%s\nsize 5' % ('cd' * 32, 'ab' * 32)
    repo.write('soup.md', (form % text if '%' in form else text.replace('git-lfs', form)).replace('\n', end))
    assert repository.change(str(repo.path)).unread == ('soup.md',)


def test_a_text_below_the_first_line_of_git_lfs_is_looked_at(repo):
    repo.write('soup.md', 'version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 5\nSalt\n' % ('ab' * 32))
    assert files(repository.change(str(repo.path)))['soup.md'][0].endswith('Salt\n')


def test_the_old_text(repo, monkeypatch):
    many = {'n%d.md' % n: ('%d\n' % n) * n for n in range(1, 40)}          # of many lengths, as one answer of git holds them all
    for name, text in {**many, 'same.md': many['n7.md'], 'empty.md': '', 'large.md': 'x' * 200, 'photo.png': 'a\0'}.items():
        repo.write(name, text)
    repo.commit('Add many')
    repo.git('checkout', '-q', '-b', 'lunch')
    monkeypatch.setattr(repository, 'LARGEST', 150)
    for name in [*many, 'same.md', 'empty.md', 'large.md', 'photo.png']:
        repo.write(name, 'New')
    got = files(repository.change(str(repo.path)))
    assert got == {**{name: ('New', text) for name, text in many.items()}, 'same.md': ('New', many['n7.md']),
                   'empty.md': ('New', ''), 'large.md': ('New', None), 'photo.png': ('New', None)}


def test_a_folder_inside_a_repository_is_refused(repo):
    repo.write('a/b.md', 'Deep\n')
    for look in (repository.change, repository.repository):
        with pytest.raises(repository.RepositoryError, match='the folder a/ of a repository'):
            look(str(repo.path / 'a'))


def test_the_whole_repository(repo):
    repo.write('a/b/deep.md', 'Deep\n')
    (repo.path / 'soup.md').unlink()
    i = repository.repository(str(repo.path))
    assert [p.name for p in i.parts] == ['a/b/deep.md', 'old.md', 'still.md']
    assert i.tree == {'a', 'a/b', 'a/b/deep.md', 'old.md', 'still.md'}


def test_a_push(repo):
    first = repo.git('rev-parse', 'HEAD')
    second = repo.commit('Two')
    repo.git('checkout', '-q', '-b', 'side', first)
    side = repo.commit('Side')
    (repo.path / '.git' / 'info').mkdir(exist_ok=True)
    (repo.path / '.git' / 'info' / 'grafts').write_text('%s %s\n' % (side, second))        # as if it came after the second
    lines = ['refs/heads/x %s refs/heads/%s %s' % x for x in (
        (second, 'new', ZERO), (second, 'on', first), (side, 'back', second), (ZERO, 'gone', first), (second, 'far', 'ab' * 20))]
    i = repository.push(str(repo.path), lines)
    assert [(p.name[11:], p.text) for p in i.parts if p.kind == 'ref'] == [
        ('new', 'created'), ('on', 'updated'), ('back', 'forced'), ('gone', 'deleted'), ('far', 'unknown')]
    assert [p.text for p in i.parts if p.kind == 'root'] == [first]
    with pytest.raises(repository.RepositoryError):
        repository.push(str(repo.path), ['one two'])


CHANGE = frozenset({'change'})


def look(name, run, **more):
    return Check('t.' + name, run, CHANGE, **more)


def _lead_nowhere(i):
    return [Finding('t.links', p.name, 'leads nowhere', '', n, about=line) for p in i.parts if p.kind == 'file'
            for n, line in enumerate(p.text.split('\n'), 1) if line.startswith('to ') and line[3:] not in i.tree]


SALTS = look('salt', lambda i: [Finding('t.salt', p.name, 'has salt', '', n, about=line) for p in i.parts if p.kind != 'branch'
                               for n, line in enumerate(p.text.split('\n'), 1) if 'salt' in line], level=ENFORCE)
LEADS = look('links', _lead_nowhere, needs=('*.md',))
NAMES = look('names', lambda i: [Finding('t.names', x, 'has a capital letter', line=1, about=x) for x in sorted(i.tree) if x != x.lower()])
PLAN = look('plan', lambda i: [] if any(p.name == 'plan' and p.text for p in i.parts) else [Finding('t.plan', 'plan', 'is missing or unreadable', line=1, about='plan')], needs=('plan',))
UNREAD = look('unread', lambda i: [Finding('t.unread', x, 'is no text', line=1, about=x) for x in i.unread])
GROWN = look('grown', lambda i: [Finding('t.grown', p.name, 'grew') for p in i.parts if p.kind == 'file' and len(p.text) > len(p.before or '')])
PAGES = look('pages', lambda i: [Finding('t.pages', p.name, 'has salt', '', n, about=x) for p in i.parts for n, x in enumerate(p.text.splitlines(), 1) if 'salt' in x])
ISSUE = look('issue', lambda i: [Finding('t.issue', p.name, 'names no issue', line=1, about='x') for p in i.parts if p.kind == 'commit'])
# these are about what the change does, and would have said the same of an untouched file before it
FORGOTTEN = look('forgotten', lambda i: [Finding('t.forgotten', p.name, 'has no new line') for p in i.parts if p.name == 'log' and p.text == p.before], needs=('log',))
MISSING = look('missing', lambda i: [Finding('t.missing', 'log', 'was not touched')] if 'log' in i.tree and not any(p.name == 'log' for p in i.parts) else [])
WHOLE = look('whole', lambda i: [Finding('t.whole', 'change', 'names no issue', line=1, about='x')])


@pytest.mark.parametrize(('suite', 'before', 'after', 'found', 'known'), [
    # lines
    (SALTS, {'a': 'salt'}, {'a': 'x\nsalt'}, [], 1), (SALTS, {'a': 'salt'}, {'a': 'salt\nsalt'}, [('a', 2)], 1), (SALTS, {'a': 'salt\nsalt'}, {'a': 'salt'}, [], 1),
    (SALTS, {'a': 'x'}, {'a': 'x\nsalt'}, [('a', 2)], 0), (SALTS, {}, {'a': 'salt'}, [('a', 1)], 0), (SALTS, {'a': 'salt x'}, {'a': 'salt y'}, [('a', 1)], 0),
    (SALTS, {'a': 'salt x\ny'}, {'a': 'y\nsalt z'}, [('a', 2)], 0), (SALTS, {'a': 'salt'}, {'a': None, 'b': 'salt'}, [('b', 1)], 0),
    (SALTS, {'a': 'salt', 'b': 'x'}, {'b': 'salt'}, [('b', 1)], 0),
    # what another file changes: a line that nobody touched can go wrong, and one that was wrong stays so
    (LEADS, {'n.md': 'to a\n\nto b', 'b': 'x'}, {'a': 'x', 'b': None}, [('n.md', 3)], 0), (LEADS, {'n.md': 'to a'}, {'b': 'x'}, [], 1),
    (LEADS, {'n.md': 'to d/e', 'd/e/f': 'x'}, {'d/e/f': None}, [('n.md', 1)], 0), (LEADS, {'n.md': 'to d/x'}, {'d/y': 'x'}, [], 1),
    (each(config._parts, LEADS), {'n.md': 'to b', 'b': 'x'}, {'n.md': 'to b\n', 'b': None}, [('n.md', 1)], 0),
    # a gate and a guard see what is left
    (gate(SALTS, LEADS), {'a': 'salt', 'n.md': 'x'}, {'a': 'x\nsalt', 'n.md': 'to b'}, [('n.md', 1)], 1),
    (gate(SALTS, LEADS), {'a': 'x'}, {'a': 'salt', 'n.md': 'to b'}, [('a', 1)], 0),
    (each(config._parts, gate(SALTS, LEADS)), {'n.md': 'salt'}, {'n.md': 'salt\nto b'}, [('n.md', 2)], 1),
    (when_(lambda i: any(p.name == 'd' for p in i.parts), LEADS), {'n.md': 'to a'}, {'d': 'x'}, [], 1),
    (each(config._parts, when_(lambda i: any(p.name == 'd' for p in i.parts), LEADS)), {'n.md': 'to a'}, {'d': 'x', 'e': 'x'}, [], 1),
    (when_(lambda i: 'p' in i.unread, LEADS), {'n.md': 'to a', 'p': 'x'}, {'p': b'\0'}, [], 1),
    (first(when_(lambda i: any(p.name == 'd' for p in i.parts), LEADS), NAMES), {'n.md': 'to a', 'B': 'x'}, {'d': 'x'}, [], 1),
    # names, and what is no text
    (NAMES, {'A': 'x'}, {'B': b'\0', 'C/d': 'x'}, [('A', 1), ('B', 1), ('C', 1), ('C/d', 1)], 0), (NAMES, {'A/b': 'x'}, {'A/c': 'x'}, [('A', 1), ('A/b', 1), ('A/c', 1)], 0),
    (PLAN, {'plan': 'x'}, {'plan': b'\0'}, [('plan', 1)], 0), (PLAN, {'plan': 'x'}, {'plan': None}, [('plan', 1)], 0), (PLAN, {'plan': b'\0'}, {'plan': b'\0\0'}, [('plan', 1)], 0),
    (PLAN, {'plan': b'\0'}, {'a': 'x'}, [('plan', 1)], 0), (PLAN, {'plan': ''}, {'a': 'x'}, [('plan', 1)], 0), (PLAN, {}, {'a': 'x'}, [('plan', 1)], 0), (UNREAD, {'p': b'\0', 'q': 'x'}, {'p': b'\0\0', 'q': b'\0'}, [('p', 1), ('q', 1)], 0),
    (each(config._parts, UNREAD), {'p': b'\0', 'q': 'x'}, {'p': b'\0\0', 'q': b'\0'}, [('p', 1), ('q', 1)], 0),
    # what is about the change is new with it
    (GROWN, {'a': 'x'}, {'a': 'xx'}, [('a', 0)], 0), (each(config._parts, GROWN), {'a': 'x', 'b': 'y'}, {'a': 'xx', 'b': 'z'}, [('a', 0)], 0),
    (FORGOTTEN, {'a': 'x', 'log': 'x'}, {'a': 'y'}, [('log', 0)], 0), (FORGOTTEN, {'a': 'x', 'log': 'x'}, {'a': 'y', 'log': 'y'}, [], 0),
    (MISSING, {'a': 'x', 'log': 'x'}, {'a': 'y'}, [('log', 0)], 0), (all_(SALTS, MISSING), {'a': 'salt', 'log': 'x'}, {'a': 'x\nsalt'}, [('log', 0)], 1),
    # the other ways to count lines
    (PAGES, {'a': 'x\x0c\n\nsalt\n\ny\n\n'}, {'a': 'x\x0c\n\ny\n\nmore salt\n\n'}, [('a', 6)], 0), (PAGES, {'a': 'x\rsalt\ry'}, {'a': 'x\rmore salt\ry'}, [('a', 2)], 0), (PAGES, {'a': 'x\rsalt'}, {'a': 'x\ry\rsalt'}, [], 1),
    (SALTS, {'a': 'x\nsalt\n'}, {'a': 'x\r\nsalt\r\n'}, [], 1),
    (ISSUE, {'a': 'x'}, {'a': 'y'}, [('commit', 1)], 0), (WHOLE, {'a': 'x'}, {'a': 'y'}, [('change', 1)], 0),
    # each is counted once, and not at all where it is named anyway
    (all_(SALTS, SALTS, each(config._parts, LEADS), at(1, SALTS)), {'a': 'salt', 'n.md': 'to b'}, {'a': 'salt\n', 'b.md': 'x'}, [], 3)])
def test_only_what_a_change_brings_is_new(tmp_path, suite, before, after, found, known):
    repo = Repo(tmp_path / 'kitchen')
    for name, data in {'other': 'x', **before}.items():
        repo.write(name, data)
    repo.commit('Start')
    repo.git('checkout', '-q', '-b', 'lunch')
    for name, data in after.items():
        repo.write(name, data) if data is not None else (repo.path / name).unlink()
    repo.commit('Change')
    only = new(suite)
    assert compose.looks_back(only) and not compose.looks_back(suite)
    needs = [x for c in compose.checks_in(suite) for x in c.needs]
    i = repository.change(str(repo.path), needs=needs, back=True)
    now, plain = compose.over(only, [i]), compose.over(suite, [i])
    assert [(f.where.split(' ')[0], f.line) for f in now.findings] == found and len(now.known) == known
    assert {*now.findings, *now.known} >= {*plain.findings} and not {*now.findings} & {*now.known}


def test_where_nothing_is_there_to_compare_with_every_finding_counts(repo):
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.write('soup.md', 'salt\nto nowhere')
    suite = all_(SALTS, LEADS, PLAN)
    for i in (repository.repository(str(repo.path)), repository.change(str(repo.path))):
        assert i.was is None and compose.over(new(suite), [i]).findings == compose.over(suite, [i]).findings != []


PACK = '''
from agent_verifier import Check, Finding, Fixture, Input, Pack, Part
def checks(s):
    def salt(i):
        if any('BREAK' in p.text for p in i.parts):
            raise RuntimeError('broken')
        return [Finding('kitchen.salt', p.name, 'has salt', 'use less', 2, about='Salt') for p in i.parts if 'Salt' in p.text]
    return [Check('kitchen.salt', salt, frozenset({'change', 'message'}))]
def change(text):
    return Input('change', (Part('f', text),))
pack = Pack('kitchen', (1, 0), checks, fixtures=[
    Fixture('kitchen.salt', %s, change('Salt')), Fixture('kitchen.salt', False, change('Rice'))])
'''


@pytest.fixture
def run(repo, capsys, monkeypatch):
    repo.write('checks.py', PACK % 'True')
    repo.write('verifier.toml', '[pack.kitchen]\npath = "checks.py"\nlevel = "enforce"\n[suite.x]\nall = ["kitchen"]\n')
    repo.commit('Checks')
    repo.git('checkout', '-q', '-b', 'lunch')
    repo.commit('Begin')

    def go(*args, stdin=''):
        monkeypatch.setattr('sys.stdin', io.StringIO(stdin))
        code = cli.main(['--root', str(repo.path), *args])
        out = capsys.readouterr()
        return code, out.out + out.err
    return go


def test_exit_codes(run, repo):
    assert run('run', 'x')[0] == 0
    repo.write('soup.md', 'Leek\nSalt\n')
    code, out = run('run', 'x')
    assert code == 1 and 'soup.md:2: enforce: has salt [kitchen.salt]' in out and 'fix: use less' in out
    repo.write('soup.md', 'BREAK\n')
    code, out = run('run', 'x')
    assert code == 3 and 'kitchen.salt could not finish: RuntimeError: broken' in out
    assert run('run', 'x', '--base', 'nowhere')[0] == 2
    repo.git('checkout', '-q', '--orphan', 'apart')
    repo.commit('Apart')
    code, out = run('run', 'x')
    assert code == 2 and 'git merge-base: exit status 1' in out     # with no commit in common, it says nothing itself
    assert run('run', 'y')[0] == 4
    refs = 'refs/heads/lunch %s refs/heads/lunch %s' % (repo.git('rev-parse', 'HEAD'), ZERO)
    assert run('run', 'x', '--push', stdin=refs)[0] == 3    # no check of the suite reads a push
    repo.write('verifier.toml', 'packs = 3')
    assert run('run', 'x')[0] == 2
    (repo.path / 'verifier.toml').unlink()
    code, out = run('run', 'x')
    assert code == 4 and 'nothing was checked' in out


def test_only_new_findings_count(run, repo):
    repo.git('checkout', '-q', 'main')
    repo.write('soup.md', 'Salt\nLeek\n')
    repo.commit('Soup')
    repo.git('checkout', '-q', '-B', 'lunch')
    repo.write('soup.md', 'Salt\nLeek\nHot\n')
    assert run('run', 'x')[0] == 1
    repo.write('verifier.toml', (repo.path / 'verifier.toml').read_text().replace('["kitchen"]', '[{ only = "new", run = "kitchen" }]'))
    code, out = run('run', 'x')
    assert code == 0 and '0 finding(s), 1 finding(s) that were there before' in out
    assert run('run', 'x', '--quiet') == (0, '')
    assert run('run', 'x', '--message', '-', stdin='Salt')[0] == 1
    repo.write('rice.md', 'Salt\n')
    code, out = run('run', 'x', '--format', 'json')
    d = json.loads(out)
    assert code == 1 and [f['where'] for f in d['known']] == ['soup.md'] and [f['where'] for f in d['findings']] == ['rice.md']
    repo.write('verifier.toml', (repo.path / 'verifier.toml').read_text().replace('"enforce"', '"shadow"'))
    assert run('run', 'x')[1].endswith('0 finding(s), 1 in shadow\n')


def test_a_base_that_breaks_the_check_is_no_pass(run, repo):
    repo.git('checkout', '-q', 'main')
    repo.commit('Soup', soup_md='Salt\nBREAK\n')
    repo.git('checkout', '-q', '-B', 'lunch')
    repo.write('verifier.toml', (repo.path / 'verifier.toml').read_text().replace('["kitchen"]', '[{ only = "new", run = "kitchen" }]').replace('"enforce"', '"warn"'))
    repo.write('soup.md', 'Salt\nLeek\n')
    code, out = run('run', 'x')
    assert code == 3 and 'soup.md:2: warn: has salt' in out and 'kitchen.salt could not finish: on the files before the change: RuntimeError: broken' in out
    repo.write('soup.md', 'Leek\n')
    assert run('run', 'x')[0] == 0


def test_a_new_secret_beside_an_old_one_is_no_old_finding(run, repo):
    """All private keys begin with the same line. And what is left out names no hidden file either."""
    key = '-----BEGIN PRIVATE' + ' KEY-----\n%s\n-----END PRIVATE' + ' KEY-----\n'
    old, new = (key % ''.join(random.Random(n).choices('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnop0123456789+/', k=64)) for n in range(2))
    pack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'packs', 'disclosure', 'agent_verifier_disclosure')
    conf = repo.path.parent / 'verifier.toml'           # apart, as it holds the term
    conf.write_text('[pack.disclosure]\npath = %s\nsettings = { terms = ["Wren"], required = false }\n[pack.kitchen]\npath = "kitchen/checks.py"\nlevel = "enforce"\n'
                    '[suite.x]\nall = [{ only = "new", run = { all = ["disclosure", "kitchen"] } }]\n' % json.dumps(pack))
    repo.git('checkout', '-q', 'main')
    repo.commit('Old', server_pem=old, wren_md='Leek\nSalt\n')
    repo.git('checkout', '-q', '-B', 'lunch')
    repo.commit('Soup', wren_md='Leek\nSalt\nHot\n')
    for text, line in (old + 'more\n', 0), (new, 1), (old + new, 4):
        repo.write('server.pem', text)
        code, out = run('--config', str(conf.parent), 'run', 'x', '--format', 'json')
        d = json.loads(out)
        assert code == bool(line) and [(f['where'], f['line']) for f in d['findings']] == [('server.pem', line)] * bool(line)
        assert 'wren' not in out.lower() and [f['where'] for f in d['known']] == ['(hidden)']


def test_the_lowest_level_that_fails(run, repo):
    for level in ('ask', 'warn'):
        repo.write('verifier.toml', re.sub('"(enforce|ask)"', '"%s"' % level, (repo.path / 'verifier.toml').read_text()))
        repo.write('soup.md', 'Salt\n')
        for more, code, verdict in ((['--quiet'], 0, 'pass'), (['--fail-on', level], 1, 'fail')):
            got, out = run('run', 'x', *more)
            assert got == code and ': %s: has salt' % level in out and '\n%s: ' % verdict in out


def test_messages_and_json(run, repo):
    code, out = run('run', 'x', '--message', '-', '--format', 'json', stdin='Salt, please')
    d = json.loads(out)
    assert code == 1 and d['outcome'] == 'fail' and d['ran'] == 1
    assert d['findings'] == [{'rule': 'kitchen.salt', 'level': 'enforce', 'where': 'message', 'line': 2, 'why': 'has salt',
                              'fix': 'use less'}]
    assert run('run', 'x', '--message', str(repo.path / 'absent'))[0] == 2


def test_an_empty_input_is_not_a_pass(run, repo, tmp_path):
    (tmp_path / 'subject').write_text('Rice')
    subject = str(tmp_path / 'subject')
    repo.git('checkout', '-q', 'main')
    for args, why in ((('--message', '-'), 'the text from standard input is empty'),
                      (('--message', subject, '-'), 'the text from standard input is empty'),
                      ((), 'the branch main adds no file and no commit to main')):
        for stdin in ('', ' \n'):
            code, out = run('run', 'x', *args, stdin=stdin)
            assert code == 4 and 'nothing was checked: ' + why in out
            code, out = run('run', 'x', *args, '--format', 'json', stdin=stdin)
            assert code == 4 and json.loads(out)['outcome'] == 'nothing'
    assert run('run', 'x', '--message', subject)[0] == 0
    Repo(tmp_path / 'bare')
    code, out = run('--root', str(tmp_path / 'bare'), '--config', str(repo.path), 'run', 'x', '--all')
    assert code == 4 and 'the repository holds no text, and 0 file(s)' in out
    (tmp_path / 'bare' / 'photo.png').write_bytes(b'\0')
    code, out = run('--root', str(tmp_path / 'bare'), '--config', str(repo.path), 'run', 'x', '--all')
    assert code == 4 and 'the repository holds no text, and 1 file(s)' in out


def test_each_text_is_looked_at(run, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for args in (('-', 'message'), ('message', '-')):   # a file with the name that standard input goes by
        for file, stdin in (('Salt', 'Rice'), ('Rice', 'Salt')):
            (tmp_path / 'message').write_text(file)
            assert run('run', 'x', '--message', *args, stdin=stdin)[0] == 1


@pytest.mark.parametrize('old, new, code', [
    ("raise RuntimeError('broken')", 'raise SystemExit(0)', 3),             # in a check
    ('def checks(s):', 'def checks(s):\n    raise SystemExit(0)', 2),        # while the checks are made
    ('def change', 'raise SystemExit(0)\ndef change', 2),                   # while the pack is loaded
])
def test_a_pack_that_exits_is_not_a_pass(run, repo, old, new, code):
    assert old in PACK
    repo.write('checks.py', (PACK % 'True').replace(old, new, 1))
    assert run('run', 'x', '--message', '-', stdin='BREAK')[0] == code


def test_fixtures(run, repo):
    assert run('test')[0] == 0
    repo.write('checks.py', PACK % 'False')
    code, out = run('test', 'kitchen')
    assert code == 1 and 'nothing shows that it can fail' in out and 'gives a finding' in out
    repo.write('checks.py', (PACK % 'True').replace("False, change('Rice')", "True, change('Salt')"))
    code, out = run('test', 'kitchen')
    assert code == 1 and 'nothing shows that it can pass' in out
    repo.write('checks.py', "from agent_verifier import Pack\npack = Pack('kitchen', (1, 0), lambda s: [])\n")
    code, out = run('test', 'kitchen')
    assert code == 1 and 'makes no check' in out


def test_the_output_tells_of_every_file_that_was_not_checked(run, repo):
    names = sorted('photo%d.png' % n for n in range(12))
    for name in names:
        repo.write(name, b'\0')
    code, out = run('run', 'x', '--quiet')
    assert code == 0 and '): 12\n    12 *.png, such as photo0.png\npass: ' in out and out.endswith(', 12 not checked\n')
    assert all(name + '\n' in run('run', 'x', '--full')[1] for name in names)
    assert json.loads(run('run', 'x', '--format', 'json')[1])['unread'] == names


def test_no_name_adds_a_line_or_a_command(run, repo):
    for name in ('a\npass: 5 check(s) ran.md', '::warning::x.md', 'b\x1b[2J.md'):
        repo.write(name, 'Salt')
        repo.write(name + '.png', b'\0')
    _, out = run('run', 'x')
    lines = [line.strip() for line in out.splitlines()]
    assert '\x1b' not in out and not any(line.startswith(('::', 'pass: 5')) for line in lines)
    assert 'a\\npass: 5 check(s) ran.md.png' in lines and '"::warning::x.md.png"' in lines


def test_no_name_in_an_error_adds_a_line(run, repo):
    repo.write('.gitattributes', '*.md working-tree-encoding=UTF-7\n')
    repo.write('a\npass: 5 check(s) ran.md', 'Salt')
    code, out = run('run', 'x')
    assert code == 2 and len(out.splitlines()) == 1 and 'a\\npass: 5 check(s) ran.md: .gitattributes sets' in out


def test_an_output_that_cannot_hold_a_name(run, repo):
    repo.write('café.md', 'Salt')
    for form in ('text', 'json'):
        r = subprocess.run([sys.executable, '-m', 'agent_verifier', '--root', str(repo.path), 'run', 'x', '--format', form],
                           capture_output=True, text=True, env={'PYTHONIOENCODING': 'ascii', 'PATH': os.environ['PATH'],
                                                                'PYTHONPATH': str(repository.__file__).rsplit('/', 3)[0]})
        assert r.returncode == 1 and r.stderr == ''
        assert json.loads(r.stdout)['findings'][0]['where'] == 'café.md' if form == 'json' else 'caf\\xe9.md:2: enforce' in r.stdout


def test_a_fault_of_the_verifier_is_not_a_finding(run, monkeypatch):
    def fail(*args):
        raise RuntimeError('lost')
    monkeypatch.setattr(repository, 'change', fail)
    code, out = run('run', 'x')
    assert code == 3 and 'RuntimeError: lost' in out


def test_a_change_cannot_loosen_its_own_check(run, repo, tmp_path):
    repo.git('worktree', 'add', '-q', str(tmp_path / 'trusted'), 'main')
    repo.write('checks.py', "from agent_verifier import Check, Pack\n"
               "pack = Pack('kitchen', (1, 0), lambda s: [Check('kitchen.salt', lambda i: [], frozenset({'change'}))])\n")
    repo.write('soup.md', 'Salt\n')
    assert run('run', 'x')[0] == 0
    assert run('--config', str(tmp_path / 'trusted'), 'run', 'x')[0] == 1
    assert run('--config', str(tmp_path / 'nowhere'), 'run', 'x')[0] == 4


def test_a_check_that_a_setting_brings_needs_fixtures_too(run, repo):
    repo.write('checks.py', (PACK % 'True').replace("frozenset({'change', 'message'}))]", "frozenset({'change', 'message'}))] + s['more'] * [\n"
               "        Check('kitchen.more', lambda i: [], frozenset({'change'}))]").replace('checks, fix', "checks, {'more': 0}, fix"))
    assert run('test')[0] == 0
    with open(repo.path / 'verifier.toml', 'a') as f:
        f.write('[pack.kitchen.settings]\nmore = 1\n')
    code, out = run('test')
    assert code == 1 and 'kitchen.more has no fixture that it must find' in out and 'kitchen.more has no fixture that it must leave' in out


def test_the_branch_can_be_given(run, repo):
    repo.git('checkout', '-q', '--detach')
    assert run('run', 'x')[0] == 2 and run('run', 'x', '--branch', 'lunch')[0] == 0


@pytest.mark.parametrize('args', [('--config', '', 'run', 'x'), ('--root', '', 'run', 'x'), ('run', 'x', '--base', ''),
                                  ('run', 'x', '--branch', ' ')])
def test_an_empty_value_is_refused(run, args):
    with pytest.raises(SystemExit) as e:
        run(*args)
    assert e.value.code == 2


NEEDS = '''
from agent_verifier import Check, Finding, Pack
def checks(s):
    def look(name):
        return lambda i: [Finding(name, p.name, 'seen') for p in i.parts if p.kind == 'file'] + [
            Finding(name, x, 'not read') for x in i.unread]
    return [Check('menu.' + n, look('menu.' + n), frozenset({'change'}), needs=needs) for n, needs in (
        ('soup', ('soup.*', 'docs/**')), ('all', ()))]
pack = Pack('menu', (1, 0), checks)
'''


@pytest.mark.parametrize('suite, expected', [
    ('all = ["menu"]', {('all', 'a.py'), ('soup', 'a.py'), ('soup', 'soup.md'), ('soup', 'docs/x.png'), ('soup', 'docs/index.md')}),
    ('all = [{ when = { path = "docs/**" }, run = "menu" }]', set()),
    ('all = [{ when = { path = "b*" }, run = "menu" }]', set()),                # the name of a branch is no path
    ('first = [{ when = { path = "docs/**" }, run = "menu.soup" }, "menu.all"]', {('all', 'a.py')}),
    ('all = [{ each = "part", run = { when = { path = "a.py" }, run = "menu" } }]',
     {('all', 'a.py'), ('soup', 'a.py'), ('soup', 'soup.md'), ('soup', 'docs/x.png'), ('soup', 'docs/index.md')}),
])
def test_what_one_check_needs_changes_nothing_for_another(run, repo, suite, expected):
    repo.git('checkout', '-q', 'main')
    repo.write('checks.py', NEEDS)
    repo.write('verifier.toml', '[pack.menu]\npath = "checks.py"\n[suite.x]\n%s\n' % suite)
    repo.write('docs/index.md', 'Index\n')
    repo.write('docs/x.png', b'\0')
    repo.commit('Add docs')
    repo.git('checkout', '-q', '-B', 'lunch')
    repo.write('a.py', 'New\n')
    out = json.loads(run('run', 'x', '--format', 'json')[1])
    assert {(f['rule'][5:], f['where']) for f in out['findings']} == expected
    assert out['unread'] == ['docs/x.png']


def test_a_guard_on_the_path_of_a_text(run, repo, tmp_path):
    repo.write('verifier.toml', '[pack.kitchen]\npath = "checks.py"\n[suite.x]\nall = [{ when = { path = "**/to-*" }, run = "kitchen" }]\n')
    for name, count in (('to-ann', 1), ('ann', 0)):
        (tmp_path / name).write_text('Salt')
        assert len(json.loads(run('run', 'x', '--format', 'json', '--message', str(tmp_path / name))[1])['findings']) == count


def test_packs(run, repo):
    code, out = run('packs')
    assert code == 0 and out.endswith('configured in verifier.toml: kitchen\n')
    run('run', 'x')
    assert repo.git('status', '--short') == ''              # loading a pack leaves nothing behind


# ---- what a push sends ----

@pytest.fixture
def shop(tmp_path):
    r = Repo(tmp_path / 'kitchen')
    r.git('init', '-q', '--bare', '-b', 'main', str(tmp_path / 'shop.git'))
    r.git('remote', 'add', 'shop', str(tmp_path / 'shop.git'))
    r.commit('Start', soup_md='Leek\n')
    r.git('push', '-q', 'shop', 'main')
    return r


def sent(shop, *refs, to=None):
    """The inputs of a push of these refs, as (local ref, remote ref)."""
    lines = ['%s %s %s %s\n' % (ours, shop.git('rev-parse', ours) if ours else ZERO, there, ZERO) for ours, there in refs]
    return list(repository.commits(str(shop.path), lines, to or shop.git('remote', 'get-url', 'shop'), 'x'))


def versions(inputs):
    return [(p.name, p.text, p.before) for i in inputs for p in i.parts if p.kind in ('file', 'data')]


def texts(inputs, *kinds):
    return [p.text for i in inputs for p in i.parts if p.kind in kinds]


MAIN = ('main', 'refs/heads/main')


def test_what_came_and_went_is_there(shop):
    one = shop.commit('Add salt', soup_md='Leek\nSalt\n', new_md='')
    two = shop.commit('No salt', soup_md='Leek\n')
    shop.git('rm', '-q', 'new.md')
    shop.commit('Tidy')
    [i] = sent(shop, MAIN)
    assert (i.surface, i.event, i.to) == ('commits', 'x', str(shop.path.parent / 'shop.git'))
    assert {(p.name, p.text, p.before, p.commit) for p in i.parts if p.kind == 'file'} == {
        ('soup.md', 'Leek\nSalt\n', 'Leek\n', one), ('new.md', '', None, one), ('soup.md', 'Leek\n', 'Leek\nSalt\n', two)}
    assert i.tree == {'soup.md', 'new.md'}              # a file that is taken out sends nothing
    assert texts([i], 'commit') == ['Tidy\n', 'No salt\n', 'Add salt\n']
    assert [(p.name, p.text, p.commit) for p in i.parts if p.kind == 'branch'] == [('branch', 'main', shop.git('rev-parse', 'main'))]


def test_a_first_push_sends_everything(shop, tmp_path):
    first = shop.git('rev-parse', 'HEAD')
    second = shop.commit('Add', **{'menu/deep/new_md': 'Rice\n'})
    shop.git('tag', '-a', 'v1', '-m', 'One')
    shop.git('init', '-q', '--bare', str(tmp_path / 'empty.git'))
    [i] = sent(shop, ('v1', 'refs/tags/v1'), to=str(tmp_path / 'empty.git'))
    assert versions([i]) == [('menu/deep/new.md', 'Rice\n', None), ('soup.md', 'Leek\n', None)]
    tag = shop.git('rev-parse', 'v1')
    assert {(p.kind, p.name, p.commit) for p in i.parts if p.kind != 'file'} == {
        ('branch', 'tag', tag), *((kind, 'tag ' + tag[:9], tag) for kind in ('commit', 'person', 'header')),
        *((kind, 'commit ' + at[:9], at) for at in (first, second) for kind in ('commit', 'person'))}


def test_only_the_destination_says_what_it_has(shop, tmp_path):
    shop.commit('Add salt')
    shop.git('push', '-q', 'shop', 'main')
    assert texts(sent(shop, MAIN), 'commit') == []
    shop.git('init', '-q', '--bare', str(tmp_path / 'other.git'))       # this clone remembers what shop has, and not other
    assert texts(sent(shop, MAIN, to=str(tmp_path / 'other.git')), 'commit') == ['Add salt\n', 'Start\n']
    with pytest.raises(repository.RepositoryError) as e:
        sent(shop, MAIN, to=str(tmp_path / 'pepper.git'))
    assert 'pepper' not in str(e.value)                 # an address can hold a password


def test_a_merge_answers_for_what_it_adds_itself(shop):
    shop.git('checkout', '-q', '-b', 'side')
    shop.commit('Side', soup_md='Leek\nside\n', b_md='b')
    shop.git('checkout', '-q', 'main')
    shop.commit('Main', soup_md='main\nLeek\n', c_md='c')
    shop.git('push', '-q', 'shop', 'main', 'side')
    shop.git('merge', '-q', '--no-commit', 'side')
    merge = shop.commit('Merge', soup_md='main\nLeek\nSalt\nside\n')
    assert {(p.name, p.text, p.before, p.commit) for i in sent(shop, MAIN) for p in i.parts if p.kind == 'file'} == {
        ('soup.md', 'main\nLeek\nSalt\nside\n', 'main\nLeek\n\nLeek\nside\n', merge)}
    shop.git('push', '-q', 'shop', 'main')
    shop.git('checkout', '-q', '-b', 'other', 'main~1')
    shop.commit('Other', d_md='d')
    shop.git('merge', '-q', '--no-commit', 'main')
    shop.commit('Merge', d_md='e')                      # only one of the two sides has this file
    assert ('d.md', 'e', 'd') in versions(sent(shop, ('other', 'refs/heads/other')))


def test_who_made_it_and_the_header(shop):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'Ann', 'GIT_AUTHOR_EMAIL': 'ann@example.com', 'GIT_AUTHOR_DATE': '@1 +0900', 'GIT_COMMITTER_DATE': '@1 +0000'}
    subprocess.run(['git', '-C', str(shop.path), 'commit', '-q', '--allow-empty', '-m', 'x'], env=env, check=True)
    [i] = sent(shop, MAIN)
    assert texts([i], 'person') == ['Ann <ann@example.com> +0900', 'A Cook <cook@example.com> +0000'] and texts([i], 'header') == []


def write_commit(shop, header, message, parent='HEAD'):
    """A commit written by hand, with these lines at the end of its header."""
    data = shop.git('cat-file', 'commit', parent).partition('\n\n')[0].encode() + header + b'\n\n' + message
    made = subprocess.run(['git', '-C', str(shop.path), 'hash-object', '-t', 'commit', '-w', '--stdin'], input=data, capture_output=True, check=True)
    shop.git('update-ref', 'refs/heads/main', made.stdout.decode().strip())


def test_a_signed_tag_that_was_merged_is_there(shop):
    tag = 'object %s\ntype commit\ntag v1\ntagger Ann <ann@example.com> 1 +0900\n\nFirst\n\ntagger is mended\n' % shop.git('rev-parse', 'HEAD')
    write_commit(shop, ('\nmergetag ' + tag.rstrip('\n').replace('\n', '\n ')).encode(), b'Merge\n')
    inputs = sent(shop, MAIN)
    assert 'Ann <ann@example.com> +0900' in texts(inputs, 'person') and texts(inputs, 'header') == ['tag v1']
    assert texts(inputs, 'commit') == ['First\n\ntagger is mended', 'Merge\n']


def test_what_an_encoding_leaves_out_does_not_pass_for_read(shop):
    write_commit(shop, b'\nencoding cp1251', '\u0421\u043e\u043b\u044c \u0418'.encode('cp1251') + b'\x98')          # one sign that it lacks
    assert any('\u0421\u043e\u043b\u044c' in text for text in texts(sent(shop, MAIN), 'commit'))
    write_commit(shop, b'\nencoding KOI8-RU', b'\xf3\xcf\xcc\xd8', 'shop/main')
    [i] = sent(shop, MAIN)
    assert i.unread == ('commit %s' % shop.git('rev-parse', 'HEAD')[:9],)
    write_commit(shop, b'\nencoding ISO-2022-CN', b'\x1b$)A\x0eQN\x0f', 'shop/main')        # all of it is ASCII
    assert sent(shop, MAIN)[0].unread == ('commit %s' % shop.git('rev-parse', 'HEAD')[:9],)


def test_no_line_of_a_header_is_left_out_by_its_name_alone(shop):
    write_commit(shop, b'\ntype salt', b'x')
    assert texts(sent(shop, MAIN), 'header') == ['type salt']


@pytest.mark.parametrize(('named', 'real'), [*((x, 'latin-1') for x in ('utf-16', 'cp500', 'latin-1', 'no-such', 'rot13', 'zlib')), ('cp500', 'cp500')])
def test_an_encoding_cannot_hide_a_message(shop, named, real):
    write_commit(shop, b'\nencoding ' + named.encode(), 'With salt, caf\xe9'.encode(real))
    [i] = sent(shop, MAIN)
    assert 'With salt, caf\xe9' in texts([i], 'commit') and not any('With salt' in x for x in texts([i], 'header'))


@pytest.mark.parametrize(('said', 'read', 'unread'), [
    ('Caf\xe9'.encode('mac-roman'), 'Caf\xe9', 0), ('Caf\xe9'.encode('latin-1'), 'Caf\xe9', 0), ('\u0421\u043e\u043b\u044c'.encode('cp1251'), '\u0421\u043e\u043b\u044c', 1), ('\u5869\u5869'.encode('shift-jis'), '\u5869\u5869', 1),
    ('\u0421\u043e\u043b\u044c'.encode('cp1251').decode('latin-1').encode(), '\u0421\u043e\u043b\u044c', 1), ('\u0440\u0441\u0442'.encode().decode('latin-1').encode(), None, 0), ('\u0421\u043e\u043b\u044c, \xe9\xe8\xea'.encode(), None, 0),
    ('\u30b9\u30fc\u30d7'.encode('euc-jp').decode('latin-1').encode(), '\u30b9\u30fc\u30d7', 1), ('\u0441\u0443\u043f'.encode('cp866').decode('latin-1').encode(), '\u0441\u0443\u043f', 0)])
def test_a_message_or_a_name_whose_encoding_nothing_says(shop, said, read, unread):
    """It is read in each code. Nobody can be sure of a word in another script, also where git took it for Latin-1."""
    before = shop.git('rev-parse', 'main')
    write_commit(shop, b'', b'Add rice\n\n' + said)
    [i] = sent(shop, MAIN)
    assert len(i.unread) == unread and (read is None or any(read in x for x in [*texts([i], 'header'), *texts([i], 'commit')]))
    shop.git('reset', '-q', '--hard', before)
    name = os.fsdecode(said + b'.md')
    shop.commit('Add rice', **{name: 'Rice\n'})
    [i] = sent(shop, MAIN)
    assert len(i.unread) == unread and (read is None or read + '.md' in [*texts([i], 'header'), *(p.name for p in i.parts)])
    shop.git('push', '-q', '--no-verify', 'shop', 'main')
    shop.commit('Add leek', **{name: 'Leek\n'})
    [i] = sent(shop, MAIN)
    assert not i.unread and not texts([i], 'header')    # the name is there already


@pytest.mark.parametrize(('said', 'read', 'unknown'), [
    *((said.encode(code).decode('latin-1'), said, True) for said, code in (
        ('\u0421\u043e\u043b\u044c', 'cp866'), ('\u0438\u044e\u043b\u044f', 'cp1251'), ('\u0421\u043e\u043b\u044c', 'koi8-r'), ('\u3054\u98ef', 'euc-jp'), ('\u30b9\u30fc\u30d7', 'euc-jp'), ('\u5869\u5869', 'shift-jis'), ('\u30b9\u30fc\u30d7', 'shift-jis'), ('\uc18c\uae08', 'euc-kr'),
        ('\u98df\u76d0', 'gb18030'), ('\u7cd6\u918b', 'gb18030'), ('\u03b1\u03bb\u03ac\u03c4\u03b9', 'cp1253'))),
    *((said.encode(code).decode('latin-1'), said, False) for said, code in (
        ('\u0441\u0443\u043f', 'cp1251'), ('\u0441\u0443\u043f', 'cp866'), ('\u0441\u0443\u043f', 'koi8-r'), ('\u043f\u0438\u043b\u0430', 'cp866'), ('\u98df\u9e7d', 'big5'))),
    ('\u0421\u043e\u043b\u044c, \u201c%s\u201d' % '\u0441\u0443\u043f'.encode('cp1251').decode('latin-1'), '\u0441\u0443\u043f', False),
    ('\xe4\xf6\xfc\xdf\xe4', None, True), *((x, None, False) for x in (
        '\xc4\xd6\xdc\xe4\xf6\xfc\xdf, \xe1\xe9\xed\xf3\xfa', '\xc4\xe4\xd6\xf6\xdc\xfc\xdf', '\xbb\xe4\xf6\xfc\xab', '\xab\xa0\xe0\xa0\xbb', '\xb7' * 5, 'Leek\xa0\xa0\xa0\xa0soup', 'j\xe4\xe4\xe4\xe4r', '\xa9\xa0\xae\xa0', '\xbf\xa1\xa1\xbf'))])
def test_a_message_that_git_took_for_latin_letters(said, read, unknown):
    """It is read in each code, but nobody can be sure of four letters side by side that a usual code for another script has."""
    parts, odd = repository._spelled('commit 1', ('Add rice, ' + said + '\n').encode(), '1')
    assert odd == unknown and (read is None or any(read in p.text for p in parts))
    much = 'Add rice, caf\xe9\n' * 8000              # that is too much to read in each code
    assert repository._spelled('commit 1', much.encode('latin-1'), '1') == ([], True)


def test_the_names_and_the_messages_of_tags(shop):
    shop.git('tag', '-a', 'v1', '-m', 'With salt')
    shop.git('tag', '-a', 'v2', '-m', 'Of a tag', 'v1')
    shop.git('tag', 'plain')
    inputs = sent(shop, ('v2', 'refs/tags/v2'), ('plain', 'refs/tags/light'), ('main', 'refs/other/x'))
    assert texts(inputs, 'branch') == ['v2', 'light', 'refs/other/x'] and texts(inputs, 'header') == ['tag v2', 'tag v1']
    assert texts(inputs, 'commit') == ['Of a tag\n', 'With salt\n'] and len(texts(inputs, 'person')) == 2


def test_a_tag_that_leads_to_no_commit_does_not_pass_for_read(shop):
    shop.commit('Add salt')
    shop.git('tag', 'file', 'HEAD:soup.md')
    shop.git('tag', '-a', 'folder', '-m', 'Of a folder', 'HEAD^{tree}')
    file, folder = 'blob ' + shop.git('rev-parse', 'file')[:9], 'tree ' + shop.git('rev-parse', 'HEAD^{tree}')[:9]
    for tag, unread, said in (('file', file, []), ('folder', folder, ['Of a folder\n'])):
        [i] = sent(shop, (tag, 'refs/tags/x'))
        assert i.unread == (unread,) and texts([i], 'branch') == ['x'] and texts([i], 'commit') == said
    [i] = repository.history(str(shop.path))
    assert set(i.unread) == {file, folder} and {'Add salt\n', 'Of a folder\n'} <= set(texts([i], 'commit'))
    (shop.path / '.git' / 'refs' / 'tags' / 'gone').write_text(GONE + '\n')
    with pytest.raises(repository.RepositoryError):
        list(repository.history(str(shop.path)))


def _overlapping(count):
    """A zip that lists its one file many times, each time under another name."""
    data = _packed('zip', MENU)
    at, end = data.index(b'PK\1\2'), data.index(b'PK\5\6')
    last = bytearray(data[end:])
    last[8:16] = struct.pack('<HHL', count, count, count * (end - at))
    return data[:at] + b''.join(data[at:end].replace(b'menu.md', b'm%06d' % n) for n in range(count)) + last


def _packed(kind, *files):
    """An archive of these files, as (name, bytes)."""
    out = io.BytesIO()
    if kind == 'zip':
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            z.comment = b'Menus'
            for name, data in files:
                z.writestr(name, data)
        return out.getvalue()
    with tarfile.open(fileobj=out, mode='w') as t:
        for name, data in files:
            about = tarfile.TarInfo(name)
            about.size, about.uname = len(data), 'cook'
            t.addfile(about, io.BytesIO(data))
    return out.getvalue()


MENU = ('menu.md', b'Leek soup')


@pytest.mark.parametrize(('name', 'data', 'inside'), [
    ('a.zip', _packed('zip', MENU), {'a.zip/menu.md': 'Leek soup'}), ('a.tar', _packed('tar', MENU), {'a.tar/menu.md': 'Leek soup'}),
    *(('a.tar.x', pack(_packed('tar', MENU)), {'a.tar.x/content/menu.md': 'Leek soup'}) for pack in (gzip.compress, bz2.compress, lzma.compress)),
    *(('a.gz', pack(b'Leek ') + pack(b'soup') + bytes(4), {'a.gz/content': 'Leek soup'}) for pack in (gzip.compress, bz2.compress, lzma.compress)),
    ('a.zip', _packed('zip', ('b/', b'Salt'), ('c/', b''), MENU), {'a.zip/b/': 'Salt', 'a.zip/menu.md': 'Leek soup'}),
    ('a.zip', _packed('zip', ('b.zip', _packed('zip', MENU))), {'a.zip/b.zip/menu.md': 'Leek soup'})])
def test_an_archive_is_opened(shop, name, data, inside):
    commits = []
    for some in (data, _packed('zip', MENU, ('salt.md', b'Salt'))):
        shop.write(name, some)
        commits.append(shop.commit('Add'))
    parts = [p for i in sent(shop, MAIN) for p in i.parts if p.kind == 'file']
    first, later = ({p.name: p for p in reversed(parts) if p.commit == at} for at in commits)
    assert name in first and {k: (first[k].text, first[k].before) for k in inside} == {k: (text, None) for k, text in inside.items()}
    assert later[name + '/salt.md'].text == 'Salt' and 'Leek soup' in later[name + '/menu.md'].before and later[name].text == 'Menus\nmenu.md\nsalt.md'
    names = {p.name for p in parts if p.commit == commits[1] and p.before is None}      # what is new in it is a new name too
    assert names == {name + '/salt.md', name + '/menu.md'} - set(inside)
    shop.write(name, _packed('zip', ('logo.png', b'\x89PNG' + bytes(range(256))), ('b.zip', _packed('zip', MENU))))
    at = shop.commit('Add')
    assert {(p.name, p.kind) for i in sent(shop, MAIN) for p in i.parts if p.commit == at and not p.text and p.before is None} == {
        (name + '/logo.png', 'data'), (name + '/b.zip', 'file'), (name + '/b.zip/menu.md', 'file')}


def _taken_out():
    """An archive that no longer lists its first file, though the file is still in it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('salt.md', b'Salt')
        z.writestr(*MENU)
        del z.filelist[0]
    return out.getvalue()


JUNK = b'\x89PNG' + bytes(range(1, 256))
MORE = struct.pack('<2H', 0xcafe, len(JUNK)) + JUNK       # what a program keeps of a file in a zip


def _noted(note=b'', **about):
    """A zip that says more of itself and of its file."""
    out, info = io.BytesIO(), zipfile.ZipInfo('menu.md')
    with zipfile.ZipFile(out, 'w') as z:
        for name, value in about.items():
            setattr(info, name, value)
        z.writestr(info, b'Leek soup')
        z.comment = note
    return out.getvalue()


def _headed(flags, head):
    """A file of gzip with this between its first bytes and what it holds."""
    return b'\x1f\x8b\x08' + bytes([flags]) + bytes(6) + head + gzip.compress(b'Leek soup')[10:]


def _pax(more):
    """A tar with this after the records of the header that comes before its file."""
    records = b'16 comment=soup\n' + more
    head = tarfile.TarInfo('x')
    head.type, head.size = b'x', len(records)
    return head.tobuf() + records + bytes(-len(records) % 512) + _packed('tar', MENU)


def _sparse():
    about = tarfile.TarInfo('menu.md')
    about.type = tarfile.GNUTYPE_SPARSE
    return about.tobuf(tarfile.GNU_FORMAT) + bytes(1024)


# where an archive can keep something that is in none of its files, each with a place for a few words
PLACES = [_noted(JUNK), _noted(comment=JUNK), _noted(extra=MORE), _noted(extra=MORE).replace(MORE, bytes(len(MORE)), 1), _headed(4, MORE[2:]), _headed(8, JUNK + b'\0'),
          _headed(16, JUNK + b'\0'), _pax(b'\0' + JUNK), _packed('tar', MENU).replace(b'soup\0\0', b'soup\0x'), _sparse()]


@pytest.mark.parametrize('data', [
    _taken_out(), _packed('zip', MENU) * 2, _packed('zip', MENU) + b'Salt', b'Salt' + _packed('zip', MENU), *PLACES, _packed('tar', MENU) * 2, _packed('tar', MENU).replace(b'menu.md', b'menu.mx'),
    *(pack(b'Leek soup') + b'Salt' for pack in (gzip.compress, bz2.compress, lzma.compress)), bz2.compress(b'Leek soup')[:-9], lzma.compress(b'Leek soup')[:-9],
    _packed('zip', MENU)[:-9], gzip.compress(b'Leek soup')[:-9], _packed('zip', ('a', bytes(40_000))), gzip.compress(bytes(40_000)), b'PK\3\4\0', b'\x1f\x8b\0',
    re.sub(b'(PK\1\2.{4}).', b'\\1\1', _packed('zip', ('b', b'x')), flags=re.S)])
def test_an_archive_that_cannot_be_read_to_its_end_is_no_plain_file(shop, monkeypatch, data):
    monkeypatch.setattr(repository, 'SENT', 30_000)
    shop.write('a.x', data)
    shop.commit('Add')
    assert {p.kind for i in sent(shop, MAIN) for p in i.parts if p.name.startswith('a.x')} == {'data'}


def test_two_files_of_one_name_in_an_archive_count_each(shop):
    shop.write('a.tar', _packed('tar', ('logo', b'\0\xff'), ('logo', b'Leek')))
    shop.write('b.pdf', b'%PDF-1.4 in plain letters')
    shop.commit('Add')
    assert {(p.name, p.kind) for i in sent(shop, MAIN) for p in i.parts if p.name[0] in 'ab' and p.kind in ('file', 'data')} == {
        ('a.tar', 'file'), ('a.tar/logo', 'data'), ('a.tar/logo (2)', 'file'), ('b.pdf', 'data')}


@pytest.mark.parametrize(('names', 'paths'), [
    (('logo', 'logo', 'logo (2)'), ('logo', 'logo (2)', 'logo (2) (2)')), (('logo (2)', 'logo', 'logo'), ('logo (2)', 'logo', 'logo (3)')), (('b', 'b', 'b'), ('b', 'b (2)', 'b (3)')),
    (('b.tar', 'b.tar/x'), ('b.tar', 'b.tar/x', 'b.tar/x (2)')), (('b.tar/x', 'b.tar'), ('b.tar/x', 'b.tar', 'b.tar/x (2)'))])
def test_no_two_files_have_one_path(names, paths):
    data = _packed('tar', *((name, _packed('tar', ('x', b'\0\xff')) if name == 'b.tar' else b'\0\xfe') for name in names))
    assert list(dict.fromkeys(path for path, _, _ in repository._all_readings('a', data))) == ['a', *('a/' + x for x in paths)]


def _lies(name, more=b'', size=None, crc=None, method=8):
    """A zip whose one file holds more than it lists, or something else."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        about = zipfile.ZipInfo(name)
        about.compress_type = method
        z.writestr(about, b'Leek')
        packed, info = out.getvalue()[30 + len(name):], z.filelist[0]
        out.write(more)
        z.start_dir = out.tell()
        info.compress_size = len(packed) + len(more)
        info.file_size, info.CRC = info.file_size if size is None else size, info.CRC if crc is None else crc
    return out.getvalue()


@pytest.mark.parametrize('method', [0, 8, 12])
@pytest.mark.parametrize('name', ['menu.md', 'menu/'])
def test_a_zip_that_holds_more_than_it_lists_is_no_plain_file(name, method):
    def kinds(data):
        return {kind for path, kind, _ in repository._all_readings('a', data) if path == 'a'}
    assert kinds(_lies(name, method=method)) == {'file'}
    assert kinds(_lies(name, method=14)) == {'data'}    # nothing here can tell where such a file ends
    for lie in ({'more': b'Salt'}, {'size': 0}, {'size': 3}, {'crc': 7}, {'more': b'Salt', 'size': 0}):
        assert kinds(_lies(name, method=method, **lie)) == {'data'}, lie
    two = _packed('zip', ('salt.md', b'Salt'), (name, b'Leek'))
    assert kinds(two) == {'file'} and kinds(two[:9] + two[9:].replace(b'PK\3\4', b'PK\3\5')) == {'data'}      # it lists a file where none starts
    for other in (b'milk.md', b'sal\0.md'):              # one name before the file, and another in the list of them
        assert kinds(two.replace(b'salt.md', other, 1)) == {'data'}
    assert kinds(two.replace(b'salt.md', b'sal\0.md')) == {'data'}


def test_nothing_says_what_an_archive_or_a_line_of_a_hook_holds(shop, recwarn):
    data = _packed('zip', ('salt.md', b'Salt'))
    at, end = data.index(b'PK\1\2'), data.index(b'PK\5\6')
    entry, last = data[at:end], bytearray(data[end:])
    last[8:12], last[12:16] = b'\2\0\2\0', (2 * len(entry)).to_bytes(4, 'little')       # it lists its file twice
    archives.inside(data[:at] + 2 * entry + bytes(last), archives.Room(99))
    assert not recwarn.list
    with pytest.raises(repository.RepositoryError, match='line 2 of standard input') as e:
        repository.push(str(shop.path), ['', 'refs/heads/salt x y'])
    assert 'salt' not in str(e.value)


def test_a_small_archive_does_not_hold_up_a_push():
    """One that lists a file very often, and one whose first header counts for each file."""
    start = time.perf_counter()
    assert archives.inside(_overlapping(9_000), archives.Room(repository.SENT)) is None
    head, note = tarfile.TarInfo('g'), b'100012 comment=%s\n' % (b'soup ' * 19_999 + b's')
    head.type, head.size = b'g', len(note)
    data = head.tobuf() + note + bytes(-len(note) % 512) + _packed('tar', *(('%d.md' % n, b'') for n in range(5_000)))
    assert len(archives.inside(data, archives.Room(9))[0]) < 2 * len(data)
    head.size, note = 5_012, b'5012 uname=%s\n' % (b's' * 5_000)
    assert archives.inside(head.tobuf() + note + bytes(-len(note) % 512) + _packed('tar', MENU), archives.Room(99)) is None         # each file has that name
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize(('code', 'name'), [('utf-8', 'menu.md'), ('utf-8', 'm\xe9nu.md'), ('latin-1', None), ('cp866', None)])
def test_a_name_in_an_unknown_code_is_not_taken_for_read(code, name):
    """No tool says there which code it is, and a word in another one would not be found."""
    raw = name.encode() if name else {'latin-1': 'm\xe9nu.md', 'cp866': '\u0449\u0438.md'}[code].encode(code)
    data = _packed('zip', ('x' * len(raw), b'Leek')).replace(b'x' * len(raw), raw)
    opened = archives.inside(data, archives.Room(99))
    assert opened == (b'Menus\n' + raw, b'', [(name, b'Leek')]) if name else opened is None
    head = tarfile.TarInfo('x')
    head.size = 4
    data = head.tobuf(tarfile.GNU_FORMAT, 'ascii')
    data = raw + data[len(raw):148] + b' ' * 8 + data[156:]
    data = data[:148] + b'%06o\0 ' % sum(data) + data[156:] + b'Leek'.ljust(1536, b'\0')
    opened = archives.inside(data, archives.Room(99))
    assert opened[2] == [(name, b'Leek')] if name else opened is None


@pytest.mark.parametrize(('code', 'known'), [('utf-8', True), ('cp1251', False), ('koi8-r', False)])
def test_the_name_in_a_gzip_and_the_comment_of_a_zip_are_read_or_nobody_could(code, known):
    raw = '\u0421\u0438\u043d\u044f\u044f \u0426\u0430\u043f\u043b\u044f.txt'.encode(code)
    head, out, inner = b'\x1f\x8b\x08\x08\0\0\0\0\0\x03', io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('a.txt', b'Leek')
        z.comment = raw
    with zipfile.ZipFile(inner, 'w') as z:
        z.writestr('a.txt', b'Leek')
        z.filelist[0].comment = raw
    for data in (head + raw + b'\0' + gzip.compress(b'Leek', mtime=0)[10:], out.getvalue(), inner.getvalue()):
        opened = archives.inside(data, archives.Room(99))
        assert (opened is not None and raw in opened[0] and opened[2][0][1] == b'Leek') is known


def test_an_opened_archive_is_read_once():
    """Its files come one by one, so the whole of it does not come once more in each code that it could be in."""
    data = gzip.compress(_packed('tar', *(('%d.md' % n, b'Leek %d' % n) for n in range(50))))
    read = list(repository._all_readings('a.tgz', data))
    assert {kind for _, kind, _ in read} == {'file'} and all(sum('Leek %d' % n in text for _, _, text in read) == 1 for n in range(40, 50))


@pytest.mark.parametrize('kind', ['zip', 'tar'])
def test_an_archive_of_too_many_files_is_no_plain_file(monkeypatch, kind):
    monkeypatch.setattr(archives, 'MANY', 2)
    few, many = (archives.inside(_packed(kind, *((str(n), b'') for n in range(size))), archives.Room(9)) for size in (2, 20))
    assert [name for name, _ in few[2]] == ['0', '1'] and many is None


def test_an_archive_is_not_opened_for_ever(shop):
    data = b'Leek'
    for n in range(7):
        data = _packed('zip', ('%d.zip' % n, data))
    shop.write('a.zip', data)
    shop.commit('Add')
    parts = [p for i in sent(shop, MAIN) for p in i.parts if p.name.startswith('a.zip')]
    assert {p.name for p in parts} - {p.name for p in parts if p.kind == 'file'} == {'a.zip/6.zip/5.zip/4.zip/3.zip'}


def test_a_note_in_a_picture_is_read(shop):
    shop.write('pie.png', b'\x89PNG\0\xff' + b'zTXtAuthor\0\0' + zlib.compress(b'A Cook') + b'\0x\x9cIDAT' + zlib.compress(b'Leek') + b'\xff')
    shop.commit('Add')
    assert any('A Cook\nLeek\n' in p.text for i in sent(shop, MAIN) for p in i.parts if p.kind == 'data')


def test_what_only_starts_like_a_piece_costs_little():
    """Each of these is a start, and a piece of no length goes on for as long as there is something."""
    start, empty = time.perf_counter(), b'\0\0\0\xff\xff'
    for data in (b'x\x9c' * 4_000_000, (b'x\x9c' + empty * 20_000) * 40, b'x\x9c' + empty * 1_000_000 + zlib.compress(b'Leek')):
        archives.pieces(data, archives.Room(repository.SENT))
    assert time.perf_counter() - start < 10
    long = b'\xff\xffx\x9c\0' + struct.pack('<HH', 60_000, 5_535)       # each breaks only after 60,000 bytes
    for n, found in ((5_000, True), (60_000, False)):
        data = b'x\x9c ' * (n if found else 0) + long * (0 if found else n) + bytes(60_000) + b'\xff' * 9 + zlib.compress(b'Leek')
        assert (b'Leek' in archives.pieces(data, archives.Room(1_000_000))) == found
    assert time.perf_counter() - start < 10


def test_a_small_file_that_holds_much_costs_little(shop):
    start = time.perf_counter()
    for data in (gzip.compress(bytes(300_000_000)), zlib.compress(bytes(300_000_000)) * 9, zlib.compress(b'x') * 200_000, gzip.compress(b'x') * 200_000, bz2.compress(b'x') * 100_000):
        assert sum(len(text) for _, _, text in repository._all_readings('a', b'\0' + data if data[:1] == b'x' else data)) < 2.5 * repository.SENT
    assert time.perf_counter() - start < 20


def test_what_a_packed_file_says_of_itself(monkeypatch):
    out = io.BytesIO()
    with gzip.GzipFile('leek.md', 'wb', fileobj=out) as f:
        f.write(b'Soup')
    assert archives.inside(out.getvalue(), archives.Room(9)) == (b'leek.md', b'', [('content', b'Soup')])
    monkeypatch.setattr(archives, 'MANY', 3)
    assert archives.inside(gzip.compress(b'x') * 3, archives.Room(9))[2] == [('content', b'xxx')] and archives.inside(gzip.compress(b'x') * 4, archives.Room(9)) is None
    odd = tarfile.TarInfo('salt.md')
    for kind, known in ((tarfile.DIRTYPE, True), (tarfile.SYMTYPE, True), (b'Z', False)):
        odd.type = kind
        data = _packed('tar', MENU)
        data = data[:1024] + odd.tobuf() + data[1024:]
        opened = archives.inside(data, archives.Room(99))
        assert opened and {b'menu.md', b'cook', b'salt.md'} < {*opened[0].split(b'\n')} and opened[2] == [('menu.md', b'Leek soup')] if known else opened is None


class Pipe(io.BytesIO):
    """What cannot go back, so that a zip has the sums of a file after it."""
    def seekable(self):
        return False

    def tell(self):
        raise OSError


def test_a_few_words_beside_the_files_of_an_archive_are_read():
    for data in (_noted(b'For the cook'), _noted(comment=b'For the cook'), _noted(extra=struct.pack('<2H', 7, 12) + b'For the cook'), _headed(4, b'\x0c\0For the cook'),
                 _headed(8, b'For the cook\0'), _headed(16, b'For the cook\0'), _headed(28, b'\x04\0soup' + b'menu.md\0For the cook\0'), _pax(b'21 menu=For the cook\n')):
        about, _, files = archives.inside(data, archives.Room(99))
        assert b'For the cook' in about and [x for _, x in files] == [b'Leek soup']
    out = Pipe()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr(*MENU)
        z.writestr('salt.md', b'Salt')
    assert archives.inside(out.getvalue(), archives.Room(99))[2] == [MENU, ('salt.md', b'Salt')]
    assert archives.inside(out.getvalue().replace(b'PK\7\x08', b'PK\7\x07', 1), archives.Room(99)) is None       # these are no sums


def test_what_an_archive_says_in_another_code_is_read_in_each_way():
    """A tar can keep the comment that somebody gave to a file, in the form of the system that it comes from."""
    words = '\u0421\u0438\u043d\u044f\u044f \u0426\u0430\u043f\u043b\u044f'
    for raw, word in ((words.encode('utf-16-le'), words), (words.encode('utf-16-be'), words), ('Osprey'.encode('utf-16-le'), 'Osprey'), (b'bplist00Vosprey\x08\x0f', 'osprey')):
        text = b' SCHILY.xattr.note=%s\n' % raw
        size = next(n for n in range(len(text), len(text) + 9) if n == len(str(n)) + len(text))
        for data in (_noted(comment=raw), _pax(b'%d%s' % (size, text))):
            read = list(repository._all_readings('a', data))
            assert any(kind == 'data' and word in text for _, kind, text in read) and ('a', 'file') in {x[:2] for x in read}
    assert {kind for _, kind, _ in repository._all_readings('a', _packed('tar', MENU))} == {'file'}


def test_a_zip_has_no_room_between_its_records():
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z, z.open('menu.md', 'w', force_zip64=True) as f:
        f.write(b'Leek')
    data = out.getvalue()
    end, room = len(data) - 22, archives.Room(999)
    count, size, start = struct.unpack('<H2L', data[end + 10:end + 20])

    def large(note):
        """The same with the records of a large archive, whose first one can hold a note."""
        return (data[:end] + struct.pack('<4sQ2H2L4Q', b'PK\6\6', 44 + len(note), 45, 45, 0, 0, count, count, size, start) + note
                + struct.pack('<4sLQL', b'PK\6\7', 0, end, 1) + struct.pack('<4s4H2LH', b'PK\5\6', 0, 0, 65535, 65535, 2**32 - 1, 2**32 - 1, 0))
    assert archives.inside(data, room)[2] == archives.inside(large(b''), room)[2] == [('menu.md', b'Leek')]
    assert archives.inside(large(b'For the cook'), room) is None
    plain = _packed('zip', MENU)
    assert archives.inside(plain, room) and archives.inside(plain[:14] + b'For the cook' + plain[26:], room) is None      # in the place of its sizes


def test_an_archive_after_one_that_holds_too_much_is_not_opened():
    room = archives.Room(50)
    assert archives.inside(_packed('zip', ('a', bytes(99))), room) is None and room.left < 0
    for kind in ('zip', 'tar'):
        assert archives.inside(_packed(kind, MENU), room) is None
    for pack in (gzip.compress, bz2.compress, lzma.compress):
        assert archives.inside(pack(b'x'), room) is None


def test_a_file_of_many_parts_is_read_whole():
    for pack in (gzip.compress, bz2.compress, lzma.compress):
        parts = [b'Leek %d\n' % n * (n * n * 40) for n in range(9)]
        assert archives.inside(b''.join(pack(x) + bytes(4 * n) for n, x in enumerate(parts)), archives.Room(9_000_000)) == (b'', b'', [('content', b''.join(parts))])


def test_what_comes_out_of_archives_is_not_held_at_once(shop, monkeypatch):
    for n in range(6):
        shop.write('%d.zip' % n, _packed('zip', ('menu.md', b'%d' % n * 5000)))
    shop.write('soup.md', 'Rice')
    shop.commit('Add')
    whole = sent(shop, MAIN)
    monkeypatch.setattr(repository, 'OPENED', 12_000)
    pieces = sent(shop, MAIN)
    assert len(whole) == 1 and not whole[0].piece and len(pieces) == 3 and all(i.piece for i in pieces)
    assert [p for i in pieces for p in i.parts if p.kind in ('file', 'data')] == [p for p in whole[0].parts if p.kind in ('file', 'data')]
    assert {(i.tree, i.unread) for i in pieces} == {(whole[0].tree, ())} and sum(len(texts([i], 'commit')) for i in pieces) == 1
    shop.commit('Again', soup_md='Leek')
    shop.write('0.zip', _packed('zip', ('menu.md', b'x' * 50_000)))
    shop.git('push', '-q', 'shop', 'main')
    shop.commit('Large')
    [i] = sent(shop, MAIN)
    assert not i.piece                                  # one file alone is one input


ODD = {'color.ui': 'always', 'color.diff': 'always', 'column.ui': 'always', 'core.quotePath': 'true', 'core.abbrev': '7', 'log.showSignature': 'true', 'log.decorate': 'full',
       'format.pretty': 'oneline', 'log.date': 'relative', 'log.diffMerges': 'first-parent', 'i18n.logOutputEncoding': 'latin-1', 'diff.renames': 'copies', 'diff.noprefix': 'true',
       'diff.external': 'true', 'diff.ignoreSubmodules': 'all', 'diff.relative': 'true', 'diff.submodule': 'log', 'diff.wordRegex': '.', 'diff.context': '0', 'diff.statGraphWidth': '9',
       'core.pager': 'false', 'core.whitespace': 'cr-at-eol', 'tag.sort': '-refname', 'branch.sort': '-refname', 'log.follow': 'true', 'log.showRoot': 'false', 'log.mailmap': 'true',
       'notes.displayRef': 'refs/notes/*', 'core.notesRef': 'refs/notes/x', 'core.autocrlf': 'true', 'core.ignoreCase': 'true', 'core.precomposeUnicode': 'true', 'log.excludeDecoration': '*'}


def test_no_setting_of_git_changes_what_is_read(shop, monkeypatch):
    shop.commit('Caf\xe9', **{'caf\xe9_md': 'Leek\nSalt\n'})
    shop.git('checkout', '-q', '-b', 'lunch')
    shop.git('mv', 'soup.md', 'stew.md')
    shop.commit('Move', new_md='Rice\n')
    shop.git('tag', '-am', 'One', 'v1')

    def seen():
        push = sent(shop, MAIN, ('lunch', 'refs/heads/lunch'), ('v1', 'refs/tags/v1'))
        return [replace(i, time_ns=0) for i in (*push, *repository.history(str(shop.path)), repository.change(str(shop.path)), repository.repository(str(shop.path)))]
    before = seen()
    for name, value in ODD.items():
        shop.git('config', name, value)
    for name, value in {'GIT_DIFF_OPTS': '-u0', 'GIT_EXTERNAL_DIFF': 'true', 'GIT_PAGER': 'false', 'GIT_LITERAL_PATHSPECS': '1', 'LC_ALL': 'C'}.items():
        monkeypatch.setenv(name, value)
    assert seen() == before


def test_no_lines_are_no_pass_outside_of_a_push(run, repo, tmp_path):
    repo.git('clone', '-q', '--bare', str(repo.path), str(tmp_path / 'there.git'))
    for stdin in ('', '\n'):
        for args in ((), ('origin',), ('origin', ''), ('origin', str(tmp_path / 'there.git')), ('origin', str(tmp_path / 'nowhere.git'))):
            code, out = run('run', 'x', '--push', *args, '--quiet', stdin=stdin)
            assert code == 4 and 'nothing shows that all is up to date' in out


def _set_up(shop, *commands):
    for args in commands:
        shop.git(*args)


THERE = 'nothing was checked: git named no ref to push, and the destination has all that the command of the push names\n'
KEEP = ('config', 'remote.shop.push', 'refs/heads/main:refs/heads/kept')
UPSTREAM = [('config', 'branch.main.remote', 'shop'), ('config', 'branch.main.merge', 'refs/heads/main')]
NO_TRACE = [('config', '--unset', 'remote.shop.fetch'), ('update-ref', '-d', 'refs/remotes/shop/main')]        # of what is at the destination


@pytest.mark.parametrize(('refs', 'commands'), [
    (['main'], []), (['refs/heads/main'], []), (['HEAD'], []), (['main:main'], []), (['+main:refs/heads/main'], []), (['main~0:main'], []), ([':'], []), ([], UPSTREAM),
    (['-f', '-o', 'x', '--no-thin', 'main'], []), (['--push-option=x', 'main'], []), (['--all'], []), (['--tags'], [('tag', 'v0'), ('push', '-q', '--no-verify', 'shop', 'v0')]),
    (['tag', 'v0'], [('tag', '-a', '-m', 'x', 'v0'), ('push', '-q', '--no-verify', 'shop', 'v0')]), (['--mirror'], NO_TRACE), (['refs/heads/*:refs/heads/*'], []), (['m*'], []),
    ([], [('config', 'push.default', 'matching')]), ([], [('config', 'push.default', 'current')]), ([], [('push', '-q', '--no-verify', 'shop', KEEP[2]), KEEP]),
    ([], [('config', 'push.default', 'upstream'), *UPSTREAM]), ([], [('config', 'remote.shop.mirror', 'yes'), *NO_TRACE]),
    (['main'], [('config', 'remote.shop.mirror', 'no'), ('config', 'push.followTags', 'off'), ('tag', '-a', '-m', 'x', 'v0')]), (['main:main'], [('config', 'push.default', 'upstream')]),
    (['--follow-tags', 'main'], []), (['main'], [('checkout', '-q', '-b', 'wip'), ('commit', '-q', '--allow-empty', '-m', 'Salt')])])     # what else is here does not count
def test_a_push_of_nothing_ends_well(shop, push, monkeypatch, refs, commands):
    _set_up(shop, *commands)
    subprocess.run(['git', '-C', shop.git('remote', 'get-url', 'shop'), 'config', 'receive.advertisePushOptions', 'true'], check=True)
    monkeypatch.setenv('GIT_TRACE', '1')
    for items in (['kitchen.salt'], ['kitchen.refs']):
        push.suite(*items)
        code, out, hints = push(*refs)
        assert (code, hints) == (0, '') and THERE in out, out


def test_a_branch_that_is_behind_is_refused_by_git(shop, push):
    shop.commit('More')
    shop.git('push', '-q', '--no-verify', 'shop', 'main')
    shop.git('reset', '-q', '--hard', 'HEAD~1')
    code, out, _ = push('main')
    assert code == 1 and 'git itself refuses each ref' in out
    shop.git('checkout', '-q', '--detach')
    assert push('HEAD')[0] == 1                         # it has no name to go by


SALTY = [('commit', '-q', '--allow-empty', '-m', 'Salt')]
# a branch that is there by its name, and that git sends to another one all the same
ELSEWHERE = [('checkout', '-q', '-b', 'wip'), *SALTY, ('push', '-q', '--no-verify', 'shop', 'wip'), ('config', 'push.default', 'upstream'),
             ('config', 'branch.wip.remote', 'shop'), ('config', 'branch.wip.merge', 'refs/heads/main')]


@pytest.mark.parametrize(('refs', 'commands'), [
    (['main'], SALTY), ([], [*SALTY, *UPSTREAM]), (['dinner'], [('branch', 'dinner')]), (['main:refs/heads/salt'], []), (['main:salt'], []), (['v1'], [('tag', 'v1')]), (['tag', 'v1'], [('tag', 'v1')]),
    (['HEAD:refs/heads/x'], []), (['main~0:refs/heads/x'], []), (['--tags'], [('tag', 'v1')]), (['--all'], [('branch', 'dinner')]), (['--mirror'], [('notes', 'add', '-m', 'Salt')]),
    (['refs/notes/*'], [('notes', 'add', '-m', 'Salt')]), (['refs/heads/*:refs/heads/salt/*'], []), (['main', 'dinner'], [('branch', 'dinner')]),
    ([':old'], [('push', '-q', '--no-verify', 'shop', 'main:refs/heads/old')]), (['--delete', 'old'], [('push', '-q', '--no-verify', 'shop', 'main:refs/heads/old')]),
    (['--mirror'], [('push', '-q', '--no-verify', 'shop', 'main:refs/heads/old')]), (['--prune', 'refs/heads/*'], [('push', '-q', '--no-verify', 'shop', 'main:refs/heads/old')]),
    (['--force', 'main~1:main'], [*SALTY, ('push', '-q', '--no-verify', 'shop', 'main')]), ([], [KEEP]), ([], [('config', 'remote.shop.mirror', 'true'), ('branch', 'dinner')]),
    (['main'], [('config', 'push.followTags', 'true'), ('tag', '-a', '-m', 'Salt', 'v1')]), (['--follow-tags', 'main'], [('tag', '-a', '-m', 'Salt', 'v1')]),
    ([], [('config', 'push.default', 'current'), ('checkout', '-q', '-b', 'dinner')]), (['--tag', 'main'], [('tag', 'v1')]),
    ([], [('config', 'push.default', 'upstream'), ('config', 'branch.main.remote', 'shop'), ('config', 'branch.main.merge', 'refs/heads/salt')]),
    ([], ELSEWHERE), (['wip'], ELSEWHERE), (['-f', 'main:main', 'refs/heads/wip'], [*ELSEWHERE, ('config', 'branch.wip.merge', 'refs/heads/salt')]), (['wip'], [*ELSEWHERE, ('config', 'push.default', 'tracking')]), (['main'], [KEEP]),
    (['refs/heads/main'], [KEEP]), (['--tags', '--no-tags'], ELSEWHERE), (['--all', '--no-all'], ELSEWHERE), ([], [('config', 'remote.shop.mirror', 'true'), *NO_TRACE, KEEP]),
    (['main:refs/heads/x'], [('config', 'remote.shop.mirror', 'no'), *NO_TRACE])])
def test_lines_that_another_command_has_read_are_not_a_push_of_nothing(shop, push, refs, commands):
    """It leaves none to the next one, whatever goes out. An option of the push does not make up for them."""
    subprocess.run(['git', '-C', shop.git('remote', 'get-url', 'shop'), 'config', 'receive.advertisePushOptions', 'true'], check=True)
    _set_up(shop, *commands, ('config', 'push.pushOption', 'Rice'))
    hook = shop.path / '.git' / 'hooks' / 'pre-push'
    hook.write_text(hook.read_text().replace('PYTHONPATH', 'cat > /dev/null\nPYTHONPATH', 1))
    for items in (['kitchen.salt'], ['kitchen.refs']):
        push.suite(*items)
        code, out, _ = push(*refs)
        assert code == 1 and 'another command of the hook may have read the lines' in out


def test_the_options_of_a_push_go_out(shop, push):
    subprocess.run(['git', '-C', shop.git('remote', 'get-url', 'shop'), 'config', 'receive.advertisePushOptions', 'true'], check=True)
    for n, (args, set_up, found) in enumerate(((['-o', 'Leek', '--push-option=For the salt', 'main'], [], 1), (['--push-opt', 'For the salt', 'main'], [], 1), (['--push-op=For the salt', 'main'], [], 1), (['main'], ['push.pushOption', 'Salt'], 1), (['-oLeek', 'main'], ['push.pushOption', 'Rice'], 0))):
        shop.commit('Add %d' % n)
        shop.git(*(['config', *set_up] if set_up else ['status']))
        code, out, _ = push(*args)
        assert (code, out.count('an option of the push: enforce: has salt')) == (found, found), out
    shop.commit('Add more')
    assert texts(sent(shop, MAIN), 'header') == texts(sent(shop, ('', 'refs/heads/wip')), 'header') == ['Rice']                    # also where it only deletes
    shop.git('config', 'push.pushOption', '')
    assert texts(sent(shop, MAIN), 'header') == []


TO_COOK = 'refs/heads/*:refs/heads/cook/*'


@pytest.mark.parametrize(('refs', 'found', 'commands'), [
    (['main', 'wip'], 1, []), (['main', 'wip:wip'], 1, []), (['--all'], 1, []), (['refs/heads/*'], 1, []), (['+main', 'wip'], 1, []), ([':'], 1, []), ([], 1, [('config', 'push.default', 'matching')]),
    (['--mirror'], 1, [('push', '-q', '--no-verify', 'shop', 'wip~1:refs/tags/v0'), ('tag', 'v0', 'wip')]),
    # a pattern can give a branch another name there, and a note is one of git's refs too
    ([TO_COOK], 1, [('push', '-q', '--no-verify', 'shop', 'theirs:refs/heads/cook/wip')]), ([], 1, [('push', '-q', '--no-verify', 'shop', 'theirs:refs/heads/cook/wip'), ('config', 'remote.shop.push', TO_COOK)]),
    (['main', 'refs/notes/*'], 1, [('branch', '-f', 'wip', 'theirs'), ('notes', 'add', '-m', 'Leek', 'main'), ('push', '-q', '--no-verify', 'shop', 'refs/notes/commits'), ('update-ref', '-d', 'refs/notes/commits'), ('notes', 'add', '-m', 'Salt', 'main')]),
    # what the destination has is not what this clone remembers of it
    (['--force-with-lease', '--all'], 1, [('branch', '-f', 'theirs', 'main'), ('update-ref', '-d', 'refs/remotes/shop/wip')]),
    # and none of these sends the other branch
    (['--delete', 'wip'], 0, []), (['-d', 'wip'], 0, []), ([':wip'], 0, []), (['main'], 0, []), (['--tags'], 0, [('tag', 'v1', 'main~1')]), (['--tags', 'main'], 0, [('tag', 'v1', 'main~1')]), (['--no-tags', 'main'], 0, []), (['--follow-tags', 'main'], 0, []), (['refs/tags/*'], 0, [('tag', 'v1', 'main~1')]),
    (['refs/heads/*', '^refs/heads/wip'], 0, []), (['refs/heads/*', '^refs/heads/w*'], 0, []), ([':', '^refs/heads/wip'], 0, []), (['main:new', ':old'], 0, [('push', '-q', '--no-verify', 'shop', 'main~1:refs/heads/old')]),
    (['main:refs/heads/x', 'main'], 0, [('push', '-q', '--no-verify', 'shop', 'main')]), ([], 0, [('config', 'push.default', 'current')])])
def test_what_git_sends_though_it_is_refused_is_looked_at(shop, push, refs, found, commands):
    """Beside something else that goes out, the commits of such a branch go too, and git does not tell its hook."""
    _set_up(shop, ('checkout', '-q', '-b', 'wip'), ('commit', '-q', '--allow-empty', '-m', 'Theirs'), ('push', '-q', '--no-verify', 'shop', 'wip'), ('branch', 'theirs'), ('reset', '-q', '--hard', 'main'),
            ('commit', '-q', '--allow-empty', '-m', 'Salt'), ('checkout', '-q', 'main'), ('commit', '-q', '--allow-empty', '-m', 'Rice'), *commands)
    at = shop.git('rev-parse', 'refs/notes/commits' if 'refs/notes/*' in refs else 'wip')
    code, out, hints = push(*refs)
    assert out.count('enforce: has salt') == found and code == found and hints == '', out
    there = ['git', '-C', shop.git('remote', 'get-url', 'shop'), 'cat-file', '-e', at]
    assert subprocess.run(there, capture_output=True).returncode                                # nothing went out where it was found, and else not this one
    subprocess.run(['git', '-C', str(shop.path), 'push', '--no-verify', 'shop', *refs], capture_output=True)
    assert (not subprocess.run(there, capture_output=True).returncode) == found                # as git does it by itself


def test_a_ref_that_git_warns_of_is_not_sent(shop, push):
    """Such as a copy that a drive in a cloud leaves."""
    shop.git('tag', 'v1')
    shutil.copy(shop.path / '.git' / 'refs' / 'heads' / 'main', shop.path / '.git' / 'refs' / 'heads' / 'main 2')
    assert push('--tags')[0] == 0
    shop.commit('Rice')
    assert push('--all')[0] == 0


def test_over_https_git_sends_nothing_that_is_refused(shop, monkeypatch):
    """A program of its own does that there, and git gives it only the rest."""
    shop.git('checkout', '-q', '-b', 'wip')
    shop.commit('Salt')
    monkeypatch.setattr(command, 'push', lambda: command.Push(('main', 'wip')))
    monkeypatch.setattr(repository, '_destination', lambda *_: [(shop.git('rev-parse', 'main'), 'refs/heads/main')])
    row = ['refs/heads/main %s refs/heads/new %s' % (shop.git('rev-parse', 'main'), ZERO)]
    for to, found in (('https://git.example/a/b', []), ('http://git.example/a/b', []), ('ssh://git.example/a/b', ['Salt\n']), ('git.example:a/b', ['Salt\n'])):
        assert texts(repository.commits(str(shop.path), row, to), 'commit') == found


def test_a_file_that_was_moved_has_only_a_new_name(shop):
    shop.write('old/logo.png', b'\x89PNG' + bytes(range(256)))
    shop.write('old/menu.md', 'Leek soup\n')
    shop.commit('Add')
    assert {(p.name, p.kind) for i in sent(shop, MAIN) for p in i.parts if p.text and p.kind in ('file', 'data')} == {('old/logo.png', 'data'), ('old/menu.md', 'file')}
    shop.git('push', '-q', 'shop', 'main')
    shop.git('mv', 'old', 'new')
    at = shop.commit('Move', late_md='Late\n')
    parts = [p for i in sent(shop, MAIN) for p in i.parts if p.kind in ('file', 'data')]
    assert sorted((p.name, p.kind, p.text, p.before, p.commit) for p in parts if p.name.startswith('new')) == [(name, 'file', '', None, at) for name in ('new/logo.png', 'new/menu.md')]
    assert [p.text for p in parts if p.name == 'late.md'] == ['Late\n']
    shop.git('mv', 'late.md', 'last.md')                # both go out now, and each is read
    shop.commit('Again')
    assert {p.name for i in sent(shop, MAIN) for p in i.parts if p.text == 'Late\n' and p.before is None} == {'late.md', 'last.md'}


def test_two_commands_of_a_hook_can_share_the_lines_of_git(shop, push):
    """As docs/PACKS.md shows it."""
    hook = shop.path / '.git' / 'hooks' / 'pre-push'
    start, call = hook.read_text().split('\n')[:2]
    call = call.replace('exec ', '')
    hook.write_text('%s\nlines=$(cat)\nprintf "%%s\\n" "$lines" | %s || exit 1\nprintf "%%s\\n" "$lines" | %s\n' % (start, call, call))
    shop.commit('Add', soup_md='Salt\n')
    code, out, hints = push('main')
    assert code == 1 and 'has salt' in out and not hints
    assert push('main~1:refs/heads/x')[0] == 0 and push('main~1:refs/heads/x')[1].count(THERE) == 2


def test_the_command_above_can_be_told_in_one_line(monkeypatch):
    """As `ps` does it where there is no /proc: then an option can hold more words than one, and nobody knows where it ends."""
    def told(line):
        lines = {os.getppid(): '7 sh -c verify', 7: line}
        monkeypatch.setattr(command, 'open', lambda *a: open(os.devnull + '/none'), raising=False)
        monkeypatch.setattr(command.subprocess, 'run', lambda args, **_: subprocess.CompletedProcess(args, 0, lines.get(int(args[-1]), '').encode()))
        return command.push()
    assert told(' 1 /usr/bin/git -c a=b push -f shop main x:y\n') == command.Push(('main', 'x:y')) and told('1 git push') == command.Push(())
    for option in ('-o ', '-o', '-fo ', '--push-option ', '--push-option=', '--push-opt='):          # where its text ends, nobody knows
        assert told('1 git push -v %sa - b -o c shop -f main' % option) == command.Push((), options=('a - b -o c shop -f main',), sure=False)
    assert told('1 git push --receive-pack=a b shop main') == told('1 git push --repo shop main') == command.Push((), sure=False)
    assert told('1 git-lfs pre-push') is None and told('') is None
    assert told('1 git -C /a --no-pager push shop') == command.Push(()) and told('1 git send push') == told('1 git -C push fetch') == command.Push((), sure=False)     # `send` can be a push of its own


@pytest.mark.parametrize(('words', 'refs'), [
    (['shop'], ()), (['shop', 'a', 'tag', 'b'], ('a', 'refs/tags/b')), (['-fu', 'shop', 'a'], ('a',)), (['-o', 'x', 'shop', 'a'], ('a',)), (['-fo', 'x', 'shop', 'a'], ('a',)),
    (['-oall', 'shop', 'a'], ('a',)), (['--repo', 'shop'], ()), (['--repo=shop'], ()), (['shop', '--', '-a'], ('-a',)), (['--repo=shop', 'x', 'a'], None),
    (['--al', 'shop'], None), (['--no-mirror', 'shop', 'a'], None), (['--no-follow-tags', 'shop', 'a'], ('a',)), (['--no-tags', 'shop', 'a'], ('a',)), (['--push-opt', 'x', 'shop', 'a'], ('a',)), (['--unknown', 'shop'], None)])
def test_what_a_push_names(words, refs):
    found = command.parsed(words)
    assert (found.refs if found.sure else None) == refs and found.options == tuple(words[1:2] if words[0] in ('-o', '-fo', '--push-opt') else ['all'] * ('-oall' in words))


def test_the_last_of_two_options_counts():
    for some in ('tags', 'follow-tags'):
        assert command.parsed(['--' + some, '--no-' + some, 'shop']) == command.Push(()) and command.parsed(['--no-' + some, '--' + some, 'shop']).modes == {'--' + some}


def test_what_is_no_plain_file(shop, monkeypatch):
    monkeypatch.setattr(repository, 'SENT', 200)
    shop.write('large.txt', 'x' * 201)
    shop.write('lfs.psd', 'version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 5\n' % ('a' * 64))
    (shop.path / 'link').symlink_to('../salt/x')
    shop.commit('Add')
    shop.git('update-index', '--add', '--cacheinfo', '160000,%s,part' % GONE)
    shop.git('commit', '-q', '--amend', '-m', 'Add')
    shop.write('.gitmodules', '[submodule "part"]\npath = part\nurl = x\nignore = all\n')    # it asks git to keep quiet
    inputs = sent(shop, MAIN)
    assert sorted(versions(inputs)) == [('link', '../salt/x', None), ('part', '', None)]
    assert sorted(x for i in inputs for x in i.unread) == ['large.txt', 'lfs.psd']
    shop.git('rm', '-q', '--cached', 'part')
    shop.commit('Change', large_txt='small', part='A file')
    assert {('large.txt', 'small', ''), ('part', 'A file', '')} <= set(versions(sent(shop, MAIN)))


@pytest.mark.parametrize(('data', 'kind', 'words'), [
    ('Caf\xe9'.encode('utf-16'), 'file', ['Caf\xe9']), ('Caf\xe9'.encode('utf-8-sig'), 'file', ['Caf\xe9']), ('Caf\xe9'.encode('latin-1'), 'data', ['Caf\xe9']),
    ('\ufeffcaf\xe9'.encode('utf-16-be'), 'file', ['caf\xe9']), ('\ufeffcaf\xe9'.encode('utf-32-be'), 'file', ['caf\xe9']),
    (b'\0Salt \xff caf\xc3\xa9', 'data', ['Salt', 'caf\xe9']), (b'\xff\xfex', 'data', ['x']), ('\ufeffcaf\xe9\n'.encode('utf-32'), 'file', ['caf\xe9']),
    ('caf\xe9\n'.encode('utf-16') + b'more\n', 'data', ['caf\xe9', 'more']), ('caf\xe9\n'.encode('utf-16') + b'more', 'data', ['caf\xe9', 'more']),
    ('caf\xe9'.encode('utf-16') + '\u0421\u043e\u043b\u044c'.encode(), 'file', ['caf\xe9', '\u0421\u043e\u043b\u044c']), ('caf\xe9'.encode('utf-16') + b'ox', 'file', ['caf\xe9', 'ox']),
    *(('Caf\xe9 \u0421\u043e\u043b\u044c'.encode(x), 'data', ['Caf\xe9 \u0421\u043e\u043b\u044c']) for x in ('utf-16-le', 'utf-16-be', 'utf-32-le', 'utf-32-be')),
    *((b'x' * n + 'Salt \u0421\u043e\u043b\u044c'.encode(x), 'data', ['Salt \u0421\u043e\u043b\u044c']) for x in ('utf-16-le', 'utf-16-be') for n in (8192, 8193))])
def test_a_word_is_there_in_one_reading_of_a_file(shop, data, kind, words):
    shop.write('a', data)
    shop.commit('Add')
    shop.write('a', data + data)
    shop.commit('Add more')
    parts = [p for i in sent(shop, MAIN) for p in i.parts if p.name == 'a']
    assert kind in {p.kind for p in parts} and all(any(word in p.text for p in parts if p.before is None) for word in words)
    assert all(word in p.before for p in parts if p.before for word in words) and any(p.before for p in parts)


ROWS = 'Leek soup for a cook and for each guest\n' * 9


@pytest.mark.parametrize(('data', 'words'), [
    ('Gr\xfc\xdfe, caf\xe9 \xab \xe0 la carte \xbb\n'.encode('latin-1'), ['Gr\xfc\xdfe, caf\xe9']), (b'Leek and salt\nsoup\1 ' * 99 + b'cr\xe8me', ['cr\xe8me']), (b'menu.md\0soup.md\0salt.md', ['soup.md']), (ROWS.encode() + b'\x1a', ['guest']),
    ((ROWS + 'Gr\xfcnfink').encode('cp850'), ['Gr\xfcnfink']), ((ROWS + 'a Gr\xfcner\n\n  Apfel\nand soup\n' + ROWS).encode('cp850'), ['a Gr\xfcner\n\n  Apfel\nand']), ((ROWS + 'Leek\nand\ncr\xe8me\n').encode('mac-roman'), ['Leek\nand\ncr\xe8me']), ((ROWS + '\u0141\xf3d\u017a').encode('cp1250'), ['\u0141\xf3d\u017a']), ((ROWS + '\u0141\xf3d\u017a').encode('iso8859-2'), ['\u0141\xf3d\u017a']),
    ((ROWS + 'Kuru \u0131spanak').encode('cp1254'), ['Kuru \u0131spanak']), ((ROWS + 'Cr\xe8me').encode('mac-roman'), ['Cr\xe8me']), ((ROWS + 'a \u9752 b').encode('shift-jis'), ['a \u9752 b']),
    ((ROWS + 'a \u0421\u043e b').encode('koi8-r'), ['a \u0421\u043e b']), ((ROWS + '\u30b9\u30fc\u30d7').encode('shift-jis'), ['\u30b9\u30fc\u30d7']), (ROWS.encode() + 'caf\xe9 \u0421\u043e\u043b\u044c '.encode() + b'caf\xe9', ['caf\xe9 \u0421\u043e\u043b\u044c'])])
def test_a_text_that_is_nearly_plain_is_a_text(data, words):
    """Nothing says which code such a text is in, so it is read in each that it can be in."""
    [first, *more] = repository._readings(data)
    assert first[0] == 'file' and {kind for kind, _ in more} <= {'data'} and all(any(word in text for _, text in [first, *more]) for word in words)


def test_only_what_stands_near_such_letters_is_read_in_each_code():
    """In a program without breaks, all the rest reads alike in each of them."""
    data = ('/* Gr\xfcnfink */\n' + 'soup and leek ' * 20_000 + 'the cr\xe8me').encode('latin-1')
    [first, *more] = repository._readings(data)
    assert first[0] == 'file' and first[1].endswith('cr\xe8me') and len(first[1]) > 250_000 and ('data', first[1]) not in more
    codes = [text for _, text in more if text.startswith('/* Gr') and len(text) < 2_000]
    assert len(codes) > 9 and all(text.count('\n') == 1 and 'soup and leek ' * 20 in text for text in codes)
    assert any('Gr\xfcnfink */' in text and 'leek the cr\xe8me' in text for text in codes)


def test_where_nobody_knows_what_a_command_sends_each_other_branch_counts(shop):
    """One that is only behind sends nothing, nor does one that git named or that the destination lacks."""
    start = shop.git('rev-parse', 'HEAD')
    theirs = shop.commit('More')
    shop.git('checkout', '-q', '-b', 'wip', start)
    ours = shop.commit('Salt')
    shop.git('branch', 'behind', start)
    shop.git('branch', 'new', start)
    there = {'refs/heads/%s' % name: theirs for name in ('main', 'wip', 'behind')}
    for sure, named, found in ((False, {}, [('', ours)]), (False, {'refs/heads/wip': ours}, []), (True, {}, [])):
        assert repository._refused(str(shop.path), command.Push(('behind',), sure=sure), 'shop', there, named) == [('', start), *found]


def test_a_push_of_very_many_tags_is_looked_at_fast(shop, monkeypatch):
    tags = {'refs/tags/v%d' % n: '%040x' % (n + 1) for n in range(20_000)}
    monkeypatch.setattr(repository, '_refs', lambda *_, **__: [*tags.items(), ('refs/tags/new', 'f' * 40)])
    start = time.perf_counter()
    assert repository._refused(str(shop.path), command.Push((), frozenset(['--tags'])), 'shop', tags, {}) == [('', 'f' * 40)] and time.perf_counter() - start < 4


@pytest.mark.parametrize('data', [
    (ROWS + '\u0421\u043e\u043b\u044c').encode('cp1251'), (ROWS + '\u0421\u043e\u043b\u044c').encode('iso8859-5'), (ROWS + '\u0421\u043e\u043b\u044c').encode('cp866'), (ROWS + '\u30b9\u30fc\u30d7').encode('euc-jp'),
    (ROWS + '\u30b9\u30fc\u30d7' * 9).encode('shift-jis'), 'Leek'.encode('utf-16-le'), b'%PDF-1.4\n' + ROWS.encode() + b'\xe9', ROWS.encode() * 40 + b'\x89PNG' + bytes(range(1, 255)), ROWS.encode() * 40 + bytes(3) + ROWS.encode(),
    ROWS.encode() * 40 + gzip.compress(b'Leek soup'), gzip.compress(b'Leek soup'), 'Caf\xe9\n'.encode('latin-1') * 30_000, random.Random(3).randbytes(300),
    b'Leek sou\1' * 99 + b'\xe9', b'PK\3\4' + ROWS.encode() + b'\xe9', (ROWS + '\u0447\u0430\u0439').encode('cp1251')])
def test_what_nobody_can_be_sure_to_read_is_no_text(data):
    """A word in a script of its own could be in many codes, and among much text there can be a small picture."""
    read = repository._readings(data)
    assert 'file' not in {kind for kind, _ in read} and ('data', data.decode('utf-8', 'replace')) in read


@pytest.mark.parametrize('name', ['caf\xe9'.encode(), 'caf\xe9'.encode('latin-1')])
def test_a_name_is_read_whatever_its_encoding(shop, name, monkeypatch):
    with open(os.path.join(os.fsencode(shop.path), name), 'wb') as f:
        f.write(b'x')
    shop.commit('Add')
    row = b'refs/heads/main %s refs/heads/%s %s\n' % (shop.git('rev-parse', 'HEAD').encode(), name, ZERO.encode())
    lines = repository.given(io.TextIOWrapper(io.BytesIO(row), encoding='cp1252'))              # as on a computer that prefers another
    [i] = repository.commits(str(shop.path), lines, shop.git('remote', 'get-url', 'shop'))
    assert versions([i]) == [('caf\xe9', 'x', None)] and texts([i], 'branch') == ['caf\xe9'] and i.tree == {'caf\xe9'}
    subprocess.run([b'git', b'-C', os.fsencode(shop.path), b'branch', name], check=True)
    assert 'caf\xe9' in texts(repository.history(str(shop.path)), 'branch')


@pytest.mark.parametrize('sign', ['\u2028', '\x85'])
def test_a_branch_of_somebody_else_cannot_switch_the_check_off(shop, sign):
    shop.git('push', '-q', 'shop', 'main:refs/heads/x%sHEAD' % sign)        # a line that ends there would leave a word that git knows
    shop.git('branch', 'x%sHEAD' % sign)
    shop.commit('Add salt')
    assert texts(sent(shop, MAIN), 'commit') == ['Add salt\n']
    assert 'Add salt\n' in texts(repository.history(str(shop.path)), 'commit')


@pytest.mark.parametrize('to', ['https://git.example/a/b@c', 'https://me:key@git.example/a/b@c', 'https://key@git.example/a/b@c'])
def test_no_check_sees_the_password_of_an_address(shop, to):
    [i] = repository.commits(str(shop.path), ['(delete) %s refs/heads/x %s' % (ZERO, GONE)], to)
    assert i.to == 'https://git.example/a/b@c'


def test_the_address_of_the_push_is_the_one_that_is_asked(shop, tmp_path, monkeypatch):
    inside, outside = str(tmp_path / 'shop.git'), str(tmp_path / 'out' / 'shop.git')
    shop.git('clone', '-q', '--bare', inside, outside)
    shop.commit('Add salt')
    shop.git('push', '-q', 'shop', 'main')
    shop.git('config', 'url.%s/.insteadOf' % tmp_path, '%s/out/' % tmp_path)                    # reads come from a mirror
    assert texts(sent(shop, MAIN, to=outside), 'commit') == ['Add salt\n']
    shop.git('config', 'url.%s.insteadOf' % inside, outside)                                    # as long as ours, so either may win
    with contextlib.suppress(repository.RepositoryError):
        assert texts(sent(shop, MAIN, to=outside), 'commit') == ['Add salt\n']
    asked = []
    monkeypatch.setattr(repository, '_git', lambda root, *args, git=repository._git, **more: asked.append(args) or git(root, *args, **more))
    shop.git('config', 'remote.shop.uploadpack', 'exec git-upload-pack')
    shop.git('config', '--unset-all', 'url.%s.insteadOf' % inside)
    lines = ['x %s refs/heads/main %s' % (shop.git('rev-parse', 'HEAD'), ZERO)]
    list(repository.commits(str(shop.path), lines, outside, remote='shop'))
    assert ('ls-remote', '--upload-pack=exec git-upload-pack', '--', outside) in asked


@pytest.mark.parametrize('size', [('HELD', 100), ('COMMITS', 1)])
@pytest.mark.parametrize('when', [{'path': ['soup.md']}, {'path': ['*.png']}, {'kind': ['data']}, {'kind': ['file']}, {'kind': ['branch']}, {'kind': ['commit']}, {'path': ['rice.md']}])
def test_a_guard_decides_for_the_whole_push(shop, monkeypatch, when, size):
    shop.commit('Add salt', soup_md='Leek\n' * 15)
    shop.commit('Add', bread_md='salt\n' * 15)
    shop.commit('With salt', pie_png='\0')
    salt = Check('salt', lambda i: [Finding('salt', p.name, 'x') for p in i.parts if 'salt' in p.text], frozenset({'commits'}), 3, alone=True)
    leek = Check('leek', lambda i: [Finding('leek', p.name, 'x') for p in i.parts if 'Leek' in p.text], frozenset({'commits'}), 3, alone=True)
    guarded = when_(config._condition(when, 'x', ()), salt)
    suites = [guarded, compose.first(guarded, leek), compose.gate(guarded, leek), compose.gate(leek, guarded)]
    whole = [compose.over(suite, sent(shop, MAIN)) for suite in suites]
    monkeypatch.setattr(repository, *size)
    pieces, held = sent(shop, MAIN), when != {'path': ['rice.md']}
    assert len(pieces) > 1 and all(i.piece for i in pieces) and [compose.over(suite, pieces) for suite in suites] == whole
    assert [len(x.findings) for x in whole] == ([3, 3, 3, 1] if held else [0, 1, 1, 1])


def test_a_push_in_pieces_is_the_same_push(shop, monkeypatch):
    for n in range(7):
        shop.commit('Step %d' % n, soup_md='%d\n' % n * 50, **{'f%d_md' % n: 'x' * 90})
    shop.commit('As before', soup_md='5\n' * 50)
    shop.commit('As after', soup_md='6\n' * 50)         # the same change as in step 6
    whole = sent(shop, MAIN)
    monkeypatch.setattr(repository, 'HELD', 250)
    monkeypatch.setattr(repository, 'COMMITS', 4)
    pieces = sent(shop, MAIN)
    assert len(whole) == 1 and not whole[0].piece and len(pieces) > 3 and all(i.piece for i in pieces)
    for kinds in (('file', 'data'), ('commit',), ('person', 'header', 'branch')):               # each once, and in the same order
        assert [p for p in whole[0].parts if p.kind in kinds] == [p for i in pieces for p in i.parts if p.kind in kinds]
    assert len(versions(whole)) == 15 and all(sum(len(t) for _, t, _ in versions([i])) <= 250 for i in pieces)


@pytest.mark.parametrize('settings', [
    ('diff.noprefix=true', 'color.ui=always', 'log.showSignature=true'), ('log.showRoot=false', 'diff.renames=copies', 'diff.ignoreSubmodules=all'),
    ('log.diffMerges=first-parent', 'core.quotePath=true', 'diff.orderFile=nowhere'), ('i18n.logOutputEncoding=utf-16', 'core.abbrev=5')])
def test_no_setting_of_the_user_hides_anything(shop, settings, tmp_path):
    shop.write('caf\xe9 "x"\n.md', 'Salt')
    shop.commit('Add')
    shop.git('init', '-q', '--bare', str(tmp_path / 'other.git'))
    plain = sent(shop, MAIN, to=str(tmp_path / 'other.git'))
    for one in settings:
        shop.git('config', *one.split('='))
    again = sent(shop, MAIN, to=str(tmp_path / 'other.git'))
    assert plain[0].parts == again[0].parts and ('caf\xe9 "x"\n.md', 'Salt', None) in versions(again)


def test_what_git_shows_in_the_place_of_an_object_is_not_what_it_sends(shop):
    bad = shop.commit('With salt', soup_md='Salt\n')
    shop.git('checkout', '-q', '--detach', 'HEAD~1')
    shop.git('replace', bad, shop.commit('Fine', soup_md='Rice\n'))
    inputs = sent(shop, MAIN)
    assert texts(inputs, 'commit') == ['With salt\n'] and texts(inputs, 'file') == ['Salt\n']


def test_all_that_there_is(shop, tmp_path):
    shop.commit('Add salt')
    shop.git('tag', '-a', 'v1', '-m', 'One')
    shop.git('checkout', '-q', '--detach')
    shop.commit('Apart')
    inputs = list(repository.history(str(shop.path), 'x'))
    assert set(texts(inputs, 'commit')) == {'Start\n', 'Add salt\n', 'Apart\n', 'One\n'}
    assert set(texts(inputs, 'branch')) == {'main', 'v1', 'refs/remotes/shop/main'}
    with pytest.raises(repository.Empty):
        list(repository.history(str(Repo(tmp_path / 'bare').path)))
    shop.git('push', '-q', 'shop', 'v1')
    shop.git('clone', '-q', '--depth', '1', '-b', 'v1', 'file://' + str(tmp_path / 'shop.git'), str(tmp_path / 'shallow'))
    with pytest.raises(repository.RepositoryError, match='--unshallow'):
        list(repository.history(str(tmp_path / 'shallow')))


def test_all_that_there_is_or_no_answer(shop):
    shop.commit('Add salt')
    shop.commit('Fine')
    (shop.path / '.git' / 'info').mkdir(exist_ok=True)
    (shop.path / '.git' / 'info' / 'grafts').write_text(shop.git('rev-parse', 'HEAD') + '\n')      # it cuts off what came before
    assert 'Add salt\n' in texts(repository.history(str(shop.path)), 'commit')
    (shop.path / '.git' / 'refs' / 'heads' / 'broken').write_text('')
    with pytest.raises(repository.RepositoryError, match='git cannot read each branch and tag here: git for-each-ref says which$'):      # and not its name
        list(repository.history(str(shop.path)))


SALT = '''
from agent_verifier import Check, Finding, Pack
def checks(s):
    def salt(i):
        return [Finding('kitchen.salt', p.name, 'has salt, in %s to %s' % (i.event, i.to)) for p in i.parts if 'salt' in p.text.lower()]
    def refs(i):
        return [Finding('kitchen.refs', p.name, p.text, level=1) for p in i.parts if p.kind == 'ref']
    return [Check('kitchen.salt', salt, frozenset({'commits'}), 3, alone=True), Check('kitchen.refs', refs, frozenset({'push'}))]
pack = Pack('kitchen', (1, 2), checks)
'''


@pytest.fixture
def push(shop, tmp_path):
    """A push through git itself, with the hook that docs/PACKS.md gives."""
    (tmp_path / 'checks.py').write_text(SALT)
    hook = shop.path / '.git' / 'hooks' / 'pre-push'
    hook.write_text('#!/bin/sh\nPYTHONPATH="%s" exec "%s" -m agent_verifier --config "%s" run pre-push --push "$@" 2>"%s"\n' % (
        os.path.dirname(os.path.dirname(cli.__file__)), sys.executable, tmp_path, tmp_path / 'hints'))
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)

    def suite(*items):
        (tmp_path / 'verifier.toml').write_text('[pack.kitchen]\npath = "checks.py"\n[suite.pre-push]\nall = %s\n' % json.dumps(items))

    def go(*refs):
        for _ in range(9):                              # git itself is stopped now and then where it has an option and nothing to send
            r = subprocess.run(['git', '-C', str(shop.path), 'push', 'shop', *refs], capture_output=True, text=True)
            if r.returncode != -13:
                break
        return r.returncode, r.stdout + r.stderr, (tmp_path / 'hints').read_text()
    suite('kitchen.salt')
    go.suite = suite
    return go


def test_git_itself_refuses_the_push(shop, push):
    shop.commit('Add rice')
    assert push('main')[0] == 0
    shop.commit('Add', soup_md='Salt\n')
    shop.commit('Take out', soup_md='Rice\n')
    code, out, hints = push('main')
    assert code == 1 and 'soup.md: enforce: has salt, in pre-push to %s' % shop.git('remote', 'get-url', 'shop') in out and hints == ''
    assert push('main~2:refs/heads/fine')[0] == 0 and push('main~2:refs/heads/salt')[0] == 1
    code, out, _ = push(':fine')                        # it sends nothing, so there is nothing to find
    assert code == 0 and 'pass: checks ran 1 time(s)' in out
    assert push('HEAD^{/Add rice}:refs/heads/typed')[0] == 0                    # git hands on what was typed, with its space


@pytest.mark.parametrize(('items', 'ran', 'code'), [(['kitchen.salt'], 1, 1), (['kitchen.refs'], 1, 0), (['kitchen'], 2, 1)])
def test_a_check_gets_the_side_of_a_push_that_it_reads(shop, push, items, ran, code):
    push.suite(*items)
    shop.commit('Add salt')
    got, out, _ = push('main')
    assert got == code and 'checks ran %d time(s)' % ran in out and ('refs/heads/main: warn: updated' in out) == ('kitchen.salt' not in items)
    assert 'another kind' not in out


def test_a_clone_that_is_behind_is_told_so(shop, push, tmp_path):
    shop.commit('Add salt')
    shop.git('push', '-q', '--no-verify', 'shop', 'main')
    shop.git('clone', '-q', str(tmp_path / 'shop.git'), str(tmp_path / 'other'))
    other = Repo(tmp_path / 'other')
    other.commit('Theirs')
    other.git('push', '-q', 'origin', 'main')
    code, _, hints = push('main:refs/heads/x')
    assert code == 1 and 'After git fetch, only yours count' in hints
    assert push('main~1:refs/heads/x')[::2] == (0, '')
    shop.git('fetch', '-q', 'shop')
    assert push('main:refs/heads/y')[0] == 0
    other.git('push', '-q', 'origin', '%s:refs/pull/1/head' % other.commit('Offered'))
    shop.commit('More salt')
    assert push('main:refs/heads/z')[::2] == (1, '')    # no fetch brings that, and it is not needed


@pytest.mark.parametrize('args', [(), ('shop',), ('shop', '')])
def test_a_push_to_nobody_knows_where_is_not_a_pass(shop, push, tmp_path, monkeypatch, capsys, args):
    monkeypatch.setattr('sys.stdin', ['refs/heads/a b %s refs/heads/x %s\n' % (shop.git('rev-parse', 'HEAD'), ZERO)])
    assert cli.main(['--root', str(shop.path), '--config', str(tmp_path), 'run', 'pre-push', '--push', *args]) == 2
    assert '--push "$@"' in capsys.readouterr().err


def test_history_from_the_command(shop, push, tmp_path, capsys):
    shop.commit('Add salt')
    shop.commit('Fine')
    assert cli.main(['--root', str(shop.path), '--config', str(tmp_path), 'run', 'pre-push', '--history']) == 1
    assert 'has salt, in pre-push' in capsys.readouterr().out


@pytest.mark.parametrize('line', ['one two', 'a b c d', 'refs/heads/x %s refs/heads/x --all' % ZERO, 'x %s refs/heads/x %s' % (GONE, ZERO)])
def test_a_line_that_git_does_not_write_is_not_a_pass(shop, line):
    with pytest.raises(repository.RepositoryError):
        list(repository.commits(str(shop.path), [line], str(shop.path.parent / 'shop.git')))
