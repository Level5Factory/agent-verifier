"""What the reader finds in a line for the shell, by hand and against what `bash` itself runs."""
import contextlib
import random
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent_verifier import shell


def show(line, plain=False):
    """Each command on a line of its own: a gap in <>, the variables before it, what it opens, what it takes, who starts it."""
    def word(w):
        return ("'%s'" % w if not w or re.search(r'\s', w) else str(w)) if w.literal else '<%s>' % w
    return ['%s%s%s%s%s' % (
        ''.join('%s=%s ' % (k, word(v)) for k, v in c.env), ' '.join(map(word, c.words)),
        ''.join(' %s %s' % (how, word(to)) for how, to in c.files),
        ' takes %s' % ' '.join(map(str, c.takes)) if c.takes else '', ' by %d' % c.by if c.by is not None else '')
        for c in shell.commands(line, plain)]


@pytest.mark.parametrize('line, found', [
    ('', []),
    ('  # rm x\n', []),
    ('ls -la', ['ls -la']),
    ('a; b & c && d || e\nf', ['a', 'b', 'c', 'd', 'e', 'f']),
    ('! a | b |& c', ['a', 'b takes 0', 'c takes 0 1']),
    # words
    ("echo 'a  b' \"c d\" e\\ f g\"h\"'i' ''", ["echo 'a  b' 'c d' 'e f' ghi ''"]),
    ('r\\\nm "a\\\nb" \\\n  c', ['rm ab c']),
    ("$'\\x72\\155' $'a\\tb' $'\\u00e9\\cA\\''", ["rm 'a\tb' \u00e9\x01'"]),
    ("a $'\\z\\777\\\\'", ['a \\z\xff\\']),
    ('$"rm" "\\$a \\" \\n"', ["rm '$a \" \\n'"]),
    ('a#b # c', ['a#b']),
    # gaps
    ('rm $HOME/x "${X:-y z}" $1 $? "$@"', ['rm <$HOME/x> <${X:-y z}> <$1> <$?> <$@>']),
    ("rm '$HOME' \\$X $ '*'", ["rm $HOME $X $ *"]),
    ('rm *.py a? [ab] {a,b} {1..3} ~ ~/x --to=~', ['rm <*.py> <a?> <[ab]> <{a,b}> <{1..3}> <~> <~/x> <--to=~>']),
    ('git show HEAD~1 HEAD^ a@{0} {} [', ['git show HEAD~1 HEAD^ a@{0} {} [']),
    ("a {b{c {d,e} {f'g,h',i {j\\\nk {l,m}", ["a {b{c <{d,e}> <{fg,h,i> {jk <{l,m}>"]),
    ('$X -rf /', ['<$X> -rf /']),
    ('echo $((1 + (2))) $[1+1]', ['echo <$((1 + (2)))> <$[1+1]>']),
    # variables and files
    ('A=1 B="c d" a E=2', ["A=1 B='c d' a E=2"]),
    ('A=1', ['A=1 ']),
    ('A=(1 $(b)) A[1]+=2 c', ['b', 'A=<(1 $(b))> A=2 c takes 0']),
    ('a[$(b)]=1', ['b', '<a[$(b)]=1> takes 0']),
    ('a >b 2>>c 2>&1 <d &>e >|f {g}>h', ['a > b 2>> c 2>& 1 < d &> e >| f {g}> h']),
    ('> /etc/passwd', [' > /etc/passwd']),
    ('a2>b', ['a2 > b']),
    # texts after the line
    ('a <<X; b\n$(c) $D "\nX\nd', ['a << <$(c) $D "\n> takes 2', 'b', 'c', 'd']),
    ("a <<'X'\n$(c)\nX", ['a << \'$(c)\n\'']),
    ('a <<-X | b\n\tc\n\tX\nd', ["a <<- 'c\n'", 'b takes 0', 'd']),
    ('a "$(b <<\'X\'\n) " c\nX\n)"', ["b << ') \" c\n'", 'a <$(b <<\'X\'\n) " c\nX\n)> takes 0']),
    # groups, loops and functions
    ('(a; b) | c', ['a', 'b', 'c takes 0 1']),
    ('a | { b; c; }', ['a', 'b takes 0', 'c takes 0']),
    ('((a++)); ((a); (b)); (($(c) ) )', ['a', 'b', 'c', '<$(c)> takes 2']),
    ('if a; then b; elif c; then d; else e; fi > f', ['a', 'b', 'c', 'd', 'e', ' > f']),
    ('if (a) then { b; } fi', ['a', 'b']),
    ('if a\n # c\n  then b\n  fi', ['a', 'b']),
    ('for x in $(a) b; do c "$x"; done; for ((;;)); do d; done; for y do e; done', ['a', 'c <$x> takes 0', 'd', 'e']),
    ('while a; do b; done < <(c)', ['a takes 2', 'b takes 2', 'c', ' < <<(c)> takes 2']),
    ('until a; do b; done & select x in y; do c; done', ['a', 'b', 'c']),
    ('case $x in a|"b c") d;; ( * ) e;& f) esac', ['d', 'e']),
    ('[[ -f $(a) && b =~ ^(c|d)$ ]] && e', ['a', 'e']),
    # tests, in which the brackets of a pattern hold what else would end a word or begin a comment
    ('[[ a =~ (#) ]]; b x\n: ]]', ['b x', ': ]]']),
    ('[[ a =~ a=(#) ]]; b\n[[ a =~ x|#y|(c d;)"(" ]] && [[ a == @(#|b (c) d;)* ]]; c # ]]', ['b', 'c']),
    ("[[ a =~ ($(b)')')|`c`x && ( a < b # ) ]]; d\n || ! -e <(e) ) ]]; f", ['b', 'c', 'e', 'f']),
    ('[[ !(a == b) || $x != ?(\\)|"$(c)" ")")+(y) ]]; d', ['c', 'd']),
    ("[[ ( a # ) ]]; b\n ) || a =~ ($'\\'') ]]; c", ['c']),
    ('f() { a; }; function g { b; }; function h() (c); f', ['a', 'b', 'c', 'f']),
    ('coproc a b; coproc X { c; }; time -p d', ['a b', 'c', 'd']),
    # commands in words
    ('a $((`b` + 1)) $[`c`]', ['b', 'c', 'a <$((`b` + 1))> <$[`c`]> takes 0 1']),
    ('a $(( $(b "(" \')\' \\") + "$(c "d")" ))', ["b ( ) \"", 'c d', 'a <$(( $(b "(" \')\' \\") + "$(c "d")" ))> takes 0 1']),
    ('a ${X:-<(b)} ${X:-\\}} c', ['b', 'a <${X:-<(b)}> <${X:-\\}}> c takes 0']),
    ('a "$(b "$(c)")" `d \\`e\\``', ['c', 'b <$(c)> takes 0', 'e', 'd <`e`> takes 2', 'a <$(b "$(c)")> <`d \\`e\\``> takes 0 1 2 3']),
    ("((a > '2'))", []),
    ('a "${X:-\'b c\'}" ${X#\'}\'} "${X:-"}"}"', ['a <${X:-\'b c\'}> <${X#\'}\'}> <${X:-"}"}>']),
    ('a ${X:-$(b)} ${X:-"`c`"} $(( $(d) ))', ['b', 'c', 'd', 'a <${X:-$(b)}> <${X:-"`c`"}> <$(( $(d) ))> takes 0 1 2']),
    ('a <(b) > >(c | d)', ['b', 'c takes 0 3', 'd takes 0 1 3', 'a <<(b)> > <>(c | d)> takes 0']),
    ('a | b $(c)', ['a', 'c takes 0', 'b <$(c)> takes 0 1']),
    ('a ${X:-\\"} $((1 + \\")) b', ['a <${X:-\\"}> <$((1 + \\"))> b']),
    ('a <<X $(b)\nc\nX\nd', ['b', "a <$(b)> << 'c\n' takes 0", 'd']),
    ('{ a; } >b 2>c; function d () (e); ! { f; }; g( ) { h; }', ['a', ' > b 2> c', 'e', 'f', 'h']),
    # lines that go on in the next one, which the shell puts together before it looks for words
    ('a "$\\\n(b c)" $\\\n{X}', ['b c', 'a <$(b c)> <${X}> takes 0']),
    ('i\\\nf a; the\\\nn b; fi &\\\n& X\\\n=1 c 2\\\n>\\\n>d', ['a', 'b', 'X=1 c 2>> d']),
    ('a "${X:-$\\\n(b)}" $(\\\n( 1 + $\\\n(c) )) `d e\\\nf`', ['b', 'c', 'd ef', 'a <${X:-$(b)}> <$(( 1 + $(c) ))> <`d ef`> takes 0 1 2']),
    ("a 'b\\\nc' $'d\\\ne' # f \\\ng h#\\\ni", ["a 'b\\\nc' 'd\\\ne'", 'g h#i']),
    ('a <<X\nb$\\\n(c)\\\\\nX\nd', ["a << <b$(c)\\\n> takes 1", 'c', 'd']),
    ("a <<X\n$(b 'c\\\nd')\nX\ne <<-'Y'\n\tf\\\n\tY\ng", ["a << <$(b 'cd')\n> takes 1", 'b cd', "e <<- 'f\\\n'", 'g']),
    # calculations that are none, and names of a coprocess
    ("((a '));' ; b x; c ';') ) #'", ['a ));', 'b x', 'c ;']),
    ("((a 'x)'); b)", ['a x)', 'b']),
    ('coproc X if a; then b; fi; coproc "Y" while c; do d; done; coproc Z [[ -n $(e) ]]', ['a', 'b', 'c', 'd', 'e']),
    ('coproc X (a); coproc for x in y; do b; done; coproc X c d; coproc X\ne', ['a', 'b', 'X c d', 'X', 'e']),
    ('time -- a; time -p -- b; time ! time -p c; time -- -p d; ! time -p -f %e e', ['a', 'b', 'c', 'time -- -p d', '-p d by 3', 'time -p -f %e e', 'e by 5']),
])
def test_commands(line, found):
    assert show(line) == found


@pytest.mark.parametrize('line, found', [
    ("sh -c 'a; b' _ x", ["sh -c 'a; b' _ x", 'a by 0', 'b by 0']),
    ('bash -euo pipefail -lc "a $X \'$Y\'"', ["bash -euo pipefail -lc <a $X '$Y'>", 'a <$X> <$Y> by 0']),
    ('bash -c "$(a)"', ['a', 'bash -c <$(a)> takes 0', '<$(a)> takes 0 by 1']),
    ('a | /bin/sh -s b', ['a', '/bin/sh -s b takes 0']),
    ('bash x.sh a; sh --norc -x; sh -c', ['bash x.sh a', 'sh --norc -x', 'sh -c']),
    ('bash <<X\na $B\nX', ['bash << <a $B\n>', 'a <$B> by 0']),
    ("{ a; bash; } <<< 'b c'", ['a', 'bash', " <<< 'b c'", 'b c by 1']),
    ("sudo -u x sh -s <<'X'\na\nX", ["sudo -u x sh -s << 'a\n'", "sh -s << 'a\n' by 0", 'a by 1']),
    ("eval a 'b; c'; trap 'd' EXIT; trap - EXIT", ["eval a 'b; c'", 'a b by 0', 'c by 0', 'trap d EXIT', 'd by 3', 'trap - EXIT']),
    ('A=1 env -i -u X B=2 nice -n5 a -b', ['A=1 env -i -u X B=2 nice -n5 a -b', 'B=2 nice -n5 a -b by 0', 'a -b by 1']),
    ("env - =1 a; env -S ' B=1 a b ' c; sudo -n", ['env - =1 a', '=1 a by 0', "env -S ' B=1 a b ' c", 'B=1 a b c by 2', 'sudo -n']),
    ("env -S 'a b' -S c; env -iS 'A=1 b' -u x", ["env -S 'a b' -S c", 'a b -S c by 0', "env -iS 'A=1 b' -u x", 'A=1 b -u x by 2']),
    ('sudo -n --user=x -g y A=1 -- a', ['sudo -n --user=x -g y A=1 -- a', 'A=1 a by 0']),
    ('sudo A=1 -u x B=2 a -b; sudo /c=1 -u x; doas -u x A=1 b', ['sudo A=1 -u x B=2 a -b', 'A=1 B=2 a -b by 0', 'sudo /c=1 -u x', '/c=1 -u x by 2',
                                                                 'doas -u x A=1 b', 'A=1 b by 4']),
    ('a | sudo -s; sudo -l a; sudo -e x', ['a', 'sudo -s takes 0', 'sh takes 0 by 1', 'sudo -l a', 'sudo -e x']),
    ("su - x -c 'a'; su x", ['su - x -c a', 'sh -c a by 0', 'a by 1', 'su x', 'sh by 3']),
    ("runuser -u x -- a -c; runuser x -c b", ['runuser -u x -- a -c', 'a -c by 0', 'runuser x -c b', 'sh -c b by 2', 'b by 3']),
    ('runuser -pu x -- a -c; runuser b -u x a; runuser -- x b', ['runuser -pu x -- a -c', 'a -c by 0', 'runuser b -u x a', 'b a by 2', 'runuser -- x b', 'sh b by 4']),
    ('su -fs /bin/a - x b; su x -c a --shell=/bin/bash y', ['su -fs /bin/a - x b', '/bin/a -f b by 0', 'su x -c a --shell=/bin/bash y', '/bin/bash -c a y by 2', 'a by 3']),
    ('su --command a -s "$X" x -c b --session-command c', ['su --command a -s <$X> x -c b --session-command c', 'sh -c c by 0', 'c by 1']),
    ('su -c a --command b x -c d', ['su -c a --command b x -c d', 'sh -c d by 0', 'd by 1']),
    ('timeout -k 5 --sig KILL 10 a -k', ['timeout -k 5 --sig KILL 10 a -k', 'a -k by 0']),
    ('a | xargs -0 -I{} -P 4 b {}', ['a', 'xargs -0 -I{} -P 4 b {} takes 0', 'b <{}> takes 0 by 1']),
    ("find . -exec a {} \\; -execdir sh -c 'b \"$1\"' _ {} +",
     ["find . -exec a {} ; -execdir sh -c 'b \"$1\"' _ {} +", 'a <{}> by 0', "sh -c 'b \"$1\"' _ <{}> by 0", 'b <$1> by 2']),
    ("watch -n 1 'a; b'; nohup setsid -f a; exec -a x a; command -v a; command a",
     ["watch -n 1 'a; b'", "sh -c 'a; b' by 0", 'a by 1', 'b by 1', 'nohup setsid -f a', 'setsid -f a by 4', 'a by 5',
      'exec -a x a', 'a by 7', 'command -v a', 'command a', 'a by 10']),
    ("sh -c 'a' | b", ['sh -c a', 'a by 0', 'b takes 0 1']),
    ('bash --rcfile x -c a; bash -- -c; bash - <<X\na\nX', ['bash --rcfile x -c a', 'a by 0', 'bash -- -c', "bash - << 'a\n'", 'a by 3']),
    ("env --split-string='a b'; su --command a x; nohup; chroot /x", ["env '--split-string=a b'", 'a b by 0', 'su --command a x', 'sh -c a by 2', 'a by 3',
                                                                      'nohup', 'chroot /x', 'sh by 6']),
    ('busybox sh -c a', ['busybox sh -c a', 'sh -c a by 0', 'a by 1']),
    ('bash +c a; bash -oOc errexit extglob b; mksh -oerrexit -c c', ['bash +c a', 'a by 0', 'bash -oOc errexit extglob b', 'b by 2', 'mksh -oerrexit -c c', 'c by 4']),
    ('bash $X -c a; bash "$X" b c; bash "$X" --check -n; bash -- $X -c a', ['bash <$X> -c a', 'a by 0', 'bash <$X> b c', 'bash <$X> --check -n', 'bash -- <$X> -c a']),
    ('bash -e $X$Y-c a; sh $X/-c a; sh "$X" -7 a; bash - $X -c a; sh + b', ['bash -e <$X$Y-c> a', 'a by 0', 'sh <$X/-c> a', 'sh <$X> -7 a', 'bash - <$X> -c a', 'sh + b']),
    ('jobs -x a b; jobs -l %1; \\time -f %e a; \\time B=1 b', ['jobs -x a b', 'a b by 0', 'jobs -l %1', 'time -f %e a', 'a by 3', 'time B=1 b', 'B=1 b by 5']),
    ("alias a; printf '%s' '-v' 'x' \"a[1]\"; printf 'a[$(b)]'", ['alias a', 'printf %s -v x a[1]', 'printf a[$(b)]']),
    ("source /dev/stdin <<< 'a b'; . /dev/fd/3 3<<X\nc\nX", ["source /dev/stdin <<< 'a b'", 'a b by 0', ". /dev/fd/3 3<< 'c\n'", 'c by 2']),
    ("source x <<< 'a b'; bash /dev/fd/0 <<< c", ["source x <<< 'a b'", 'bash /dev/fd/0 <<< c', 'c by 1']),
    # texts that some commands of the shell may read once more, but have nothing to run in them
    ("let a[1]+=1 'b = 2'; local x='see `y`' \"z=($(a))\"; [ -v a[1] ]; [ 'x[$(b)]' = y ]; grep -v 'x[$(b)]'; printf '(`a`)'; compgen -W 'a b' -c x",
     ['let <a[1]+=1> \'b = 2\'', 'a', "local 'x=see `y`' <z=($(a))> takes 1", '[ -v <a[1]> ]', '[ x[$(b)] = y ]', 'grep -v x[$(b)]', 'printf (`a`)', "compgen -W 'a b' -c x"]),
    ("a ${b:-'$(c)'} ${b['d']} ${b#'$(e)'} \"${b:1}\"", ["a <${b:-'$(c)'}> <${b['d']}> <${b#'$(e)'}> <${b:1}>"]),
    # what find and xargs put into the words of a command
    ('find . -exec {} \\; -exec sh -c "a {}x" + \\; -ok b -exec ";"',
     ["find . -exec {} ; -exec sh -c 'a {}x' + ; -ok b -exec ;", '<{}> by 0', 'sh -c <a {}x> + by 0', 'a <{}x> by 2', 'b -exec by 0']),
    ('xargs -I X sh -c "X {}"; xargs -J % a % %b', ['xargs -I X sh -c \'X {}\'', 'sh -c <X {}> by 0', '<X> {} by 1', 'xargs -J % a % %b', 'a <%> <%b> by 3']),
    ('xargs -i a {}; xargs -tiX a X {}; xargs --replace a {}; xargs --replace=X a X {}; xargs a {}',
     ['xargs -i a {}', 'a <{}> by 0', 'xargs -tiX a X {}', 'a <X> {} by 2', 'xargs --replace a {}', 'a <{}> by 4', 'xargs --replace=X a X {}',
      'a <X> {} by 6', 'xargs a {}', 'a {} by 8']),
])
def test_what_a_command_starts(line, found):
    assert show(line) == found


@pytest.mark.parametrize('line, why', [
    ("a\nb 'c", "line 2: a ' has no end"), ('a "b', 'a " has no end'), ('a `b', 'a ` has no end'), ("$'a", "a ' has no end"),
    ('a $(b', ') is missing'), ('a ${b', 'a bracket or a quote has no end'), ('(a', ') is missing'), ('a)', "')' is not expected"),
    ('a &&', 'a command is missing'), ('a | | b', 'a command is missing'), ('a ;; b', 'a command is missing'), ('a >', 'the end is not expected'),
    ('(a) b', "'b' is not expected"), ('if a; then b', 'elif or else or fi is missing'), ('for x in a; b; done', 'do or { is missing'),
    ('case x in a b) c;; esac', "')' is missing"), ('f( a', "')' is missing"), ('a $((b); c)', '$(( begins a calculation'), ("a $((b '\"' ))", "a calculation with a ' that not every shell reads"),
    ("((a '$(b)'))", "a calculation with a ' that not every shell reads"), ("((a ')' + 1))", "a calculation with a ' that not every shell reads"), ('((a "))', 'a " has no end'), ('a (b)', "')' is missing"), ('a <<', 'the word that ends the text is missing'),
    ("a <<$'X'\nb\nX", 'not the same for every shell'), ('a <<X', 'the text up to X is missing'), ('a $(b <<X)\nX', 'the text up to X is missing'),
    ('a <<X\nb\nX ', 'the text up to X has no end'), ('a "${X#\'"\'}"', 'not every shell reads in the same way'),
    ('${ a; }', '${ with a command is not known here'), ('a \0', 'a character that no command has'), ("a $'\\0'", 'a character that no command has'),
    ('a \U000F0000', 'a character that no command has'), ("a $'\\U000F0000'", 'a character that no command has'),
    ('sudo --new a', 'sudo: the option --new is not known here'), ('env -y a', 'env: the option -y is not known here'),
    ('a $(( (b) | $(case x in x) c;; esac) ))', '$(( begins a calculation'), ("a $(( (b) + $(c <<X\nit's\nX\n) ))", '$(( begins a calculation'),
    ('bash $X -c --new a', 'bash: the option --new is not known here'), ('sh $X -c -7 a', 'sh: the option -7 is not known here'), ('zsh $X -y -c a', 'zsh: the option -y is not known here'),
    ('nohup -$X a', 'nohup: the option -$X is not known here'), ('sudo --log a', 'sudo: the option --log is not known here'),
    ('bash --new', 'bash: the option --new is not known here'), ('bash -$X', 'bash: the option -$X is not known here'),
    ("sh -c '('", 'in the script of sh, line 1: ) is missing'), ('a ' + '$(' * 5000, 'nested too deep'),
    ('a <<X\nX\\\n\nb\nX', 'line 2: the text up to X does not end in the same place'), ('a <<XY\nX\\\nY\nb\nXY', 'does not end in the same place'),
    ("a <<'X\nY'\nX\nY", 'not the same for every shell'), ("a <<'X'Y\\\nZ\nb\nXY\nZ\nXYZ", 'not the same for every shell'),
    ("env -S 'a\\_b'", 'env: what a \\ or a $ stands for in -S'), ("env -S 'a ${X}'", 'env: what a \\ or a $ stands for in -S'),
    ("let 'a[$(b)]=1'", 'let may run a command that stands in a text'), ("declare -a 'a=(`b`)'", 'declare may run'), ('unset a[\\`b\\`]', 'unset may run'),
    ("[ -v 'a[$(b)]' ]", '[ may run'), ("[[ 'a[$(b)]' -eq 1 ]]", '[[ may run'), ("echo {a['$(b)']}>c", 'a redirection may run'),
    ("compgen -W '$(a)'", 'compgen may run'), ('mapfile -tC a b', 'mapfile may run'), ("a ${b['$(c)']}", 'not every shell reads in the same way'),
    ("a ${b:1:'c[$(d)]'}", 'not every shell reads in the same way'),
    ('xargs -I $X a b', 'where xargs puts its input is only known when it runs'), ('a \\\n b "c\\\n\n', 'line 4: a " has no end'),
    ('a | ' * 500 + 'b', 'too many commands that hand something on'), ('{ ' + 'bash; ' * 300 + '}' + ' <<< a' * 100, 'too much to read'),
    ('[[ a', 'the end is not expected'), ('[[ a =~ (b ]]', 'a bracket or a quote has no end'), ('[[ a =~ \t#b ]]\n x ]]', 'a # that not every shell reads'),
    ('[[ a =~ (<(b)) ]]', 'brackets in a pattern that not every shell reads'), ('[[ !(a # b) ]]', 'brackets in a pattern that not every shell reads'),
    ("[[ 1 -eq 2*('a[$(b)]') ]]", '[[ may run'), ('[[ 1 -eq 2*(a\\\n[\\$(b)]) ]]', '[[ may run'),
    ("a=(['$(b)']=1)", 'a list may run'), ("a['$(b)']=1", 'may run a command that stands in a text'),
    ("printf '-va[$(b)]' 1", 'printf may run'), ("printf -v 'a[$(b)]' 1", 'printf may run'), ('alias a=b', 'alias: which command a name stands for'),
    ('mksh -T x -c a', 'mksh: the option -T is not known here'), ('zsh -O x a', 'zsh: the option -O is not known here'),
])
def test_what_cannot_be_read_is_refused(line, why):
    with pytest.raises(shell.ShellError) as e:
        shell.commands(line)
    assert why in str(e.value)


def test_a_plain_shell_reads_some_things_in_another_way():
    assert show("$'rm' $\"a\"", plain=True) == ["<$'rm'> <$a>"]
    assert show('((a b)); [[ -n x || c ]]', plain=True) == ['a b', '[[ -n x', 'c ]]']
    assert show('((1 + (2)))', plain=True) == []
    assert show("(((bash) + 1)) <<< 'a b'", plain=True) == [" <<< 'a b'"]
    assert show("dash -c \"\\$'rm'\"; bash -c \"\\$'rm'\"") == ["dash -c $'rm'", "<$'rm'> by 0", "bash -c $'rm'", 'rm by 2']
    assert show('a &>b', plain=True) == ['a &> b']
    assert show('time -f %e a; time -p b | time A=1 c', plain=True) == ['time -f %e a', 'a by 0', 'time -p b', 'b by 2', 'time A=1 c takes 2 3', 'A=1 c takes 2 3 by 4']
    assert show('time (a); time -p -- if b; then c; fi; time ! time -o x d', plain=True) == ['a', 'b', 'c', 'time -o x d', 'd by 3']
    assert show("a <<X\n$(b 'c d') e\\\nf\nX", plain=True) == ["a << <$(b 'c d') ef\n> takes 1", 'b \'c d\'']
    with pytest.raises(shell.ShellError, match='a line in the text up to X that not every shell joins'):
        shell.commands("a <<X\n$(b 'c\\\nd')\nX", plain=True)
    with pytest.raises(shell.ShellError, match='what follows &> is a command of its own for some shells'):
        shell.commands("sh -c 'a &>b rm c'")
    for line, why in [('((env -y rm))', 'the option -y is not known here'), ("((eval \"'\"))", 'in the script of eval'), ("a $'\\''", 'not every shell'),
                      ('[[ a =~ b|#c ]]; d', 'a # that not every shell')]:
        with pytest.raises(shell.ShellError, match=why):
            shell.commands(line, plain=True)


def test_a_line_with_too_many_commands_is_refused(monkeypatch):
    monkeypatch.setattr(shell, 'MOST', 50)
    line = "{ bash; bash; bash; } <<< '" + 'a;' * 15 + "'"              # which is 1 + 3 + 3 * 15 commands
    assert len(shell.commands(line)) == 49
    assert len(shell.commands(line + '; b')) == 50
    with pytest.raises(shell.ShellError, match='too many commands$'):
        shell.commands(line + '; b; c')


def test_the_name_of_a_command():
    names = [c.name for c in shell.commands('/usr/bin/rm x; "r"m y; $X/rm z; >f')]
    assert names == ['rm', 'rm', '', '']


def test_a_long_line_does_not_take_long():
    start = time.perf_counter()
    shell.commands("a 'b c' \"$d\" | " * 300 + "e <<'X'\n" + 'some text, "and" $more\n' * 20000 + 'X\n')
    for text in ('$((' * 60, '((' * 60 + ' ' + '))' * 60, '(( $( ' * 40 + '1' + ') ) )' * 40, 'a\\\n' * 20000, "'a'\\\n" * 5000,
                 'find -exec ' * 100, 'bash <<<a\n' * 1000, '{ ' + 'a; ' * 900 + '} | { ' + 'b; ' * 900 + '}', 'a ' + '{b' * 40000, 'sudo ' + 'A=1 ' * 60000 + 'a',
                 '[[ x =~ ' + '(' * 9000 + ')' * 9000 + ' ]]'):
        for plain in (False, True):
            with contextlib.suppress(shell.ShellError):
                shell.commands(text, plain)
    assert time.perf_counter() - start < 3


# Against bash: invented commands that only write down how they were called

TOOLS = 'bash env find nice nohup sh timeout xargs'.split()
WORDS = ['a', 'b1', '-x', 'x=y', "'q r'", "'$(c3 no)'", '"d q"', '"a\\"b"', '\\ ', '\\$', '"$V"', '$V', '${V}', '"${U:-z}"', "$'t\\tx'", 'a#b',
         '{}', '"$((1+(2)))"', '`c2 bq`', '<(c1 p)', '$(%s)', '"$(%s)"']
FILES = ['>f', '2>&1', '>>f', '</dev/null', '&>f', '<<<"h $(c0 hs)"', '> >(c3 out)']
STARTS = ['env B=1', 'env -u X nice', 'nice -n 5', 'timeout 5', 'command', 'eval', 'nohup', 'time -p --', 'coproc',
          'echo c3 | xargs -I c3', 'echo c1 {} | xargs -IX sh -c "X; c2 X" ;']
GROUPS = ['{ %s; }', '(%s)', 'if %s; then %s; else %s; fi', 'for i in a "$V"; do %s; done', 'case b in (a|b) %s;; *) %s;; esac', 'NAME() { %s; }; NAME',
          '((%s) )', "((%s '));' ; %s) )", '((1 + $(%s)))', 'coproc NAME if %s; then %s; fi', 'coproc NAME { %s; }',
          '[[ "$V" =~ (#|$(%s))|(v w;) ]]; %s\n: ) ]]', '[[ $(%s) != @(#|x y)* || ! -e x ]] && %s',
          'find . -prune -exec c0 a{} {} \\;', "find . -prune -exec sh -c 'c1 {}' \\;", 'bash <<NAME\n%s\nNAME\n:', "bash <<'NAME'\n%s\nNAME\n:", 'c0 <<NAME | c1\nit\'s $(%s) "\nNAME\n:']


class Scripts:
    def __init__(self, seed):
        self.random, self.functions = random.Random(seed), 0

    def fill(self, text, depth):
        self.functions += 1                             # each has a name of its own, so that none can call itself for ever
        return re.sub('%s', lambda _: self.list(depth + 1), text.replace('NAME', 'f%d' % self.functions))

    def simple(self, depth):
        pick = self.random.choice
        words = [pick(['c0', 'c1', 'c2', 'c3'])] + [
            ''.join(self.fill(pick(WORDS[:-2] if depth > 2 else WORDS), depth) for _ in range(pick([1, 1, 2]))) for _ in range(pick([0, 1, 2, 3]))]
        if self.random.random() < 0.3:
            words.insert(self.random.randrange(len(words) + 1), pick(FILES))
        if self.random.random() < 0.3:
            words.insert(0, pick(STARTS) if '<(' not in ' '.join(words) else 'A=1')
        return ' '.join(words)

    def list(self, depth=0):
        out = [self.fill(self.random.choice(GROUPS), depth) if depth < 3 and self.random.random() < 0.4 else self.simple(depth)
               for _ in range(self.random.choice([1, 1, 2, 3]))]
        return ''.join(x + self.random.choice(['; ', ' | ', ' && ', ' || ', '\n', ' |\n', ' & ', ' # c\n']) for x in out[:-1]) + out[-1]

    def script(self):
        """A list of commands, in which some lines go on in the next one."""
        text = self.list()
        for _ in range(self.random.choice([0, 0, 1, 3])):
            at = self.random.randrange(len(text) + 1)
            text = text[:at] + '\\\n' + text[at:]
        return text


def fits(call, command):
    """Whether a command that was found stands for one that ran. A gap may be any words."""
    if not command.words:
        return False
    pattern = ''.join('(?:\0.*)?' if not w.literal else '\0' + re.escape(w) for w in command.words)
    return bool(re.fullmatch(pattern, ''.join('\0' + w for w in call), re.S))


@pytest.mark.skipif(not all(map(shutil.which, TOOLS)), reason='needs bash')
def test_nothing_that_bash_runs_is_missed(tmp_path):
    programs = tmp_path / 'programs'
    programs.mkdir()
    for name in ('c0', 'c1', 'c2', 'c3'):
        (programs / name).write_text('#!/bin/sh\nprintf \'%s\\0\' "${0##*/}" "$@" "@@END" >> "$LOG"\n')
        (programs / name).chmod(0o755)
    for name in TOOLS:
        (programs / name).symlink_to(shutil.which(name))

    def run(seed):
        script, home, log = Scripts(seed).script(), tmp_path / str(seed), tmp_path / ('%d.log' % seed)
        home.mkdir()
        done = subprocess.run([programs / 'bash', '-c', script + '\nwait'], cwd=home, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                              env={'PATH': str(programs), 'LOG': str(log), 'HOME': str(home), 'V': 'v w'})
        calls = log.read_text().split('@@END\0')[:-1] if log.exists() else []
        return script, [c.split('\0')[:-1] for c in calls], b'yntax error' in done.stderr or b'unexpected EOF' in done.stderr

    ran = refused = 0
    with ThreadPoolExecutor(4) as several:
        for script, calls, broken in several.map(run, range(300)):
            try:
                found = shell.commands(script)
            except shell.ShellError:
                refused += not broken
                continue
            ran += len(calls)
            assert [c for c in calls if not any(fits(c, x) for x in found)] == [], script
    assert ran > 700 and refused < 30
