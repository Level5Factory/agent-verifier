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
    assert i.tree == frozenset({'x.txt', 'p.png'})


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
    ('--- a/f\n+++ b/f\n@@ -1 +99999999,2 @@\n+a\n+b\n', 'past'),
    ('--- /dev/null\n+++ /dev/null\n', 'neither before nor after'),
])
def test_a_diff_that_does_not_add_up_is_refused(d, says):
    with pytest.raises(DiffError) as e:
        parts(d)
    assert says in str(e.value)


def test_text_outside_a_hunk_is_no_part():
    assert parts('a commit message\nwith lines\n') == ((), ())
