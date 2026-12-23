"""A unified diff read into the parts of a change, each line at its own number."""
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
