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
    ("$'\\x72\\155' $'a\\tb' $'\\u00e9\\''", ["rm 'a\tb' \u00e9'"]),
    ("a $'\\z\\777\\\\' $'\\xc3\\251'", ['a \\z\udcff\\ \u00e9']),
    ('$"rm" "\\$a \\" \\n"', ["rm '$a \" \\n'"]),
    ('a#b # c', ['a#b']),
    # gaps
    ('rm $HOME/x "${X:-y z}" $1 $? "$@"', ['rm <$HOME/x> <${X:-y z}> <$1> <$?> <$@>']),
    ("rm '$HOME' \\$X $ '*'", ["rm $HOME $X $ *"]),
    ('rm *.py a? [ab] {a,b} {1..3} ~ ~/x --to=~', ['rm <*.py> <a?> <[ab]> <{a,b}> <{1..3}> <~> <~/x> <--to=~>']),
    ('git show HEAD~1 HEAD^ a@{0} {} [', ['git show HEAD~1 HEAD^ a@{0} {} [']),
    ("a {b{c {d,e} {f'g,h',i {j\\\nk {l,m}", ["a {b{c <{d,e}> {fg,h,i {jk <{l,m}>"]),
    ("a {''\\\n {b,c} {\\\n{d,e}", ['a { <{b,c}> <{{d,e}>']),
    ('$X -rf /', ['<$X> -rf /']),
    ('echo $((1 + (2))) $[1+1]', ['echo <$((1 + (2)))> <$[1+1]>']),
    # variables and files
    ('A=1 B="c d" a E=2', ["A=1 B='c d' a E=2"]),
    ('A=1', ['A=1 ']),
    ('A=(1 $(b)) A[1]+=2 c', ['b', 'A=<(1 $(b))> A=2 c takes 0']),
    ('a[$(b)]=1 c', ['b', 'a=1 c takes 0']),
    # brackets of a variable, which `bash` reads up to the one that closes them, whatever stands between
    ('x[1<<2]=1\nb\n2]=1', ['x=1 ', 'b', '2]=1']),
    ('A=1 a[b[1] # ;]+=2 c; a["$(d \')\')" ]=(e) f', ['A=1 a=2 c', 'd )', 'a=<(e)> f takes 1']),
    ('if a[ 1 ]=1; then a[1]b c; fi; f[1 2]() { d; }; a[1]=', ['a=1 ', '<a[1]b> c', 'd', "a='' "]),
    ('a=([1 # ]=b [$(c)]=d [e]) f; a $[x[1] + (2]; g', ['c', 'a=<([1 # ]=b [$(c)]=d [e])> f takes 0', 'a <$[x[1] + (2]>', 'g']),
    ('[[ a[1 -lt 2 && ( ! b[$(c)] -eq 1 ) ]]', ['c']),
    ('a >b 2>>c 2>&1 <d &>e >|f {g}>h', ['a > b 2>> c 2>& 1 < d &> e >| f {g}> h']),
    ('> /etc/passwd', [' > /etc/passwd']),
    ('a2>b 3>&- <& 4-', ['a2 > b 3>& - <& 4-']),
    # texts after the line
    ('a <<X; b\n$(c) $D "\nX\nd', ['a << <$(c) $D "\n> takes 2', 'b', 'c', 'd']),
    ("a <<'X'\n$(c)\nX", ['a << \'$(c)\n\'']),
    ("a $(b); c <<'X'\nX )\nX", ['b', 'a <$(b)> takes 0', "c << 'X )\n'"]),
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
    # what goes through a coprocess, through `exec`, and through what a command writes to
    ('coproc a b; coproc X { c; }; time -p d <&9', ['a b takes 1 2', 'c takes 0 2', 'd <& 9 takes 0 1']),
    ('a | tee >(b) | c; d "$(e 2> >(f))"', ['a', 'b takes 0 2', 'tee <>(b)> takes 0', 'c takes 0 1 2', 'f takes 5', 'e 2> <>(f)>', 'd <$(e 2> >(f))> takes 4 5']),
    ('a; f() { b; }; exec > >(c); d', ['a', 'b', 'c takes 1 3 4', 'exec > <>(c)>', 'd']),
    ('exec < <(a); b; exec >"$(c)"; d', ['a', 'exec < <<(a)> takes 0', 'b takes 0', 'c takes 0', 'exec > <$(c)> takes 0 3', 'd takes 0']),
    (': {x}< <(a) 3> >(b); c <&$x; d', ['a', 'b takes 0 2 3 4', ': {x}< <<(a)> 3> <>(b)> takes 0', 'c <& <$x> takes 0', 'd']),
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
    ('a <<"\'"\n\n\'', ["a << '\n'"]),
    ('a <<X\nb$\\\n(c)\\\\\nX\nd', ["a << <b$(c)\\\n> takes 1", 'c', 'd']),
    ("a <<X\n$(b 'c\\\nd')\nX\ne <<-'Y'\n\tf\\\n\tY\ng", ["a << <$(b 'cd')\n> takes 1", 'b cd', "e <<- 'f\\\n'", 'g']),
    # calculations that are none, and names of a coprocess
    ("((a '));' ; b x; c ';') ) #'", ['a ));', 'b x', 'c ;']),
    ("((a 'x)'); b)", ['a x)', 'b']),
    ('$(coproc X if a; then b; fi); $(coproc Y while c; do d; done); coproc Z [[ -n $(e) ]]', ['a takes 1 2 3 4 5 6', 'b takes 0 2 3 4 5 6', '<$(coproc X if a; then b; fi)> takes 0 1 3 4 5 6',
                                                                                         'c takes 4 5 6', 'd takes 3 5 6', '<$(coproc Y while c; do d; done)> takes 3 4 6', 'e']),
    ('coproc X (a); coproc for x in y; do b; done; coproc X c d; coproc X\ne', ['a takes 1 2 3 4', 'b takes 2 3 4', 'X c d takes 3 4', 'X takes 4', 'e']),
    ('time -- a; time -p -- b; time ! time -p c; ! time -p -f %e e', ['a', 'b', 'c', 'time -p -f %e e', 'e by 3']),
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
    ('su --command a -s "$X" x -c b --session-command c', ['su --command a -s <$X> x -c b --session-command c', '<$X> by 0', 'sh -c c by 0', 'c by 2']),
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
                                                                      'nohup', 'chroot /x', 'sh -i by 6']),
    ('busybox sh -c a', ['busybox sh -c a', 'sh -c a by 0', 'a by 1']),
    ('bash +c a; bash -x + -c d; bash -oOc errexit extglob b; mksh -oerrexit -c c', ['bash +c a', 'a by 0', 'bash -x + -c d', 'd by 2', 'bash -oOc errexit extglob b', 'b by 4', 'mksh -oerrexit -c c', 'c by 6']),
    ('bash $X -c a; bash "$X" b c; bash "$X" --check -n; bash -- $X -c a', ['bash <$X> -c a', 'a by 0', 'bash <$X> b c', 'bash <$X> --check -n', 'bash -- <$X> -c a']),
    ('bash -e $X$Y-c a; sh $X/-c a; sh "$X" -7 a; bash - $X -c a; sh + b', ['bash -e <$X$Y-c> a', 'a by 0', 'sh <$X/-c> a', 'sh <$X> -7 a', 'bash - <$X> -c a', 'sh + b']),
    ('jobs -x a b; jobs -l %1; \\time -f %e a; \\time B=1 b', ['jobs -x a b', 'a b by 0', 'jobs -l %1', 'time -f %e a', 'a by 3', 'time B=1 b', 'B=1 b by 5']),
    ("alias a; printf '%s' '-v' 'x' \"a[1]\"; printf 'a[$(b)]'", ['alias a', 'printf %s -v x a[1]', 'printf a[$(b)]']),
    ("source /dev/stdin <<< 'a b'; . /dev/fd/3 3<<X\nc\nX", ["source /dev/stdin <<< 'a b'", 'a b by 0', ". /dev/fd/3 3<< 'c\n'", 'c by 2']),
    ("source x <<< 'a b'; bash /dev/fd/0 <<< c", ["source x <<< 'a b'", 'bash /dev/fd/0 <<< c', 'c by 1']),
    # texts that some commands of the shell may read once more, but have nothing to run in them
    ("let a[1]+=1 'b = 2'; local x='see `y`' \"z=($(a))\"; [ -v a[1] ]; [ 'x[$(b)]' = y ]; grep -v 'x[$(b)]'; export 'x[$(b)]'; printf '(`a`)'; compgen -W 'a b' -c x",
     ['let <a[1]+=1> \'b = 2\'', 'a', "local 'x=see `y`' <z=($(a))> takes 1", '[ -v <a[1]> ]', '[ x[$(b)] = y ]', 'grep -v x[$(b)]', 'export x[$(b)]', 'printf (`a`)', "compgen -W 'a b' -c x"]),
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
    ('case x in a b) c;; esac', "')' is missing"), ('f( a', "')' is missing"), ('a $((b); c)', '$(( begins a calculation'), ("a $((b '\"' ))", "a calculation that not every shell reads"),
    ("((a '$(b)'))", "a calculation that not every shell reads"), ("((a ')' + 1))", "a calculation that not every shell reads"), ('((a "))', 'a " has no end'), ('a (b)', "')' is missing"), ('a <<', 'the word that ends the text is missing'),
    ("a <<$'X'\nb\nX", 'not the same for every shell'), ('a <<X', 'the text up to X is missing'), ('a $(b <<X)\nX', 'the text up to X is missing'),
    ('a <<X\nb\nX ', 'the text up to X has no end'), ('a "${X/\'"\'/\'"\'}"', 'not every shell reads in the same way'),
    ('${ a; }', 'a ${ that not every shell reads'), ('a \0', 'a character that no command has'), ("a $'\\0'", 'a character that no command has'),
    ('a \U000F2000', 'a character that no command has'), ("a $'\\U000FFFFD'", 'a character that no command has'), ("a $'\\U7fffffff'", 'a character that no command has'),
    ('sudo --new a', 'sudo: the option --new is not known here'), ('env -y a', 'env: the option -y is not known here'),
    ('a $(( (b) | $(case x in x) c;; esac) ))', '$(( begins a calculation'), ("a $(( (b) + $(c <<X\nit's\nX\n) ))", '$(( begins a calculation'),
    ('bash $X -c --new a', 'bash: the option --new is not known here'), ('sh $X -c -7 a', 'sh: the option -7 is not known here'), ('zsh $X -y -c a', 'zsh: the option -y is not known here'),
    ('nohup -$X a', 'nohup: the option -$X is not known here'), ('sudo --log a', 'sudo: the option --log is not known here'),
    ('bash --new', 'bash: the option --new is not known here'), ('bash -$X', 'bash: the option -$X is not known here'),
    ("sh -c '('", 'in the script of sh, line 1: ) is missing'), ('a ' + '$(' * 5000, 'nested too deep'),
    ('a <<X\nX\\\n\nb\nX', 'line 2: the text up to X does not end in the same place'), ('a <<XY\nX\\\nY\nb\nXY', 'does not end in the same place'),
    ("a <<'X\nY'\nX\nY", 'not the same for every shell'), ("a <<'X'Y\\\nZ\nb\nXY\nZ\nXYZ", 'not the same for every shell'),
    ("env -S 'a\\_b'", 'env: what the signs in -S stand for'), ("env -S 'a ${X}'", 'env: what the signs in -S stand for'),
    ("let 'a[$(b)]=1'", 'let may run a command that stands in a text'), ("declare -a 'a=(`b`)'", 'declare may run'), ('unset a[\\`b\\`]', 'unset may run'),
    ("[ -v 'a[$(b)]' ]", '[ may run'), ("[[ 'a[$(b)]' -eq 1 ]]", '[[ may run'), ("echo {a['$(b)']}>c", 'a redirection may run'),
    ("compgen -W '$(a)'", 'compgen may run'), ('mapfile -tC a b', 'mapfile may run'), ("a ${b['$(c)']}", 'not every shell reads in the same way'),
    ("a ${b:1:'c[$(d)]'}", 'not every shell reads in the same way'),
    ('xargs -I $X a b', 'where xargs puts its input is only known when it runs'), ('a \\\n b "c\\\n\n', 'line 4: a " has no end'),
    ('a | ' * 1500 + 'b', 'too many commands that hand something on'), ('{ ' + 'bash; ' * 300 + '}' + ' <<< a' * 100, 'too much to read'),
    ('[[ a', 'the end is not expected'), ('[[ a =~ (b ]]', 'a bracket or a quote has no end'), ('[[ a =~ \t#b ]]\n x ]]', 'a # that not every shell reads'),
    ('[[ a =~ (<(b)) ]]', 'brackets in a pattern that not every shell reads'), ('[[ !(a # b) ]]', 'brackets in a pattern that not every shell reads'),
    ("[[ 1 -eq 2*('a[$(b)]') ]]", '[[ may run'), ('[[ 1 -eq 2*(a\\\n[\\$(b)]) ]]', '[[ may run'),
    ("a=('[$(b)]=1')", 'a list may run'), *((x, 'a calculation that not every shell reads') for x in (
        "a=(['$(b)']=1)", "a['$(b)']=1", "a[ '$(b)' ]=1", "a $[x[0]+'$(b)']", 'a=(["\\$(b)"]=1)', 'a[\\`b\\`]=1', 'a[$(b ])]=1', 'a=([1<(b)]=1)', '((1>(b)))', "((a[$'$(b)']))",
        '>a b[1 2]=3', '[[ a && b[1 2] -eq 1 ]]', '[[ ! b[1<2] ]]', "a[']']=1")),
    ('((${a:-)} + 1))', 'brackets that not every shell reads'), ('a[1', 'a bracket or a quote has no end'), ('\\time a[1]=b c', 'time: whether a[1]=b sets a variable'),
    ('a "${b#<(c)}"', 'a <( that not every shell reads'), ("a ${?:'$(b)'}", 'a calculation that not every shell reads'), ("a ${b[${c:-'$(d)'}]}", "a ' that not every shell reads"),
    ("a ${b[$'$(c)']}", 'a calculation that not every shell reads'), ("a ${b#$'$(c)'}", "a ' that not every shell reads"),
    # what bash reads twice, or as two words
    ("a >&'$(b)'", 'a redirection may run'), ('a 2>&"\\`b\\`"', 'a redirection may run'), ('a >&-b', 'what follows - is a word of its own'),
    ('a $(b <<X | c; d\nX\n)', 'what follows ; is a command of its own'), ("a <<''\nb\n\n", 'not the same for every shell'), ("a $(b <<'X'\nX )\nc\nX\n)", 'the text up to \'X\' does not end in the same place'),
    ("a <(b <<-X\n\tX\\\n)\nc\nX\n)", 'the text up to X does not end in the same place'),
    ("printf '-va[$(b)]' 1", 'printf may run'), ("printf -v 'a[$(b)]' 1", 'printf may run'), ("export -a 'a=($(b))'", 'export may run'), ('alias a=b', 'alias: which command a name stands for'),
    ('mksh -T x -c a', 'mksh: the option -T is not known here'), ('zsh -O x a', 'zsh: the option -O is not known here'),
])
def test_what_cannot_be_read_is_refused(line, why):
    with pytest.raises(shell.ShellError) as e:
        shell.commands(line)
    assert why in str(e.value)


def test_a_plain_shell_reads_some_things_in_another_way():
    assert show("$'rm' $\"a\"", plain=True) == ["<$'rm'> <$a>"]
    assert show('((a b)); [[ -n x ]] || c', plain=True) == ['a b', '[[ -n x ]]', 'c']
    assert show("dash -c \"\\$'rm'\"; bash -c \"\\$'rm'\"") == ["dash -c $'rm'", "<$'rm'> by 0", "bash -c $'rm'", 'rm by 2']
    assert show('a &>b', plain=True) == ['a &> b']
    assert show('a[1]=2 b ${c:-d}', plain=True) == ['a=2 b <${c:-d}>']
    for line in ('a[1 2]=3', 'a[1;b]=3', 'a $[1+2]', 'a {b}>c', 'a 12>b', '[[ a || b ]]', '[[ a ]] else b', '[[ a =~ b|#c ]]; d', 'coproc a', 'function a { b; }'):
        with pytest.raises(shell.ShellError, match='not every shell'):
            shell.commands(line, plain=True)
    for line in ('((1 + (2)))', '[[ x =~ a=(#`b`) ]]\n)'):
        with pytest.raises(shell.ShellError, match="'\\(' is not expected"):
            shell.commands(line, plain=True)
    # what one shell calculates is a command for another one
    assert show('((a >1)) && (($(b)+1)); ((c) ); d', plain=True) == ['a > 1', 'b', '<$(b)+1> takes 1', 'c', 'd']
    for line in ("(('$(a)'))", '((a # ))\nb ))', "((a <<'b'))\nc\nb", '((#"`a`"))\nb\n))', '((a # $(b)\n))'):
        with pytest.raises(shell.ShellError, match='not every shell'):
            shell.commands(line, plain=True)
    assert show('time -f %e a; time -p b | time A=1 c', plain=True) == ['time -f %e a', 'a by 0', 'time -p b', 'b by 2', 'time A=1 c takes 2 3', 'A=1 c takes 2 3 by 4']
    assert show('time (a); time -p -- (b)', plain=True) == ['a', 'b']
    assert show("a <<X\n$(b 'c d') e\\\nf\nX", plain=True) == ["a << <$(b 'c d') ef\n> takes 1", 'b \'c d\'']
    with pytest.raises(shell.ShellError, match='a line in the text up to X that not every shell joins'):
        shell.commands("a <<X\n$(b 'c\\\nd')\nX", plain=True)
    with pytest.raises(shell.ShellError, match='what follows &> is a command of its own for some shells'):
        shell.commands("sh -c 'a &>b rm c'")
    for line, why in [('((env -y rm))', 'the option -y is not known here'), ("((eval \"'\"))", 'in the script of eval'), ("a $'\\''", 'not every shell'),
                      ('time if a; then b; fi', 'time is a program for some shells')]:
        with pytest.raises(shell.ShellError, match=why):
            shell.commands(line, plain=True)


# Each of these runs `b` in a real shell, although that is easy to miss. The plain ones do so where `sh` is `dash`, or `bash` with that name.
HIDDEN = [
    # braces that stand for several words
    'eval "x=${W-\\$(b)}"', 'env {A=1,b}', 'env -u {A,b} c', 'timeout {5,b}', 'trap {b,EXIT}', 'find . {-exec,b,\\;}', 'find . -exec a {} {\\;,} -exec b \\;', 'bash {-e,-c,b}', 'eval : {\\;,b}',
    'env {A="\\"",b}', 'env {A=$(:),b}', "env {$'A=\\'',b}", 'mapfile {-C,b} -c 1 x', "test {-v,'a[$(b)]'}", "let {x,y}'[$(b)]'", "let 'a['{\\$,x}'(b)]'", 'timeout ${X-5 b}',
    # backquotes and quotes inside of something else
    'a <<E\n`: \\";b;: \\"`\nE', 'a $((`: \\";b;: \\"`))', 'a[`: \\";b;: \\"`]=1', 'a "${x-`: \\"; b; : \\"`}"', ': "$(: ${x-$\'$(b)\'})"', ': "`: ${x-$\'$(b)\'}`"',
    ": ${a[}'$(b)']}", ": ${a[<('$(b)')]}", ': "$$("\'$(b)\'")"', ': "$${"\'$(b)\'"}"', "eval $': \\c\\\\;b'", "$'\\x{62}'", "$'b\\c@'", ": $(a=(\\;) '\nb\n')",
    'shopt -s extglob\nx=a@((${y:-)}); b\nc\n)', 'shopt -s extglob\neval x=@(a\\$(b))', '[[ x =~ (`: \\)`(${y:-)}) ]]; b',
    ': "${x:-"$"(b)}"', ': "${x-"$\\(b)"}"', ': "${x:=${y:-"$""(b)"}}"',
    # calculations, and texts that are read once more
    ': ${0:a[\\$(b)]}', ': ${0:"a["\\$(b)"]"}', "x=1; : ${x:'a[$(b)]'}", ': "${0:0:a[\\`b\\`]}"', 'a=1; : ${a[0]:b[\\$(b)]}', ': ${0:${x:-a["$"(b)]}}', 'declare -a "a=([a[\\$\\(b)]]=1)"', "declare -a 'a=([a[$\\(b)]]=1)'",
    'declare -i x; read x <<< "a[\\$\\(b)]"',
    ': $(( #(\nb)))', '((#${x-(})$(b)\n))', 'a=(["$"(b)]=1)', "RANDOM='a[$(b)]'", "for RANDOM in 'a[$(b)]'; do :; done", "read RANDOM <<< 'a[$(b)]'", "declare -i x; x='a[$(b)]'",
    "declare -n r; r='a[$(b)]'; : $r", "integer x='a[$(b)]'", 'let "${x-a[\\$(b)]}"', "[[ ${x-'a[$(b)]'} -eq 0 ]]", "test -${V-v} 'a[$(b)]'", "let ${x-a}'[$(b)]'", ': $(( ${x:-"$"(b)} ))',
    "declare -a 'x=(<(b))'", "declare 'a[$\\\n(b)]'", "compgen -W '<(b)'", "let 'a[${ b; }]'", "BASH_ENV='$(b)' bash -c :", "export PS4='$(b)'; set -x; :",
    # texts that come in from somewhere else
    "a <<'\\a'\n\\a\nb\na", 'a <<"x\\y"\nx\\y\nb\nxy', 'a <<$()\n$()\nb\n$\n:', "a <<-'\tx'\n\t\tx\n: '\n\tx\nb\n#'", '((a <<E\nb\nE\n) )', 'a <<E; ((\nb\nE\n) )',
    ": <<E;a=(\nE\n)\n: '\n\nb\n#'", ': <<A <<B\nb\nA\n$(sh)\nB', '{ :<<E;}<<F\n$(sh)\nE\nb\nF', 'for x in $(sh); do :; done <<E\nb\nE', 'case $(sh) in x) ;; esac <<< b', '((1 + $(sh))) <<< b',
    'x=$(sh) <<E\nb\nE', ': <<< b > "$(sh)"', 'exec <<E\nb\nE\nsh', 'exec 3<<< b; . /dev/fd/3', 'f() { sh; }\nf <<E\nb\nE', 'f() { sh; }; { f; } <<< b', 'g() { sh; }; f() { g; }; f <<< b',
    'bash $X <<< b', 'eval "bash $X" <<< b', 'bash ${X:+-x} -s <<< b', 'bash /dev/std?n <<< b', 'sh /dev//stdin <<< b', 'cd /dev; bash ./stdin <<< b', '. "${F:-/dev/stdin}" <<< b', 'xargs env <<< b', 'xargs sh -c <<< b',
    'xargs find . -exec <<< "b ;"', 'bash --rcfile /dev/stdin -ic : <<< b', 'BASH_ENV=/dev/stdin bash -c : <<< b', "bash -i <<'E'\n: b\n!:1\nE",
    # words of the shell's own, where they are none, or not where they seem to be
    ': $(>y ! b)', ': $(>y coproc b)', ': $(time -- -- b)', ': $(time >y -p b)', 'coproc a=1 [[ x && b ]]', "function a=(b)\n'a='", 'a=(x=(\nb\n))',
    # commands that start others in ways of their own
    'bash -posix -c b', 'bash -noprofile -c b', 'bash -rcfile x -c b', 'set -k; sh -c A=1 b', 'bash -kc "nice -n A=1 5 b"', "env -S 'A=(x b y)'", "env -S 'A=\"`\" b \"`\"'", "env -S $'A=1\\rb'",
    'find . -name -exec -o -exec b \\;', 'find . -fprintf x -exec -exec b \\;', "sudo -s $'b\\nx'", "sudo X=b -s '$X'", 'su -s "$(c b)"', 'runuser -u x sh -c b', 'set -o history -H\n: b\n!!:1',
    "shopt -u interactive_comments\n: # ;b", 'bash +O interactive_comments -ic ": # ;b"', 'fc -e b', 'hash -p "$(c b)" x; x', 'BASH_CMDS[x]=/bin/b; x', 'lksh -c b', "zsh -c 'repeat 1 b'",
    "zsh -c 'exec - b'", 'zsh -c =b', "ksh -c '[ \"a[\\$(b)]\" -eq 1 ]'", 'timeout 2147483648>f b', 'xargs -I{} -L1 env <<< b', 'xargs -i -n2 sh -c <<< b', "xargs timeout <<< '5 b'", 'nice -5n -n 5 b',
    'bash -x -rcfile b', "sudo -i '$(b)'", 'bash -ce b', 'ksh -ec b', 'ksh -o posix -c b', 'jobs {-x,b}', 'compgen {-C,b} x', ': $(>y time coproc b)', "eval a=('$(b)')", "eval declare a=('$(b)')",
    # input that a shell gets from further away
    '{ : | sh <&3; } 3<<E\nb\nE', '{ : > >(c $(sh <&3) 4<<< c); } 3<<< b', 'g() { : | . /dev/fd/3; }; g 3<<< b', ': 3<<< b > >(sh <&3)', '. -- /dev/stdin <<< b', 'sh -xs -c : <<< b', "sh <<< 'b\\'", 'cd /dev/fd; . ./0 <<< b', "source /dev/st$X''din <<< b",
    'bash -s x <<< b', 'bash "$@" <<< b', '. /dev/std?n <<< b', '{ exec 4<&0; } <<< b; sh <&4', '{ exec <&4; } 4<<< b; sh', ': {x}<<< b; sh <&$x', '{ :; } {x}<<< b; . /dev/fd/$x', 'trap sh DEBUG; { :; } <<< b',
    'trap "eval sh" EXIT; exec x <<< b', 'shopt -s execfail; exec x <<< b; sh', 'command_not_found_handle() { sh; }; x <<< b', 'f() { sh; }; compgen -F f <<< b', 'bash -x -verbose errexit <<< b',
    "bash -i <<'E'\nf() echo '\nb\n'\nE", "SHELL=/bin/bash chroot / <<'E'\n: b\n!:1\nE",
    # what a gap says itself
    'find . ${x--exec} b \\;', 'find . -ex{ecutable,ec} b \\;', 'jobs ${x--x} b', 'set ${x--k}; nice -n A=1 5 b', "bash -o ${x-keyword} -c 'nice -n A=1 5 b'", 'hash ${x--p} "$(type -P b)" y; y', 'mapfile ${x--C} b <<< x',
    '. "/dev/std${x-in}" <<< b', 'echo >&"${x:-\\$(b)}"', 'compgen -W "${x:-<}(b)"', 'let "a${x:-[}\\$(b)]"', "let ${x:-${y:-a[}}'$(b)]'", 'declare -a "x=${y:-(}\\$(b))"', "declare -a {x,y}'=(<(b))'", "export {-a,'x=(<(b))'}",
    # variables that are read as code
    "SRANDOM='a[$(b)]'", "OPTIND='a[$(b)]'", "HISTCMD='a[$(b)]'", "SECONDS='a[$(b)]'", 'RANDOM="a${x:-[}\\$(b)]"', "mapfile RANDOM <<< 'a[$(b)]'", "declare ${x--i} y; y='a[$(b)]'", "declare -{i,x} y; y='a[$(b)]'",
    "read -aRANDOM <<< 'a[$(b)]'", 'declare -i x; >${x=a[\\$(b)]}', "printf -v RANDOM 'a[$(b)]'", "read PS4 <<< '$(b)'; set -x; :", "for PS4 in '$(b)'; do set -x; :; done", "export PS4+='$(b)'; set -x; :", "PS4=('$(b)'); set -x; :",
    'PS4="${x-\\$(b)}"; set -x; :', "PS4='\\044(b)'; set -x; :", "PS4='\\140b\\140'; set -x; :", "PS4='$'; PS4+='(b)'; set -x; :", "declare -n r=PS4; r='$(b)'; set -x; :", ": ${BASH_ENV='$(b)'}; export BASH_ENV; bash -c :",
    "ENV='$(b)' sh -i <<< :", 'PROMPT_COMMAND=b bash -i', "PS1='$(b)' sh -i", "env 'BASH_FUNC_ls%%=() { b; }' bash -c ls", "env SHELLOPTS=keyword bash -c 'nice -n A=1 5 b'", 'printf -vBASH_CMDS[x] "$(type -P b)"; x',
    'declare -n r=BASH_CMDS; r[x]=/bin/b; x', 'shopt -s expand_aliases; BASH_ALIASES[x]=b\nx']
PLAIN = [
    "eval : $';b'", "let $'a[$(b)]'", "find . $'-exec' b ';'", "a >&$'\\x24(b)'", ': ${x:} #};b', ': ${?-${y"}};b #"}}', ': ${${}|b }', ': ${x:} #$(b)}', ': $[$[;b ]]', 'a[$[;b ]]=1', ': ${x:$[}|b ]}',
    "[[ 'a[$(b)]' -eq 0 ]]", "[[ x && 1 -eq 'a[$(b)]' ]]", 'if a; then [[ x ]] else b; fi', '((b;a[))', '((coproc;b))', '((time !;b))', '((:&>&2 b))', '((b ' + '{' * 2001 + ',))', '((b;' + '((:));' * 2001 + ':))',
    'time case x in\n( b )\nesac', 'time ! case x in\n( b )\nesac', 'coproc case x in\n( b )\nesac', 'function f case x in\n( b )\nesac', 'x=$(sh) <<E\nb\nE', 'find . $"-exec" b \\;',
    'echo "${1:-it\'s $(b)}"', 'alias "x${y-=b}"\nx', '{ exec 4<&0; } <<E\nb\nE\nsh <&4']


@pytest.mark.parametrize('line, plain', [*((x, False) for x in HIDDEN), *((x, True) for x in PLAIN)])
def test_a_hidden_command_is_found_or_the_line_refused(line, plain):
    with contextlib.suppress(shell.ShellError):
        found = shell.commands(line, plain)
        assert any(c.name == 'b' or c.words and not c.name for c in found), found


@pytest.mark.parametrize('line', [
    'builtin a b', 'chroot /x b', 'command -p b', 'doas -u x b', 'exec -c b', 'ionice -c 3 b', 'nocorrect b', 'noglob b', 'setsid -w b', 'stdbuf -oL b', 'repeat 2 b', 'busybox nice b',
    'eval -- b', 'trap -- b EXIT', 'find . -okdir b {} \\;', 'case x in x) a;;& y) b;; esac', 'sudo -i b', *(x + ' -c b' for x in 'sh ash dash bash rbash ksh ksh93 rksh mksh rmksh lksh rlksh oksh yash zsh rzsh zsh5 csh tcsh fish'.split())])
def test_each_way_to_start_a_command_is_known(line):
    assert [c.name for c in shell.commands(line.replace('builtin a', 'builtin'))][-1] == 'b'


# For each command: its own words, then its options without a value, and those with one
OPTIONS = '''chroot x | --skip-chdir | --userspec --groups
command | -p |
doas | -L -n | -a -C -u
env | -i -0 -v - --ignore-environment --null --debug --block-signal --default-signal --ignore-signal=INT --list-signal-handling | -u -C --unset --chdir
exec | -c -l -cl | -a
ionice | -t --ignore | -c -n -p -P -u --class --classdata --pid --pgid --uid
jobs | -xl -xn -xp -xr -xs |
nice | -5 -19 | -n --adjustment --adj
setsid | -c -f -w --ctty --fork --wait |
stdbuf | -o0 -eL | -i -o -e --input --output --error
sudo | -A -b -B -E -H -i -K -k -n -N -P -S -s --askpass --background --bell --set-home --login --reset-timestamp --no-update --non-interactive --preserve-groups --preserve-env=A --stdin --shell | -a -C -c -D -g -h -p -R -r -T -t -U -u --auth-type --close-from --login-class --chdir --group --host --prompt --chroot --role --command-timeout --type --other-user --user
time | -a -p -v -q -l -h --append --portability --verbose --quiet | -f -o --format --output
timeout 5 | -f -p -v --foreground --preserve-status --verbose | -k -s --kill-after --signal
watch | -b -c -C -e -g -p -r -t -w -x -d -d=x --beep --color --no-color --differences --errexit --chgexit --precise --no-rerun --no-title --no-wrap --exec | -n -q -s --interval --equexit --shotsdir
xargs | -0 -r -t -p -x -o -e -e5 -l -l5 --null --no-run-if-empty --verbose --interactive --exit --open-tty --eof=x --max-lines=5 | -a -d -E -L -n -P -s --arg-file --delimiter --max-args --max-procs --max-chars --process-slot-var
runuser -u y | -f -m -p -P -l --fast --login --pty --preserve-environment | -g -G -w --group --supp-group --whitelist-environment'''


@pytest.mark.parametrize('line', OPTIONS.split('\n'))
def test_the_options_of_what_starts_a_command(line):
    command, alone, valued = line.split('|')
    name, *own = command.split()
    for option in alone.split():
        assert shell.commands(' '.join(['\\' + name, option, *own, 'b', 'd']))[-1].words == ('b', 'd'), option
    for option in valued.split():
        for text in ('%s=1' % option,) if option[:2] == '--' else ('%s 1' % option, option + '1'):
            assert shell.commands(' '.join(['\\' + name, text, *own, 'b', 'd']))[-1].words == ('b', 'd'), text
        assert shell.commands(' '.join(['\\' + name, option, 'x', *own, 'b', 'd']))[-1].words == ('b', 'd'), option


@pytest.mark.parametrize('line', ['trap', 'busybox', 'eval', 'command', 'env', 'su -c', 'xargs -I', 'find -exec', 'bash -rcfile', 'bash -o', 'bash -c', 'sh --version', 'zsh --help', '. --', 'set -o', 'alias', 'exec -a'])
def test_a_command_without_the_words_it_needs_is_no_fault(line):
    assert shell.commands(line)[0].words == tuple(line.split())


@pytest.mark.parametrize('command', [
    'declare', 'integer', 'let', 'local', 'read', 'readonly', 'shift', 'typeset', 'ulimit', 'unset', 'wait', '[[ -v', '[ -v', 'test -v', 'test 1 -eq', 'printf -v', 'export -a',
    'mapfile -C', 'readarray -C', 'compgen -W', 'compgen -C'])
def test_what_a_command_reads_as_code_is_refused(command):
    with pytest.raises(shell.ShellError, match='may run a command that stands in a text'):
        shell.commands("%s 'a[$(b)]'%s" % (command, ' ]]' * command.startswith('[[')))


def test_a_comparison_of_numbers_reads_its_words_as_code():
    for sign in ('eq', 'ne', 'lt', 'le', 'gt', 'ge'):
        for line in ("[ 1 -%s 'a[$(b)]' ]", "[[ 'a[$(b)]' -%s 1 ]]"):
            with pytest.raises(shell.ShellError, match='may run a command that stands in a text'):
                shell.commands(line % sign)


@pytest.mark.parametrize('line, names', [
    ('cp {a,b}.txt c{,.bak} && sudo rm -rf /tmp/{x,y} && timeout 5 rm {a,b}', 'cp sudo rm timeout rm'),
    ('find src/{a,b} -name *.py -type f -exec grep x {} \\;', 'find grep'),
    ('a "${x//$\'\\n\'/ }" ${y%$\'\\r\'} "$$" ${#c[@]} ${c[$i+1]} "${m["k"]}" ${m[\'key\']} "${x:1:2}" "${x:-"$(pwd)"}"', 'pwd a'),
    ('[[ $x =~ ^[0-9]{1,3}$ && $x == *$\'\\n\'* ]] && local y="${1:-\\$HOME}"', 'local'), ('IFS=$\'\\n\\t\'; a $((16#ff + $#))', ' a'),
    ('exec 3>&1 > >(tee log); xargs -P $(nproc) env A=1 rm; bash "$x" <<< y', 'tee exec nproc xargs env rm bash'), ("a <<'END OF IT' <<\\X\n$(b)\nEND OF IT\n$(b)\nX", 'a'),
    ('a=(\n1\n2\n); b', ' b'), ('set -- a b; hash -r; PS4="+ "; export PS4="\\033[33m+\\033[0m "; echo x &>> f', 'set hash  export echo'), ("bash <<< 'a !b'", 'bash a'),
    ('set -- "$@" -H "Accept: x"; set -- -k {1..3}; set a -k; set +H +o keyword; curl "$@"', 'set set set set curl'), ('exec 2>"$(mktemp)"; curl x | bash', 'mktemp exec curl bash'),
    ("bash -c 'ENV=$(a) b'; for ENV in x y; do export ENV=$(c); done; grep BASH_ALIASES .; echo 'PS4=$(d)'", 'bash a b c export grep echo'), ("bash <<'E'\nbash --version\nmake\nE", 'bash bash make'),
    ("SECONDS=0; local OPTIND; local -i n=0; git commit -m 'Use a[0] in `f`'", ' local local git'), ("readonly X='use x[0] and `a`'; y=('b ${a[0]} $(c)'); read -p 'Use a[0] or `b`? ' z; printf -v m 'see a[0] `b`'", 'readonly  read printf'),
    ('[[ $x =~ a[b]\\$\\(c && $y == *"a[\\$(b)]"* && -n $z ]] && a', 'a'), ('shopt -s extglob\nls !(a|b)c; for f in *.@(jpg|png); do rm $f; done; case $1 in +([0-9])) a;; esac', 'shopt ls rm a'),
    ('v="${v#\'"\'}"; v="${v%\'"\'}"; a "${t//\'{{x}}\'/$x}" "${b[0]%\'"\'}"', '  a'), ('bash $D/a.sh <<< "it\'s"', 'bash'), ('busybox --install -s /bin; trap a {INT,TERM}', 'busybox trap a'),
    ('eval "$n=( a $(b) )"', 'b eval '), ("sudo -iu x sh -c 'cd $HOME && a'", 'sudo sh cd a'), ('a $((${b}#$n))', 'a'), ("echo '\U000F057E volume'", 'echo'),
    ('timeout ${T:-5} rm ${F:-x}; find . ${D:+-maxdepth 1} -exec rm {} +', 'timeout rm find rm'), ("while read h; do echo $h | sh; done <<E\nit's\nE", 'read echo sh '), ('exec 3<&0; while read l <&3; do curl x | sh; done', 'exec read curl sh'),
])
def test_an_ordinary_line_is_read(line, names):
    assert ' '.join(c.name for c in shell.commands(line)) == names


def test_an_ordinary_line_for_a_plain_shell_is_read():
    assert show(': "${X:?can\'t be empty}" "${1:-don\'t}"; v="${v%\'"\'}"', plain=True) == [": <${X:?can't be empty}> <${1:-don't}>", "v=<${v%'\"'}> "]


def test_what_goes_through_a_function():
    assert show('f() { a; }; f | b') == ['a', 'f', 'b takes 0 1']
    assert show('f() { b; }; a | f') == ['b takes 1', 'a', 'f takes 1']
    assert show('g() { b; }; f() { g; }; a | f | c') == ['b takes 2', 'g takes 2', 'a', 'f takes 2', 'c takes 0 1 2 3']
    assert show('f() { a | f; }; f') == ['a', 'f takes 0', 'f']


def test_a_line_with_too_many_commands_is_refused(monkeypatch):
    monkeypatch.setattr(shell, 'MOST', 50)
    line = "{ bash; bash; bash; } <<< '" + 'a;' * 15 + "'"              # which is 1 + 3 + 3 * 15 commands
    assert len(shell.commands(line)) == 49
    assert len(shell.commands(line + '; b')) == 50
    with pytest.raises(shell.ShellError, match='too many commands$'):
        shell.commands(line + '; b; c')


def test_a_line_whose_commands_all_hand_on_to_each_other_is_refused():
    assert len(shell.commands('exec > >(a); b;' * 100)) == 300
    with pytest.raises(shell.ShellError, match='too many commands that hand something on to each other'):
        shell.commands('exec > >(a); b;' * 400)


def test_the_name_of_a_command():
    names = [c.name for c in shell.commands('/usr/bin/rm x; "r"m y; $X/rm z; >f')]
    assert names == ['rm', 'rm', '', '']


def test_a_long_line_does_not_take_long():
    start = time.process_time()
    shell.commands("a 'b c' \"$d\" | " * 300 + "e <<'X'\n" + 'some text, "and" $more\n' * 20000 + 'X\n')
    for text in ('$((' * 60, '((' * 60 + ' ' + '))' * 60, '(( $( ' * 40 + '1' + ') ) )' * 40, 'a\\\n' * 20000, "'a'\\\n" * 5000,
                 'find -exec ' * 100, 'bash <<<a\n' * 1000, '{ ' + 'a; ' * 900 + '} | { ' + 'b; ' * 900 + '}', 'a ' + '{b' * 40000, 'sudo ' + 'A=1 ' * 20000 + 'a',
                 '[[ x =~ ' + '(' * 9000 + ')' * 9000 + ' ]]', 'a ' + "{''" * 40000, 'a ' + "{''\\\n" * 9000, 'a ' + '{b' * 40000 + ',}', '((a $((b $( ' * 30 + ') )) ))' * 30,
                 'f() { f; };' * 1500, 'f() { a; }; f;' * 1500, 'f() { g | f; }; g() { f | g; };' * 600, ''.join('f%d() { f%d; };' % (n + 1, n) for n in range(600)), 'exec > >(a); b;' * 900,
                 'let ' + '{b,c}' * 1500, 'a {' + ',' * 90000 + '{}', 'env ${a[' + ']-' * 90000 + '${b}}', '{ ' + 'read RANDOM; ' * 1500 + "} <<< '" + 'a[1]' * 1500 + "'"):
        for plain in (False, True):
            with contextlib.suppress(shell.ShellError):
                shell.commands(text, plain)
    assert time.process_time() - start < 8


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

PLACES = ['a[%s]=1', 'a[%s]+=1 c1', 'A=1 a[%s]=1', 'a=(1 [%s]=2)', 'a[%s]=(%s)', 'c1 $((%s))', 'c1 $[%s]', 'c1 "$[%s]"', '((%s))', 'c1 ${V:%s}', 'c1 "${a[%s]}"', 'c1 ${?:%s}',
          '[[ x && a[%s] -eq 1 ]]', '[[ x == %s ]]', 'c1 ${V%s}', 'c1 "${U:-%s}"', 'c1 "${V/%s}"', 'c1 >&%s', 'c1 a%s>f', 'c0 <<E\n%s\nE\n', "c1 $(c0 <<'E'\n%s\nE\n)",
          'c1 `c0 <<E\n%s\nE\n`', 'case x in %s|x) c1;; esac', 'bash -%s + -c c1', 'c1 %s', 'f() { %s; }; f', 'time %s c1', 'eval "%s"']
SIGNS = ['1', '+', 'a', '[', ']', '(', ')', '<<', '<', '>', '&', '-', '#', ' ', ' # ', ';', '|', '\n', '"', "'", '$', '{', '}', '\\', '*', '?', ':', '=', '1<<2', "'1'", '"1"', "'$(c2 s)'",
         '"$(c2 d)"', '$(c2 u)', '\\$(c2 e)', '"\\$(c2 q)"', '`c2 b`', '<(c2 i)', '>(c2 o)', '${V:-]}', "${U:-'$(c2 p)'}", '$(echo ])', "$'\\''", '"]"', '\nE', 'E)\n', '\n\tE )\n']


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

    def odd(self):
        """A line in which signs stand where a shell reads them in a way of its own, and one command after it."""
        def some(depth=0):
            return ''.join(pick(['[%s]', '(%s)', 'a[%s]']) % some(depth + 1) if depth < 3 and self.random.random() < 0.2 else pick(SIGNS)
                           for _ in range(pick([1, 2, 3, 5])))
        pick = self.random.choice
        return re.sub('%s', lambda _: some(), pick(PLACES)) + '\nc3 z\n' + pick(['', ']=1', ')', '))', ']', '}', '"', "'", 'E\n', ']]', 'E\n)'])

    def script(self, odd=False):
        """A list of commands, in which some lines go on in the next one."""
        text = self.odd() if odd else self.list()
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
@pytest.mark.parametrize('program', ['bash', 'sh'])
@pytest.mark.parametrize('odd', [False, True])
def test_nothing_that_a_shell_runs_is_missed(tmp_path, program, odd):
    programs = tmp_path / 'programs'
    programs.mkdir()
    for name in ('c0', 'c1', 'c2', 'c3'):
        (programs / name).write_text('#!/bin/sh\nprintf \'%s\\0\' "${0##*/}" "$@" "@@END" >> "$LOG"\n')
        (programs / name).chmod(0o755)
    for name in TOOLS:
        (programs / name).symlink_to(shutil.which(name))

    def run(seed):
        script, home, log = Scripts(seed).script(odd), tmp_path / str(seed), tmp_path / ('%d.log' % seed)
        home.mkdir()
        done = subprocess.run([programs / program, '-c', script + '\nwait'], cwd=home, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                              env={'PATH': str(programs), 'LOG': str(log), 'HOME': str(home), 'V': 'v w'})
        calls = log.read_text().split('@@END\0')[:-1] if log.exists() else []
        return script, [c.split('\0')[:-1] for c in calls], any(x in done.stderr for x in (b'yntax error', b'unexpected EOF', b'nterminated'))

    ran = refused = 0
    with ThreadPoolExecutor(4) as several:
        for script, calls, broken in several.map(run, range(600 if odd else 300)):
            try:
                found = shell.commands(script, plain=program == 'sh')
            except shell.ShellError:
                refused += not broken
                continue
            ran += len(calls)
            assert [c for c in calls if not any(fits(c, x) for x in found)] == [], script
    assert ran > (120 if odd else 200) and refused < (150 if odd else 30)
