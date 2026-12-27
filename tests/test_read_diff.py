"""A unified diff read into the parts of a change, each line at its own number."""
import os
import shutil
import subprocess

import pytest

from agent_verifier.read import DiffError, change, parts

ONE = '''diff --git a/x.txt b/x.txt
--- a/x.txt
+++ b/x.txt
@@ -2,3 +2,4 @@
 two
-three
+THREE
+three and a half
 four
'''


def test_each_line_is_at_its_own_number():
    (p,), unread = parts(ONE)
    assert unread == ()
    assert (p.name, p.kind) == ('x.txt', 'file')
    assert p.text.split('\n')[1:5] == ['two', 'THREE', 'three and a half', 'four']
    assert p.text.split('\n')[0] == ''                       # line 1 is not in the diff
    assert p.before.split('\n')[1:4] == ['two', 'three', 'four']


def test_a_new_file_has_no_before_and_a_deleted_one_no_text():
    new = 'diff --git a/n b/n\nnew file mode 100644\n--- /dev/null\n+++ b/n\n@@ -0,0 +1,2 @@\n+a\n+b\n'
    gone = 'diff --git a/o b/o\ndeleted file mode 100644\n--- a/o\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n\\ No newline at end of file\n'
    (n,), _ = parts(new)
    (o,), _ = parts(gone)
    assert (n.name, n.text, n.before) == ('n', 'a\nb\n', None)
    assert (o.name, o.text, o.before) == ('o', '', 'gone\n')


def test_a_quoted_path_is_read_with_its_escapes():
    d = '--- "a/caf\\303\\251 \\"x\\".txt"\n+++ "b/caf\\303\\251 \\"x\\".txt"\n@@ -1 +1 @@\n-a\n+b\n'
    (p,), _ = parts(d)
    assert p.name == 'café "x".txt'


def test_a_binary_file_is_unread():
    found, unread = parts('diff --git a/p.png b/p.png\nBinary files a/p.png and b/p.png differ\n')
    assert (found, unread) == ((), ('p.png',))


def test_the_input_of_a_change():
    i = change(ONE + 'diff --git a/p.png b/p.png\nBinary files a/p.png and b/p.png differ\n', session='s')
    assert (i.surface, i.session, i.unread) == ('change', 's', ('p.png',))
    assert i.tree == frozenset({'x.txt', 'p.png'})               # both exist after the change


def test_several_hunks_in_one_file():
    d = '--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+A\n@@ -9,2 +9,2 @@\n i\n-j\n+J\n'
    (p,), _ = parts(d)
    lines = p.text.split('\n')
    assert (lines[0], lines[8], lines[9]) == ('A', 'i', 'J')


@pytest.mark.parametrize('d, says', [
    ('--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n', 'the diff ends inside a hunk'),
    ('--- a/f\n+++ b/f\n@@ -1 +1 @@\n a\n+b\n+c\n', 'more lines than its header says'),
    ('--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\nb\n', 'the hunk ends early'),
    ('@@ -1 +1 @@\n-a\n+b\n', 'a hunk outside any file'),
    ('--- a/f\n+++ b/f\n@@ bad @@\n', 'cannot be read'),
    ('--- a/f\n+++ b/f\n@@ -1 +99999999,2 @@\n+a\n+b\n', 'more than'),
    ('--- /dev/null\n+++ /dev/null\n', 'neither before nor after'),
])
def test_a_diff_that_does_not_add_up_is_refused(d, says):
    with pytest.raises(DiffError) as e:
        parts(d)
    assert says in str(e.value)


@pytest.mark.parametrize('d', [
    'a commit message\nwith lines\n',
    '*** a/f\n--- b/f\n***************\n*** 1 ****\n! a\n--- 1 ----\n! b\n',            # a context diff
    '\x1b[1mdiff --git a/f b/f\x1b[m\n\x1b[1m--- a/f\x1b[m\n\x1b[1m+++ b/f\x1b[m\n',       # a coloured one
])
def test_text_that_holds_no_unified_diff_is_refused(d):
    with pytest.raises(DiffError) as e:
        parts(d)
    assert 'nothing in it reads as a unified diff' in str(e.value)


def test_an_empty_text_is_an_empty_change():
    assert parts('') == ((), ())


def test_lines_end_at_newline_alone():
    d = '--- a/f\n+++ b/f\n@@ -1,2 +1,4 @@\n a\n+\x0c\n+b\u2028 c\x85d\x1ce\v\n x\n'
    (p,), _ = parts(d)
    assert p.text == 'a\n\x0c\nb\u2028 c\x85d\x1ce\v\nx\n'
    assert p.before == 'a\nx\n'


def test_a_diff_written_with_crlf_reads_as_with_lf():
    d = ONE.replace('\n', '\r\n')
    assert parts(d) == parts(ONE)


def test_a_lone_carriage_return_is_content():
    (p,), _ = parts('--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+a\rb\n')
    assert p.text == 'a\rb\n'


def test_a_pure_rename_a_copy_and_a_mode_change_are_unread():
    d = ('diff --git a/old name.txt b/new name.txt\nsimilarity index 100%\nrename from old name.txt\nrename to new name.txt\n'
         'diff --git a/s.txt b/t.txt\nsimilarity index 100%\ncopy from s.txt\ncopy to t.txt\n'
         'diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n')
    found, unread = parts(d)
    assert (found, unread) == ((), ('new name.txt', 't.txt', 'run.sh'))
    assert change(d).tree == frozenset({'new name.txt', 't.txt', 'run.sh'})


def test_a_rename_with_changes_is_a_part_under_its_new_name():
    d = ('diff --git a/a.txt b/b.txt\nsimilarity index 50%\nrename from a.txt\nrename to b.txt\n'
         '--- a/a.txt\n+++ b/b.txt\n@@ -1 +1 @@\n-x\n+y\n')
    i = change(d)
    assert [(p.name, p.text, p.before) for p in i.parts] == [('b.txt', 'y\n', 'x\n')]
    assert i.tree == frozenset({'b.txt'})


def test_an_empty_file_created_or_deleted_is_a_part():
    d = ('diff --git a/e b/e\nnew file mode 100644\nindex 0000000..e69de29\n'
         'diff --git a/g b/g\ndeleted file mode 100644\nindex e69de29..0000000\n')
    i = change(d)
    assert [(p.name, p.text, p.before) for p in i.parts] == [('e', '', None), ('g', '', '')]
    assert i.tree == frozenset({'e'})


def test_a_git_binary_patch_is_unread():
    d = ('diff --git a/p.bin b/p.bin\nnew file mode 100644\nindex 0000000..1234567\nGIT binary patch\nliteral 3\n'
         'Kc${NkU|;|M00aO8\n\nliteral 0\nHcmV?d00001\n\n')
    i = change(d)
    assert (i.parts, i.unread, i.tree) == ((), ('p.bin',), frozenset({'p.bin'}))


def test_a_binary_name_with_and_in_it():
    d = ('diff --git a/terms and conditions.pdf b/terms and conditions.pdf\n'
         'Binary files a/terms and conditions.pdf and b/terms and conditions.pdf differ\n')
    assert parts(d) == ((), ('terms and conditions.pdf',))
    assert parts('Binary files a/x and y.pdf and b/x and y.pdf differ\n') == ((), ('x and y.pdf',))


def test_a_deleted_file_is_not_in_the_tree():
    gone = 'diff --git a/o b/o\ndeleted file mode 100644\n--- a/o\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n'
    i = change(ONE + gone + 'diff --git a/q.png b/q.png\ndeleted file mode 100644\nBinary files a/q.png and /dev/null differ\n')
    assert i.tree == frozenset({'x.txt'})
    assert i.unread == ('q.png',)


def test_the_output_of_format_patch():
    d = ('From 0123456789abcdef0123456789abcdef01234567 Mon Sep 17 00:00:00 2001\nFrom: A Writer <a@example.org>\n'
         'Subject: [PATCH] A change\n\n---\n x.txt | 3 ++-\n 1 file changed, 2 insertions(+), 1 deletion(-)\n\n'
         + ONE + '-- \n2.43.0\n\n')
    (p,), _ = parts(d)
    assert p.name == 'x.txt' and p.text.split('\n')[1:5] == ['two', 'THREE', 'three and a half', 'four']


def test_the_lines_of_all_files_together_are_bounded():
    one = '--- a/f%d\n+++ b/f%d\n@@ -1 +400000 @@\n-a\n+b\n'
    parts(one % (1, 1) + one % (2, 2))
    with pytest.raises(DiffError) as e:
        parts(one % (1, 1) + one % (2, 2) + one % (3, 3))
    assert 'more than 1000000 lines' in str(e.value)


NORMAL = '--- a/n.txt\n+++ b/n.txt\n@@ -1 +1 @@\n-a\n+b\n'


@pytest.mark.parametrize('head, old, new', [
    ('diff --git run.sh run.sh\n', '--- run.sh\n', '+++ run.sh\n'),                   # git diff --no-prefix
    ('diff --git i/run.sh w/run.sh\n', '--- i/run.sh\n', '+++ w/run.sh\n'),           # diff.mnemonicPrefix
])
def test_paths_with_no_prefix_or_another_one(head, old, new):
    (p,), _ = parts(head + old + new + '@@ -1 +1 @@\n-a\n+b\n')
    assert p.name == 'run.sh'
    found, unread = parts(head.replace('run.sh', 'p.bin') + 'new file mode 100644\nindex 0000000..1234567\nGIT binary patch\n'
                          'literal 3\nKc${NkU|;|M00aO8\n\n' + 'diff --git a/n.txt b/n.txt\n' + NORMAL)
    assert ([q.name for q in found], unread) == (['n.txt'], ('p.bin',))
    found, unread = parts(head + 'old mode 100644\nnew mode 100755\n' + 'diff --git a/n.txt b/n.txt\n' + NORMAL)
    assert ([q.name for q in found], unread) == (['n.txt'], ('run.sh',))


def test_a_section_whose_names_cannot_be_read_is_refused():
    with pytest.raises(DiffError) as e:
        parts('diff --git one two three\nold mode 100644\nnew mode 100755\ndiff --git a/n.txt b/n.txt\n' + NORMAL)
    assert 'names cannot be read' in str(e.value)


def test_a_rename_with_no_prefixes_takes_its_names_from_rename_from_and_to():
    d = 'diff --git old name new name\nsimilarity index 100%\nrename from old name\nrename to new name\n'
    assert parts(d) == ((), ('new name',))


@pytest.mark.parametrize('line, says', [
    ('Only in new: secret.txt', 'on one side only'),
    ('Files old/x and new/x differ', 'only that two files differ'),
])
def test_what_diff_r_says_of_a_file_it_does_not_show_is_refused(line, says):
    with pytest.raises(DiffError) as e:
        parts(NORMAL + line + '\n')
    assert says in str(e.value)


def test_a_file_changed_twice_is_refused():
    with pytest.raises(DiffError) as e:
        parts(NORMAL + NORMAL.replace('-a\n+b', '-b\n+c'))
    assert 'changed twice' in str(e.value)
    with pytest.raises(DiffError):                           # deleted by a later patch
        parts(NORMAL + 'diff --git a/n.txt b/n.txt\ndeleted file mode 100644\n--- a/n.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-b\n')


@pytest.mark.parametrize('d, says', [
    ('--- a/f\n+++ b/f\n@@ -0,0 +0,1 @@\n+a\n', 'starts at line 0'),
    ('--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\n-b\n+B\n@@ -2 +2 @@\n-b\n+C\n', 'an earlier hunk'),
    ('--- a/f\n+++ b/f\n', 'has no hunk'),
    ('diff --git a/e b/e\nnew file mode 100644\nindex 0000000..3b18e51\n', 'cut short'),
    ('diff --git a/e b/e\ndeleted file mode 100644\nindex 3b18e51..0000000\n', 'cut short'),
    ('diff --git a/e b/e\nnew file mode 100644\n', 'no `index` line'),            # cut off after the mode line
    ('diff --git a/e b/e\ndeleted file mode 100644\n', 'no `index` line'),
])
def test_a_diff_cut_short_or_with_hunks_that_overlap_is_refused(d, says):
    with pytest.raises(DiffError) as e:
        parts(d)
    assert says in str(e.value)


# ---- diffs that git and diff write themselves (the third review) -------------------------------------------------
GIT = shutil.which('git')
needs_git = pytest.mark.skipif(GIT is None, reason='git is not here')


def _git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def _repo(tmp_path, files):
    _git(tmp_path, 'init', '-q')
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'one')
    return tmp_path


LONG = ''.join('line %d\n' % i for i in range(1, 30))


@needs_git
@pytest.mark.parametrize('first', ['s.txt', 'z.txt'])
def test_a_copy_beside_its_changed_source_is_read_in_either_order(tmp_path, first):
    repo = _repo(tmp_path, {first: LONG})
    other = 'a.txt' if first == 'z.txt' else 't.txt'
    (repo / other).write_text(LONG + 'more\n')
    (repo / first).write_text(LONG.replace('line 3\n', 'line three\n'))
    _git(repo, 'add', '-A')
    d = _git(repo, 'diff', '--cached', '-C', '-C')
    assert 'copy from' in d
    found, unread = parts(d)
    assert sorted(p.name for p in found) == sorted([first, other]) and unread == ()


@needs_git
@pytest.mark.parametrize('order', [[], ['--reverse']], ids=['newest first', 'oldest first'])
def test_a_series_that_changes_then_renames_a_file_is_refused(tmp_path, order):
    repo = _repo(tmp_path, {'a.txt': LONG})
    (repo / 'a.txt').write_text(LONG + 'x\n')
    _git(repo, 'commit', '-qam', 'two')
    _git(repo, 'mv', 'a.txt', 'b.txt')
    _git(repo, 'commit', '-qm', 'three')
    d = _git(repo, 'log', '-p', '-M', '--format=', *order, 'HEAD~2..HEAD')
    with pytest.raises(DiffError, match='changed twice'):
        change(d)


@needs_git
def test_a_rename_with_a_quoted_new_name_and_one_written_backwards_keep_their_names(tmp_path):
    repo = _repo(tmp_path, {'cafe.txt': LONG})
    _git(repo, 'mv', 'cafe.txt', 'caf\u00e9.txt')
    (repo / 'caf\u00e9.txt').write_text(LONG + 'x\n')
    _git(repo, 'add', '-A')
    d = _git(repo, 'diff', '--cached', '-M')
    i = change(d)
    assert [p.name for p in i.parts] == ['caf\u00e9.txt'] and i.tree == {'caf\u00e9.txt'}
    back = change(_git(repo, 'diff', '--cached', '-M', '-R'))
    assert [p.name for p in back.parts] == ['cafe.txt'] and back.tree == {'cafe.txt'}


def test_diff_ruN_adds_and_deletes_files_with_its_times_of_1970(tmp_path):
    old, new = tmp_path / 'old', tmp_path / 'new'
    old.mkdir()
    new.mkdir()
    (old / 'gone.txt').write_text('a\nb\n')
    (new / 'added.txt').write_text('c\n')
    (old / 'same.txt').write_text('x\n')
    (new / 'same.txt').write_text('y\n')
    run = subprocess.run(['diff', '-ruN', 'old', 'new'], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert '1970-01-01' in run.stdout
    i = change(run.stdout)
    by = {p.name: p for p in i.parts}
    assert by['new/added.txt'].before is None and by['old/gone.txt'].text == '' and 'new/same.txt' in by
    assert i.tree == {'new/added.txt', 'new/same.txt'}                  # the deleted file is not in the tree


@pytest.mark.parametrize('line', ['File old/x is a regular file while file new/x is a directory',
                                  'Symbolic links old/l and new/l differ', 'Common subdirectories: old/d and new/d'])
def test_a_diff_r_line_that_compares_nothing_is_refused(line):
    d = '--- a.txt\n+++ a.txt\n@@ -1 +1 @@\n-a\n+b\n' + line + '\n'
    with pytest.raises(DiffError, match='did not compare'):
        change(d)


def test_a_patch_message_that_reads_like_a_diff_r_line_is_not_refused():
    d = ('From 0123456789abcdef0123456789abcdef01234567 Mon Sep 17 00:00:00 2001\nFrom: t <t@t>\nSubject: [PATCH] x\n\n'
         'Only in CI: the tests run twice\nFiles a and b differ\n---\n a.txt | 2 +-\n\n'
         'diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n')
    assert [p.name for p in change(d).parts] == ['a.txt']


@needs_git
def test_a_change_of_type_that_git_writes_as_two_sections_is_one_file(tmp_path):
    repo = _repo(tmp_path, {'f': 'text\n', 'other.txt': 'a\n'})
    (repo / 'f').unlink()
    os.symlink('other.txt', repo / 'f')
    (repo / 'other.txt').write_text('b\n')
    _git(repo, 'add', '-A')
    d = _git(repo, 'diff', '--cached')
    assert d.count('diff --git a/f b/f') == 2
    i = change(d)
    assert sorted(p.name for p in i.parts) == ['f', 'other.txt'] and 'f' in i.tree
    f = next(p for p in i.parts if p.name == 'f')
    assert f.before == 'text\n' and f.text == 'other.txt\n'


@pytest.mark.parametrize('first', [
    '--- old/gone.txt\t2026-12-01 10:00:00.000000000 +0000\n+++ new/gone.txt\t1970-01-01 00:00:00.000000000 +0000\n'
    '@@ -1 +0,0 @@\n-a\n',
    '--- a/f\n+++ b/f\n'])
def test_a_binary_line_ends_the_file_before_it(first):
    d = first + 'Binary files old/p.bin and new/p.bin differ\n'
    if first.startswith('--- a/f'):
        with pytest.raises(DiffError, match='no hunk'):
            change(d)
    else:
        i = change(d)
        assert 'new/gone.txt' not in i.tree and next(p for p in i.parts if p.name == 'old/gone.txt').text == ''


@needs_git
@pytest.mark.parametrize('to_binary', [True, False], ids=['link to binary', 'binary to link'])
def test_a_change_of_type_with_a_binary_side_is_unread(tmp_path, to_binary):
    repo = _repo(tmp_path, {'other.txt': 'a\n'})
    if to_binary:
        os.symlink('other.txt', repo / 'p')
    else:
        (repo / 'p').write_bytes(b'\0\1\2binary')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'two')
    (repo / 'p').unlink()
    if to_binary:
        (repo / 'p').write_bytes(b'\0\1\2binary')
    else:
        os.symlink('other.txt', repo / 'p')
    _git(repo, 'add', '-A')
    i = change(_git(repo, 'diff', '--cached'))
    assert 'p' in i.unread and 'p' not in [x.name for x in i.parts] and 'p' in i.tree


def test_a_binary_files_line_that_names_no_file_is_refused():
    with pytest.raises(DiffError, match='names no file'):
        parts('--- a/x.txt\n+++ b/x.txt\n@@ -1 +1 @@\n-a\n+b\nBinary files differ\n')
    with pytest.raises(DiffError, match='names no file'):
        parts('Binary files /dev/null and /dev/null differ\n')


@needs_git
def test_a_newer_delete_and_an_older_create_of_one_type_are_two_changes_not_one(tmp_path):
    # newest-first `git log -p`: the commit that deletes f comes before the one that made it
    repo = _repo(tmp_path, {'f': 'text\n'})
    (repo / 'f').unlink()
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'gone')
    d = _git(repo, 'log', '-p', '--format=')
    assert d.index('deleted file mode') < d.index('new file mode')
    with pytest.raises(DiffError, match='changed twice'):
        change(d)
    # planted: the two modes differ in type (a file that becomes a link, as git writes it): one change of f
    d = ('diff --git a/f b/f\ndeleted file mode 100644\nindex 8e27be7..0000000\n--- a/f\n+++ /dev/null\n@@ -1 +0,0 @@\n-text\n'
         'diff --git a/f b/f\nnew file mode 120000\nindex 0000000..a4ff3b3\n--- /dev/null\n+++ b/f\n@@ -0,0 +1 @@\n+o\n')
    (f,) = change(d).parts
    assert f.before == 'text\n' and f.text == 'o\n'


MESSAGE = 'From 0123456789abcdef0123456789abcdef01234567 Mon Sep 17 00:00:00 2001\nFrom: t <t@t>\nSubject: [PATCH %d/2] x\n\n'


def test_a_patch_message_is_skipped_past_a_line_that_starts_with_diff_and_in_each_patch_of_a_series():
    one = 'diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-a\n+b\n-- \n2.43.0\n\n'
    two = 'diff --git a/c.txt b/c.txt\n--- a/c.txt\n+++ b/c.txt\n@@ -1 +1 @@\n-c\n+d\n-- \n2.43.0\n\n'
    d = (MESSAGE % 1 + 'diff handling changed\nOnly in CI: the tests run twice\n---\n a.txt | 2 +-\n\n' + one
         + MESSAGE % 2 + 'Files a and b differ\n---\n c.txt | 2 +-\n\n' + two)
    assert [p.name for p in change(d).parts] == ['a.txt', 'c.txt']
    # planted: where the message's lines were read as diff, each would be refused
    with pytest.raises(DiffError, match='one side only'):
        change('Only in CI: the tests run twice\n' + one)
    with pytest.raises(DiffError, match='only that two files differ'):
        change(one + 'Files a and b differ\n')
