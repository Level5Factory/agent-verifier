"""The edge, against real git repositories, and the command from end to end."""
import io
import json
import os
import re
import subprocess
import sys

import pytest

from agent_verifier import cli
from agent_verifier.edge import repository

ZERO = '0' * 40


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


def test_a_file_that_git_lfs_keeps_is_named(repo):
    repo.write('soup.md', 'version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 5\n' % ('ab' * 32))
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
    lines = ['refs/heads/x %s refs/heads/%s %s' % x for x in (
        (second, 'new', ZERO), (second, 'on', first), (side, 'back', second), (ZERO, 'gone', first), (second, 'far', 'ab' * 20))]
    i = repository.push(str(repo.path), lines)
    assert [(p.name[11:], p.text) for p in i.parts if p.kind == 'ref'] == [
        ('new', 'created'), ('on', 'updated'), ('back', 'forced'), ('gone', 'deleted'), ('far', 'unknown')]
    assert [p.text for p in i.parts if p.kind == 'root'] == [first]
    with pytest.raises(repository.RepositoryError):
        repository.push(str(repo.path), ['one two'])


PACK = '''
from agent_verifier import Check, Finding, Fixture, Input, Pack, Part
def checks(s):
    def salt(i):
        if any('BREAK' in p.text for p in i.parts):
            raise RuntimeError('broken')
        return [Finding('kitchen.salt', p.name, 'has salt', 'use less', 2) for p in i.parts if 'Salt' in p.text]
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
                      (('--push',), 'git named no ref to push'),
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
