"""The commands that a line for the shell runs, read as `sh` and `bash` read it, without running anything.

`commands` finds each of them: after `;`, `&&`, `||` and `|`, inside groups, loops and functions, in `$(...)`, backquotes
and `<(...)`, and what another command starts, such as `env`, `sudo`, `xargs`, `find -exec`, `eval` and `sh -c`. It does
not follow what only the run can tell: the value of a variable, a script in a file, what a program prints. A word with
such a gap in it says so. Whatever cannot be read is a `ShellError`, never a guess, and so are the ways to hide a command
that are known here. There are others: docs/PROTOCOL.md names the limits."""
import posixpath
import re
from bisect import bisect_left
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache, cached_property

HOLES = range(0xF2000, 0xFFFFE)                         # characters that nobody uses: each stands for one gap in a word
HOLE = re.compile('[%s-%s]' % (chr(HOLES[0]), chr(HOLES[-1])))
NEVER = re.compile('[\0-\2\x7f]')                       # nor these, of which `bash` uses two for itself
TRIES = 100                                             # how often a line may turn out to be something else than it looked like
MOST = 10_000                                           # how many commands a line may have. The most in 3,700 real lines and scripts were 4,751
MOST_TAKES = 1_000_000                                  # and how many all their `takes`
MOST_READ = 2_000_000                                   # how many characters may be read once more, such as those of the scripts in a line
NAME = r'[A-Za-z_][A-Za-z_0-9]*'
BLANK = re.compile(r'[ \t]+')
PLAIN = re.compile(r'''[^ \t\n\\'"$`|&;()<>*?\[{~]+''')
QUOTED = re.compile(r'[^\\"$`]+')
RANGE = re.compile(r'\{(-?[0-9]{1,9}|[A-Za-z])\.\.(-?[0-9]{1,9}|[A-Za-z])\}')          # one that stands for several words
STEPS = re.compile(r'\{(?=[^{}\0]*\})[^{}\0]*\.\.')                                    # what else may, beside a , before a }
HARMLESS = re.compile(r"'(?:[^'\"}$`\\]|\$\w)*'")
ROUGHLY = re.compile(r'''\\.|'[^']*'|"(?:[^"\\]|\\.)*"|[][()'"]''', re.S)     # brackets and quotes, for who does not look at the rest
QUOTED_TEXT = re.compile(r"""'[^']*'|"[^"$`]*\"""", re.S)
SPLIT = re.compile(r"""(?:[^\\'\n#]|\\[^\n]|(?<![ \t\n;|&()<>])(?<!^)#)*""")        # up to the end of a line that goes on, or a sign that may change that
TEST = re.compile(r'\[\[?(?=[ \t\n;]|$)')                 # the commands `[` and `[[`
VARIABLE = re.compile(r'\$(?:%s|[0-9*@#?$!-])' % NAME)
IDENTIFIER = re.compile(NAME)
ASSIGN = re.compile(r'(%s)\+?=' % NAME)
SET = re.compile(r'\+?=')
ENDS = ' \t\n|&;()<>'                                   # what ends a word
RESERVED = re.compile(r'[^ \t\n|&;()<>]+')              # what may be a word of the shell's own, where a command begins
REDIRECT = re.compile(r'(?:[0-9]+|\{%s\})?(?:<<<|<<-|<<|<>|<&|>>|>&|>\||[<>](?!\())|&>>|&>' % NAME)
MARK = re.compile(r'''(?:\\?[^\0-\x0c\x0e-\x20\x7f|&;()<>'"\\$`]+|'[^\0-\x1f\x7f'\\]+'|"[^\0-\x1f\x7f"\\$`]+")(?=[ \t\n|&;)]|[<>](?!\()|\Z)''')
ANSI = re.compile(r"\$'((?:[^\\']|\\.)*)'", re.S)
ESCAPE = re.compile(r'\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|c(.)|(.))', re.S)
ESCAPED = {'n': '\n', 't': '\t', 'r': '\r', 'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'v': '\v'}
BACKQUOTED = re.compile(r'`((?:[^\\`]|\\.)*)`', re.S)
# Some commands of the shell read their words once more, and run the `b` in 'a[$(b)]' or 'a=($(b))' then.
# For each of them, how one of its words has to begin.
DECLARES = ('declare', 'integer', 'local', 'nameref', 'readonly', 'typeset')
NAMES = {*DECLARES, 'export', 'getopts', 'mapfile', 'printf', 'read', 'readarray', 'unset'}            # which take names of variables, and calculate only those
READ_AGAIN = {**dict.fromkeys((*DECLARES, 'let', 'read', 'shift', 'ulimit', 'unset', 'wait', '[['), ''),
              **dict.fromkeys(('[', 'test'), '-(?:v|eq|ne|lt|le|gt|ge)$'), 'printf': '-v', 'export': '-[A-Za-z]*[aA]'}
# What may run a command where a shell reads a text once more: a ` or a $ before a bracket or a quote, <(...), and what sets
# a variable. The same as one writes it for `printf` or in a prompt, and what may become one with a text that comes after it.
RUNS = re.compile(r"""`|\$(?=[(\['"\\}%s-%s]|\$[\w{])|[<>]\(|\$\{[!#]?\w+(?:\[[^]{}$`]*\])?:?=|\$\{[\s|(]|@P\}""" % (chr(HOLES[0]), chr(HOLES[-1])))
BRINGS = re.compile(r'''\(.*(?:(?:\\|'[^']*)(?:`|\$(?![\w@*#?!$-]))|\$(?![\w({@*#?!$'-]))''', re.S)     # a pattern in brackets that holds it
CODES = re.compile(r'\\[0-7]*(?:44|50|140|440|450|540)|\\[xuU]0*(?:24|28|60)|\\D\{(?![%\w :.,/-]*\})')
HALF = re.compile(r'(?:\\[0-7]{0,2}|[$<>])\Z')
# Variables whose value is calculated, those whose value a shell reads as code, those of a shell at a prompt, those that
# change what a name stands for or how a line is read, and those that the shell gives a value by itself.
COUNTS = re.compile(r'(?:S?RANDOM|SECONDS|OPTIND|HISTCMD|BASHPID|BASH_SUBSHELL)$')
TAKEN = re.compile(r'BASH_FUNC_|(?:BASH_CMDS|BASH_ALIASES|BASHOPTS|SHELLOPTS)$')
CODE_NAMES = 'BASH_ENV BASH_CMDS BASH_ALIASES BASH_FUNC_ BASHOPTS SHELLOPTS ENV IFS MAILPATH PROMPT_COMMAND PS0 PS1 PS2 PS3 PS4 SHELL'.split()     # all of them
READS = re.compile(r'(?<!\w)(?:%s)(?!\w)' % '|'.join(CODE_NAMES))
POSIX = re.compile(r'POSIXLY_CORRECT|(?<!\w)posix(?!\w)')
GIVEN = re.compile(r'(?:_|BASH|REPLY|MAPFILE|OPTARG|DIRSTACK|PIPESTATUS|FUNCNAME|COPROC|BASH_(?!ENV)\w+)$')
GAP = re.compile(r'%%s|[%s-%s]' % (chr(HOLES[0]), chr(HOLES[-1])))          # what brings a text that is not known here
CALLS = re.compile('[%s-%s]\\(' % (chr(HOLES[0]), chr(HOLES[-1])))          # one that may bring the $ before a bracket
INSIDE = re.compile('[$`]|' + GAP.pattern)                 # the same where a shell still puts in what stands behind a $
SIDE_BY_SIDE = re.compile(r"""(?:[%s-%s]|%%s|\$(?:\w+|[*@#?$!-]|\{[^{}]*\}|\([^()]*\))|`[^`]*`)["'\\]*[(`$%s-%s]""" % ((chr(HOLES[0]), chr(HOLES[-1])) * 2))      # two texts of which only both together may run something
FROM_ELSEWHERE = re.compile(r'[A-Za-z_%s-%s]' % (chr(HOLES[0]), chr(HOLES[-1])))      # what brings a value into a calculation
BRACKET = re.compile(r'(?:[\w%s-%s]|\A)\[' % (chr(HOLES[0]), chr(HOLES[-1])))
BRACKETS = re.compile(r'\\.|[][]', re.S)
NUMBER = re.compile(r'[0-9]*(?:\$[?#!$]|\$\{#\w+\}|\$\{#\w+\[[@*]\]\}|[0-9])\Z')         # what brings no text
CALCULATED = re.compile(r'\$\{(?:!|\w+\[(?![0-9]+\]|[@*]\]))')       # where a text that is read as code calculates
SAYS_ITSELF = re.compile(r'(?<![\w-])_(?![\w-])|BASH_(?:COMMAND|EXECUTION_STRING|ARGV)|(?<!\w)(?:REPLY|DIRSTACK|MAPFILE)(?!\w)')      # names by which a shell gives back a text of the line
IMPORTED = re.compile(r'\(\) \{')                       # with which the value of a variable is a function for an old `bash`
COLOR = re.compile(r'\\(?:[eE]|033|x1[bB])\[')
ODD_PROMPT = re.compile(r'\\\\|\\[0-7]{0,2}(?:[%s-%s]|\Z)' % (chr(HOLES[0]), chr(HOLES[-1])))        # what may put a \ or a $ together
NAMED_VALUE = re.compile(r'([^][+=]*)(?:\[.*?\])?\+?=', re.S)                           # for `declare` and the like
OF = re.compile(r'\$\{?(%s)' % NAME)                   # the name of the variable in a gap
SIMPLE = re.compile(r'(?:[\w ./:@%+,=\[\]-]|\\(?:033|e)\[)*')       # what does no harm in there, with the begin of a color
INDEX = re.compile(r'[A-Za-z_0-9](?:\[|\+?=\()')
NAMED = re.compile(r'[-\w]*(?:\[|\+?=\()')               # for a command that takes names, where only the begin counts
HARMLESS_TEXT = re.compile(r'(?!.*\.\.)[\w./@%+-]+', re.S)       # a text that means the same wherever it stands
KEEPS = {'.', ':', 'break', 'continue', 'eval', 'exec', 'exit', 'export', 'readonly', 'return', 'set', 'shift', 'source', 'times', 'trap', 'unset'}     # after which a variable may stay
PART = re.compile(r'[!#]?(?:(?:[A-Za-z_]|{0})(?:\w|{0})*|[0-9]+|[@*#?$!-])'.replace('{0}', HOLE.pattern))          # the name in ${...}
STDIN = re.compile(r'(?:/{1,2}|(?:\.\./)+)(?:dev|proc)(?:$|/(?!(?:null|tty|zero|u?random)$|tcp/|udp/))|(?:.*/)?(?:std(?:in|out|err)|[0-9]+)$|(?:.*/)?fd/', re.S)     # where a script is what comes in
ITSELF = {'/dev/stdin', '/dev/fd/0'}                    # which say nothing else than a shell without the name of a script
PARAMETER = re.compile(r'(?:[!#]?[\w%s-%s]+|#?[@*#?$!-])(?:\}|:?[-+=?]|[#%%/,^@[]|:[\w (])' % (chr(HOLES[0]), chr(HOLES[-1])))      # what every shell reads alike after ${
RESERVED_NAMES = {'!', '{', '}', 'if', 'then', 'elif', 'else', 'fi', 'case', 'esac', 'for', 'while', 'until', 'do', 'done', 'coproc', 'function', 'select'}
LINE = re.compile(r'(?:[^\\\n]|\\.)*(?:\n|\Z)', re.S)      # with those in which it goes on

SHELLS = {**dict.fromkeys(('sh', 'ash', 'dash'), True), **dict.fromkeys(
    'bash rbash ksh ksh93 rksh mksh rmksh lksh rlksh oksh yash zsh rzsh zsh5 csh tcsh fish'.split(), False)}     # whether it is a plain one
SHELL_LONG = {'debugger', 'dump-po-strings', 'dump-strings', 'help', 'login', 'noediting', 'noprofile', 'norc', 'posix',
              'pretty-print', 'restricted', 'verbose', 'version'}
# Of each command that starts another one: its options without a value, those with one, those whose value must be attached,
# and the same for the long ones. Then the number of its own arguments that come before the command.
STARTS = {
    'builtin': ('', '', '', '', '', 0),
    'chroot': ('', '', '', 'skip-chdir help version', 'userspec groups', 1),
    'command': ('pvV', '', '', '', '', 0),
    'doas': ('Lns', 'aCu', '', '', '', 0),
    'env': ('i0v', 'uCS', '', 'ignore-environment null debug block-signal default-signal ignore-signal list-signal-handling help version',
            'unset chdir split-string', 0),
    'exec': ('cl', 'a', '', '', '', 0),
    'ionice': ('thV', 'cnpPu', '', 'ignore help version', 'class classdata pid pgid uid', 0),
    'jobs': ('lnprsx', '', '', '', '', 0),
    'nice': ('0123456789', 'n', '', 'help version', 'adjustment', 0),
    'nocorrect': ('', '', '', '', '', 0),
    'noglob': ('', '', '', '', '', 0),
    'nohup': ('', '', '', 'help version', '', 0),
    'repeat': ('', '', '', '', '', 1),
    'setsid': ('cfwhV', '', '', 'ctty fork wait help version', '', 0),
    'stdbuf': ('', 'ioe', '', 'help version', 'input output error', 0),
    'sudo': ('AbBEeHiKklnNPSsVv', 'aCcDghpRrTtUu', '',
             'askpass background bell edit help set-home login remove-timestamp reset-timestamp list no-update non-interactive '
             'preserve-groups preserve-env stdin shell version validate',
             'auth-type close-from login-class chdir group host prompt chroot role command-timeout type other-user user', 0),
    'time': ('apvqVlh', 'fo', '', 'append portability verbose quiet help version', 'format output', 0),
    'timeout': ('fpv', 'ks', '', 'foreground preserve-status verbose help version', 'kill-after signal', 1),
    'watch': ('bcCegprtwxhv', 'nqs', 'd', 'beep color no-color differences errexit chgexit precise no-rerun no-title no-wrap exec help version',
              'interval equexit shotsdir', 0),
    'xargs': ('0rtpxo', 'adEILnPsJRS', 'eil',
              'null no-run-if-empty verbose interactive open-tty exit show-limits eof replace max-lines help version',
              'arg-file delimiter max-args max-procs max-chars process-slot-var', 0),
}
# The others that do, and those for which each word counts. The last ones change how a shell reads the lines that follow.
OTHER_STARTS = {*SHELLS, 'busybox', 'eval', 'find', 'runuser', 'su', 'trap'}
WHOLE = {'.', 'alias', 'compgen', 'eval', 'fc', 'hash', 'jobs', 'mapfile', 'readarray', 'runuser', 'set', 'shopt', 'source', 'su', 'trap'}
CHANGES = {'braceexpand', 'execfail', 'histexpand', 'history', 'interactive', 'interactive-comments', 'interactive_comments', 'keyword'}
# What sets a variable among the words of a command that starts another one. `time` is also a word of the shell's own.
SETS = {'env': re.compile(r'([^=]*)='), 'sudo': re.compile(r'(?!/)([^=]*)='), 'time': ASSIGN}
VERSION = re.compile(r'([a-z]+?(?:93)?)[-.]?(?:static|[0-9.]+)$')       # as in bash-5.2 or busybox.static
FIND_STARTS = {'-exec', '-execdir', '-ok', '-okdir'}
FIND_ALONE = {'-' + x for x in ('a and d daystart delete depth E empty executable false follow H ignore_readdir_race L ls mount nogroup noignore_readdir_race noleaf not '
                                'nouser nowarn o or P print print0 prune quit readable true warn writable X x xdev').split()}        # which take no value
FIND_VALUES = {'-' + x for x in ('amin anewer atime cmin cnewer context ctime D files0-from fls fprint fprint0 fprintf fstype gid group ilname iname inum '
                                 'ipath iregex iwholename links lname maxdepth mindepth mmin mtime name newer path perm printf regex regextype samefile '
                                 'size type uid used user wholename xtype').split()}       # which take one, and -fprintf two
USER = ('flmpPThV', 'cgGsuw', '', 'fast login pty no-pty preserve-environment help version',
        'command session-command group supp-group shell user whitelist-environment', 0)


class ShellError(ValueError):
    """A line that cannot be read. The message says where and why."""


class _Unclear(ShellError):
    """A line that shells read in different ways, or that this module does not know well enough."""


class _Several(_Unclear):
    """A word where a command begins, or among its options, of which the line says that it may be several."""

    def __init__(self, name):
        super().__init__('%s: a word that may be several' % name)


class _Many(_Unclear):
    """A text with too many gaps to go through all that it may be."""

    def __init__(self):
        super().__init__('a text that may be too many others')


class Word(str):
    """A word as a command gets it, without its quotes. `literal` is False if the shell puts something into it that only the
    run can tell, such as a variable or the names that fit `*`. That stands in it as it is written."""
    literal = True


@dataclass(frozen=True)
class Command:
    """A command with its arguments in `words`, the variables set for it alone in `env`, and in `files` its redirections as
    pairs such as ('2>', 'log'). `takes` holds the places of the commands whose output can reach it, through a pipe or an
    argument, also by way of others. `by` is the place of the command that starts it, or None. A line that only sets
    variables or opens files has no words."""
    words: tuple[Word, ...]
    env: tuple[tuple[str, Word], ...] = ()
    files: tuple[tuple[str, Word], ...] = ()
    takes: tuple[int, ...] = ()
    by: int | None = None

    @property
    def name(self):
        """The program without its folder. It is '' where only the run can tell, and also if there are no words."""
        return posixpath.basename(self.words[0]) if self.words and self.words[0].literal else ''


def commands(line, plain=False):
    """The commands that a line, or a whole script, can run, about in the order in which they stand there. `plain` is for a
    line that `sh` gets, which is a smaller shell than `bash` on some systems. Where the two differ, a word is not literal,
    what either of them would run is found, or the line is refused."""
    if NEVER.search(line) or HOLE.search(line):
        raise ShellError('a character that no command has')
    run = _Run()
    try:
        _Reader(line, run, plain, None, (_Feed(),)).script()
        return run.done()
    except RecursionError:
        raise ShellError('nested too deep') from None
    except ShellError as e:
        raise ShellError(run.written(str(e))) from None         # without the signs that stand for gaps


class _Feed:
    """What a command, or a group of them, can read: the output of the commands at `places`, and `files`, its redirections.
    `shells` are the places of the shells that read their script from there, and `texts` what the redirections hold. `early`
    is a feed for the commands in its words, which get all that too, at least from some shells. `calls` are other feeds of
    which something comes in as well: a function has a feed of its own, and gets those of the commands that call it."""

    def __init__(self, places=()):
        self.places, self.files, self.shells, self.texts, self.calls = list(places), [], [], [], []
        self.early, self.whole = None, False            # `whole` says that it is one of a group or a loop

    # Both are asked for each command of a group, but only once the whole line is read, and so its redirections are gone through once.

    @cached_property
    def other(self):
        """Whether a redirection gives something else to read."""
        return any(how[-1] in '<>' and '<' in how and how[0] not in '123456789{' or '<<' in how for how, _ in self.files)

    @cached_property
    def filled(self):
        """Whether there is something in it for a shell, which then is not one at a prompt."""
        return bool(self.texts or self.places) or any('<' in how and not to.startswith('/dev/') for how, to in self.files)


class _Draft:
    def __init__(self, words, env, files, feeds, by, plain):
        self.words, self.env, self.files, self.feeds, self.by, self.plain, self.asks = words, env, files, feeds, by, plain, None


def _by_number(draft, run):
    """Whether a command may read from something that is open under a number."""
    return any(how[-1] == '&' and to not in ('0', '1', '2', '-') or any('/fd/' in x for x in run.forms(to)) for how, to in draft.files) or any('/fd/' in w for w in draft.words) or (
        _name(draft.words) in ('mapfile', 'read', 'readarray') and any(re.match('-[A-Za-z]*u', w) for w in run.all(draft.words)))


def _open(draft):
    """The feeds that a command may read from: up to the nearest one that gets something else to read."""
    for feed in reversed(draft.feeds):
        yield feed
        if feed.other:
            return


def _in_braces(text):
    """Whether braces such as {$,x} or {x,$} bring a $ or a ` before what follows them."""
    parts = re.split('([{}])', text)
    for before, part, after in zip(['', *parts[1::2]], parts[::2], [*parts[1::2], ''], strict=True):
        signs = [m.start() for m in re.finditer('[$`]', part)]
        if signs and (before == '{' and signs[0] < part.rfind(',') or after == '}' and -1 < part.find(',') < signs[-1]):
            return True
    return False


def _empty(draft, run):
    """Whether it may be an `exec` that starts nothing, so that its redirections stay."""
    return _name(draft.words) == 'exec' and not all(_each(lambda words, run: _options('exec', words, run)[1], draft.words, run))


class _Run:
    """What the readers of a line and of the scripts inside it share."""

    def __init__(self):
        self.drafts, self.holes, self.failed, self.read = [], [], 0, 0
        self.loose = set()                              # gaps outside of quotes, which may stand for no word or several
        self.says, self.bare, self.ways = {}, {}, {}    # what the line says for a gap, the same one without that, and what a word may be
        self.calculates = self.prompts = self.numbered = self.by_shell = self.by_user = self.extglob = False       # what the line does somewhere
        self.sums = []                                  # each calculation with an index in it, as it is written
        self.twice = []                                 # words that a shell reads once more as code, as in declare -a "a=($x)", and for what
        self.unsure = set()                             # names that it sets and does not tell
        self.functions, self.feeds = [], {}             # name and places of each function, and a feed for each name
        self.loops = []                                 # the variable of each `for` or ${x:=a}, with each of its values
        self.open = []                                  # what stays open: from which place, the feeds that it fills, what it holds, for whom

    def hole(self, written, loose=False, says=None):
        """A character for a gap that is written so. `says` is what the line itself says for it, as a sign and a text: `-` for
        one that has no value, `+` for one that has some, `(` for a list, `{` for words in braces, and `?` if that is not sure.
        In the text, \1 stands where a word ends, and \2 for quotes around nothing."""
        if len(self.holes) == len(HOLES):
            raise ShellError('too many words that only the run can tell')
        self.holes.append(self.written(written))
        self.again(len(self.holes[-1]))
        hole = chr(HOLES[len(self.holes) - 1])
        if loose:
            self.loose.add(hole)
        if says:
            self.says[hole] = says
        return hole

    def opaque(self, hole):
        """The same gap, of which the line says nothing."""
        if hole not in self.bare:
            self.bare[hole] = self.hole(self.written(hole), hole in self.loose)
        return self.bare[hole]

    def open_gap(self, m):
        """The same gap where a script has it outside of quotes, so that it may be no word there, or several."""
        hole, says = m.group(), self.says.get(m.group())
        return self.hole(hole, True, says and (says[0], re.sub('[ \t\n]+', '\1', says[1]), *says[2:])) if says or hole not in self.loose else hole

    def told_gaps(self, text):
        """The gaps in a text for which the line itself says something."""
        return [hole for hole in HOLE.findall(text) if hole in self.says] if self.says else []

    def expand(self, text):
        """A text in each way in which the line itself says what stands in its gaps. The first one is that which says most."""
        out, at = [''], 0
        for m in HOLE.finditer(text):
            hole = m.group()
            if hole not in self.says:
                continue
            how, what = self.says[hole][:2]
            if how in '?{':
                raise _Unclear('a value that is not known here')
            may = [*([self.opaque(hole)] if how == '-' else ()), *self.expand(what), *([''] if how == '+' else ())]
            if len(out) * len(may) > 256:
                raise _Many
            end = '' if hole in self.loose else '\2'
            self.again(len(may) * sum(len(x) + m.start() - at for x in out) + len(out) * sum(len(x) + 1 for x in may))
            out = [x + text[at:m.start()] + y + end for x in out for y in may]
            at = m.end()
        self.again((len(out) - 1) * (len(text) - at))
        return [x + text[at:] for x in out]

    def full(self, text):
        """A text with all that the line says for its gaps."""
        text = self.unbraced(text)
        return HOLE.sub(lambda m: self.full(self.says[m.group()][1]) if m.group() in self.says else m.group(), text) if self.says else text

    def unbraced(self, word):
        """A word where braces stand for themselves, as in x={a,b}."""
        says = self.says.get(word[-1:], ' ')
        return word if says[0] != '{' else self.unbraced(word[:-1] + re.sub('\0([0-9]+)\0', lambda m: says[2][int(m[1])], says[1]))

    def may(self, word):
        """The words that one may be, in each way in which the line itself says that."""
        if word not in self.ways:
            says = self.says.get(word[-1:], ' ')
            if says[0] == '{':
                words = self.braces(says[1])
                if words is None or self.told_gaps(word[:-1] + ''.join(says[2])):
                    raise _Unclear('braces of which the words are not known here')
                for n, x in enumerate(words):
                    words[n] = word[:-1] + re.sub('\0([0-9]+)\0', lambda m: says[2][int(m[1])] or '\2', x)
                    self.again(len(words[n]))
                ways = [words, *([[word[:-1] + self.opaque(word[-1])]] if says[3] else ())]        # which not every shell knows
            else:
                ways = [text.split('\1') for text in self.expand(word)]
            self.ways[word] = [[x.replace('\2', '') for x in way if x] for way in ways]       # what is empty is no word outside of quotes
        return self.ways[word]

    def braces(self, text):
        """The words that one with braces stands for, or None if that is not plain to see."""
        self.again(len(text) + 1)
        start, depth, parts = text.find('{'), 0, []
        if start < 0 or '}' in text[:start]:
            return [text] if '}' not in text else None
        at = start + 1
        for m in re.compile('[{},]').finditer(text, start):
            depth += (m.group() == '{') - (m.group() == '}')
            if not depth or depth == 1 and m.group() == ',':
                parts.append(text[at:m.start()])
                at = m.end()
            if not depth:
                break
        if depth:
            return None
        if len(parts) > 1:
            values = [self.braces(part) for part in parts]
            values = None if None in values else [x for these in values for x in these]
        else:
            values = [text[start:at]] if not parts[0] else _range(text[start:at])
        rest = self.braces(text[at:]) if values else None
        if not values or not rest or len(values) * len(rest) > 1000:
            return None
        self.again(len(rest) * (sum(map(len, values)) + len(values) * start) + len(values) * sum(map(len, rest)))
        return [text[:start] + x + y for x in values for y in rest]

    def several(self, word):
        """Whether the line itself says that a word may be none, several, or an option, or what sets a variable."""
        return bool(self.told_gaps(word)) and any(len(way) != 1 or re.match('-|[;+]$|[^=]*=', HOLE.sub('', way[0])) for way in self.may(word))

    def some(self, word):
        """The same as `may`, but for very many ways, or what is not sure, only those with all that the line says, and with nothing."""
        if not self.told_gaps(word):
            return [[word]]
        try:
            return self.may(word)
        except _Unclear:
            return [[x.replace('\2', '') for x in self.full(word).split('\1') if x], [HOLE.sub(lambda m: self.opaque(m.group()), word)]]

    def all(self, words):
        """The words that a command may get, in whatever way."""
        return [x for word in words for way in self.some(word) for x in way]

    def written(self, raw):
        return HOLE.sub(lambda m: self.holes[ord(m.group()) - HOLES[0]], raw)

    def word(self, raw):
        word = Word(self.written(raw))
        if HOLE.search(raw):
            word.literal = False
        return word

    def brings(self, text):
        """Whether a gap in a text holds a command that runs if the shell reads the text once more, as in ${x-'$(b)'}. A list
        says that itself."""
        gaps = [self.says[hole] for hole in self.told_gaps(text)]
        return any(how == '?' or how in '-+' and (RUNS.search(what) or self.brings(what)) for how, what, *_ in gaps) or any(
            BRINGS.match(self.written(hole)) for hole in self.loose & {*text})

    def hides(self, word, names=False):
        """Whether a text holds a command that runs if the shell reads it once more, or a gap in it brings one from the line.
        `names` says that the shell only looks at the name with which it begins."""
        if self.brings(word):
            return True
        for text in self.forms(word, 'a'):
            text = _joined(text)
            m = NAMED.match(text) if names else INDEX.search(text)
            if m and (RUNS.search(text, m.end()) or text[m.end() - 1] == '(' and _in_braces(text[m.end():])):        # a list is read like a line
                return True
        return False

    def forms(self, word, sign=''):
        """What a text may be: with `sign` for its gaps, without them, and with what the line itself says for them."""
        if not HOLE.search(word):
            return {word}
        word = self.squared(word)
        return {HOLE.sub(sign, word), HOLE.sub('', word), *(HOLE.sub('', self.squared(x)) for x in self.all([word]))}

    def squared(self, word):
        """The word with each [ that may stand for names as a plain one."""
        return HOLE.sub(lambda m: '[' if self.written(m.group()) == '[' else m.group(), word)

    def from_input(self, word):
        """Whether a script with this name may be what comes in."""
        gaps, bare = self.loose & {*word}, HOLE.sub('', word)
        paths = {posixpath.normpath(text) for text in self.forms(word) if text}
        for path in paths:
            at = 0 if path.startswith('proc/') else path.rfind('proc/') if path[:1] in ('/', '.') else -1
            if at >= 0 and path.find('/fd/', at + 5) < 0 or re.match('(?:.*/)?(?:environ|cmdline)$', path, re.S):
                raise _Unclear('a script from /proc')
        named = {path for path in paths if STDIN.match(path)}
        self.numbered = self.numbered or bool(named - ITSELF)
        return self.written(word) == '{}' or bool(named) or bool(gaps and (not bare or any(self.written(gap)[0] in '*?[(' for gap in gaps)))

    def add(self, draft):
        """Take a command, and what it starts."""
        place, name = len(self.drafts), _name(draft.words)
        if place == MOST:
            raise ShellError('too many commands')
        if name == 'exe' and '/' in draft.words[0]:
            raise _Unclear('%s: which program that is is not known here' % draft.words[0])
        if draft.words and (re.match(r'[-=]|[!(),]$', draft.words[0]) or draft.by is not None and draft.words[0] in RESERVED_NAMES):
            raise _Unclear('a command with the name %s' % draft.words[0])
        if draft.by is not None:
            self.again(3 * (len(draft.words) + len(draft.files)))
        self.drafts.append(draft)
        if name in ('set', 'shopt') or name in SHELLS:
            self.extglob = self.extglob or any('extglob' in w for w in self.all(draft.words))
        if name in SHELLS and any(stdin for _, stdin in _each(_shell, draft.words, self)) or name in ('.', 'source') and any(
                map(self.from_input, (w for words in _each(_sourced, draft.words, self) for w in words))):
            draft.feeds[-1].shells.append(place)
            for text in draft.feeds[-1].texts[:]:
                self.script(place, text)
        for words, env in _started(draft.words, self):
            if env is None:
                self.script(place, words)
            else:
                self.add(_Draft(words, env, draft.files, draft.feeds, place, draft.plain))

    def again(self, count):
        """Count the characters that are read once more."""
        self.read += count
        if self.read > MOST_READ:
            raise ShellError('too much to read')

    def script(self, place, text):
        """Read a script that the command at `place` runs."""
        draft = self.drafts[place]
        self.again(len(text) + 200)                     # an empty one takes its time too
        if NEVER.search(text):
            raise ShellError('a character that no command has')
        if any(self.says[hole][0] == '(' for hole in self.told_gaps(text)):
            raise _Unclear('%s: a script with a list' % _name(draft.words))
        if any(re.match(r"""\([^\\'"]*[\\'"]""", self.written(hole)) for hole in self.loose & {*text}):
            raise _Unclear('%s: a script with quotes in a pattern' % _name(draft.words))
        ways, known = self.scripts(text), set()
        try:
            for way in ways:
                count = len(self.drafts)
                _Reader(way.replace('\1', ' ').replace('\2', ''), self, SHELLS.get(_name(draft.words), draft.plain), place, draft.feeds).script()
                new = {self.key(d) for d in self.drafts[count:]}
                if new <= known:                        # this way brings nothing new
                    self.forget(count)
                known |= new
        except ShellError as e:
            raise _Unclear('in the script of %s, %s' % (_name(draft.words), e)) from None

    def scripts(self, text):
        """A script in each way in which the line itself says what stands in its gaps. A gap whose text means the same wherever
        it stands stays what it is."""
        def plain(m):
            how, what, *_ = self.says.get(m.group(), '? ')
            before, after = text[max(m.start() - 1, 0):m.start()], text[m.end():m.end() + 1]
            alone = before in ' \t\n;' and after in ' \t\n;'       # where a blank in it ends a word and nothing else
            return how == '-' and all(HARMLESS_TEXT.fullmatch(x) and x not in RESERVED_NAMES for x in (what.split(' ') if alone else [what]))

        kept = {m.group(): self.says.pop(m.group()) for m in HOLE.finditer(text) if plain(m)}
        try:
            return self.expand(text)
        finally:
            self.says.update(kept)

    def key(self, draft):
        """What makes a command another one, if a script is read in two ways."""
        name = _name(draft.words)
        words = draft.words if name in NAMES or name in READ_AGAIN or name in WHOLE else draft.words[:1]
        return tuple(tuple(map(self.written, x)) for x in (words, *draft.env, *draft.files))

    def told(self, feed, text):
        """Read the text that a redirection holds as a script, for each shell that gets its script from there."""
        feed.texts.append(text)
        feed.early.texts.append(text)
        for place in feed.shells[:]:
            if self.asks(self.drafts[place]):
                raise _Unclear('the script of a shell that works as at a prompt, which goes on after a mistake')
            self.script(place, text)

    def forget(self, count):
        """Leave only so many of the commands."""
        for feed in {feed for draft in self.drafts[count:] for feed in draft.feeds}:
            while feed.shells and feed.shells[-1] >= count:
                feed.shells.pop()
        del self.drafts[count:]
        while self.functions and self.functions[-1][1].stop > count:
            self.functions.pop()
        while self.open and self.open[-1][0] >= count:
            self.open.pop()

    def asks(self, draft):
        """Whether it is a shell that works as at a prompt, or one that reads the same files in any case."""
        if draft.asks is None:
            name = _name(draft.words)
            draft.asks = 'ksh' in name or name in SHELLS and any(w == 'interactive' or re.match('-[A-Za-z]*i', w) for w in self.all(draft.words[1:]))
        return draft.asks

    def look_back(self):
        """What only the whole line can tell: commands that get their input from elsewhere, and variables that are read as code."""
        calls = {}
        for name, places in self.functions:
            calls.setdefault(name, []).append(places)
        for d in self.drafts:
            if _name(d.words) in calls:
                self.feeds[_name(d.words)].calls += d.feeds
        if self.open:                                   # any command may write there or read from it, also one that stands before it in a loop
            everything, numbers = _Feed(range(len(self.drafts))), _Feed()
            for place, gives, feed, everyone in self.open:
                numbers.calls.append(feed)
                for to in gives:
                    to.calls.append(everything)
                for to in self.drafts[place].feeds if everyone else ():
                    to.calls.append(feed)
            for d in self.drafts:
                if _by_number(d, self):
                    d.feeds[-1].calls.append(numbers)
        self.inputs(calls)
        self.variables()
        return calls

    @cached_property
    def fed(self):
        """Each text behind `<<` and `<<<`."""
        return {text for feed in {feed for d in self.drafts for feed in d.feeds} for text in feed.texts}

    def inputs(self, calls):
        """Refuse a shell whose script may be a text that is not its own alone, which only the whole line can tell."""
        shells = {place for feed in {feed for d in self.drafts for feed in d.feeds} for place in feed.shells}
        moved = shells and any([self.moves(*file) for d in self.drafts for file in d.files])
        if not shells or not self.texts:
            return
        for d in self.drafts:
            if any(how[0] == '{' or re.match('[1-9]', how) for how, _ in d.files if '<<' in how) or d.feeds[-1].texts and _empty(d, self):
                raise _Unclear('a shell reads what comes in, and a text stays open or has a number')
        if self.numbered or moved:
            raise _Unclear('a shell reads what comes in under a number')
        traps = any(_name(d.words) == 'trap' for d in self.drafts) and any(
            feed.texts and (feed.whole or _name(d.words) in ('exec', *calls)) for d in self.drafts for feed in d.feeds)
        shared = {feed for d in self.drafts if _name(d.words) in ('head', 'mapfile', 'read', 'readarray') and not self.has_file(d.words)
                  for feed in _open(d)}
        named = {place for these in calls.values() for places in these for place in places} if traps else ()       # what stands in a function
        for place in shells:
            d = self.drafts[place]
            *around, own = d.feeds
            if any(f.texts for feed in around for f in self.behind(feed)) or 'command_not_found_handle' in calls:
                raise _Unclear('a shell reads what comes in for more than itself')
            if traps and not any(feed.places for feed in around) and (place in named or self.under(place, 'trap')):
                raise _Unclear('trap: a shell reads what comes in where the trap starts it')
            if own.texts and not shared.isdisjoint((own, own.early)):
                raise _Unclear('a shell reads what another command leaves of a text')

    def under(self, place, name):
        """Whether a command with this name starts the one at `place`, also by way of others."""
        while (place := self.drafts[place].by) is not None:
            if _name(self.drafts[place].words) == name:
                return True
        return False

    def has_file(self, words):
        """Whether this is a `head` that gets the name of a file."""
        return words[0].endswith('head') and len(words) > 1 and re.match('[^-]', words[-1]) is not None and words[-1][0] not in self.loose and (
            words[-2] not in ('-n', '-c', '--lines', '--bytes'))

    def moves(self, how, to):
        """Whether a redirection takes what is open under one number for another one, or opens it by its name."""
        number, sign = re.match('([0-9]*)(.*)', how).groups()
        if sign[-1] == '&':
            return to != '-' and ('<' in sign or number == '0')
        return '<' in sign and sign[-1] in '<>' and '<<' not in sign and to not in ITSELF and self.from_input(to)

    @cached_property
    def settings(self):
        """Each name that the line sets, with its value, or the command that gives it one, or None. Then the names of numbers, and
        those that stand for other names."""
        found, counted, refs = [*self.loops], set(), set()
        for d in self.drafts:
            name, words = _name(d.words), d.words[1:]
            stays = not d.words or name in KEEPS or name in self.feeds
            found += ((k, v) for k, v in d.env if stays or k != 'IFS')
            if name in ('cd', 'popd', 'pushd'):
                found += (('PWD', d), ('OLDPWD', d))
            elif name == 'let':
                found += ((m[1], d) for w in words if (m := re.match(r'\s*(%s)\s*[-+*/%%&|^<>]*=' % NAME, w)))
            elif name not in NAMES or name == 'unset':
                continue
            words = self.all(map(self.squared, words))
            if name == 'getopts':
                found += ((k, d) for k in (*words[words[:1] == ['--']:][1:2], 'OPTARG'))
            elif name == 'printf':
                found += ((w[2:] or after, d) for w, after in zip(words, (*words[1:], '')) if w[:2] == '-v')
            elif name in ('mapfile', 'read', 'readarray'):
                found += ((k, d) for w in (*words, 'REPLY', 'MAPFILE') for k in ([w] if w[:1] != '-' else [w[1:].partition('a')[2]]))
            elif name in (*DECLARES, 'export'):
                pairs = [(m[1], w[m.end():]) if (m := NAMED_VALUE.match(w)) else (w, None) for w in words]
                flags = ''.join(w for w in words if w[:1] == '-') + 'i' * (name == 'integer') + 'n' * (name == 'nameref')
                flags += 'i' * (name != 'export' and any(map(HOLE.fullmatch, d.words[1:-1])))         # such as declare $flags x
                found += pairs
                for sign, names in ('i', counted), ('n', refs):
                    if name != 'export' and sign in flags:
                        names |= {k for k, _ in pairs if k[:1] != '-'}
        found = [(k.partition('[')[0], v) for k, v in found]
        counted, refs = ({k.partition('[')[0] for k in names} for names in (counted, refs))
        if any(map(GIVEN.match, counted | refs)):
            raise _Unclear('a name for which the shell finds a value itself is made a number or another name')
        return found, counted, refs

    @cached_property
    def values(self):
        """The same by name, with all that each may get."""
        values = {}
        for name, value in self.settings[0]:
            values.setdefault(name, []).append(value)
        return values

    def told_to(self, value):
        """The texts that a variable may get where the line gives it one, and none for what a command puts there."""
        if not isinstance(value, str):
            return []
        self.again(len(value) + 1)
        texts = [self.squared(' '.join(way)) for way in self.some(value)]
        return texts + [text.replace(' ', '') for text in texts if self.told_gaps(value)]          # the parts of a list may come together

    @cached_property
    def everything(self):
        """Each text of the line, in each way in which the line itself says what stands in its gaps."""
        texts = {self.squared(w) for d in self.drafts for w in self.all((*d.words, *(v for _, v in d.env)))}
        texts |= {text for _, value in self.settings[0] for text in self.told_to(value)} | {self.squared(to) for d in self.drafts for _, to in d.files}
        for text in self.fed:
            texts |= {self.full(text), self.full(text.replace('\\', ''))}          # which `read` takes out
        self.again(sum(map(len, texts)))
        return texts

    @cached_property
    def sources(self):
        """Those that a variable may get, or an argument of a script or a function."""
        given = {text for _, value in self.settings[0] for text in self.told_to(value)}
        if any(SAYS_ITSELF.search(text) for text in (*self.sums, *self.holes, *given)):
            return self.everything
        for d in self.drafts:
            name, words = _name(d.words), d.words[1:]
            if name in SHELLS:
                scripts = {script for script, _ in _each(_shell, d.words, self)}
                words = [w for w in words if w not in scripts]
            elif name not in ('[[', 'cd', 'exec', 'getopts', 'printf', 'pushd', 'set') and name not in self.feeds and not (self.reads and name == 'echo'):
                continue
            given |= {self.squared(w) for w in self.all(words)}
        return given | (self.come_in if self.reads else set())

    @cached_property
    def reads(self):
        """Whether the shell itself takes a text into a variable."""
        return any(_name(d.words) in ('mapfile', 'read', 'readarray') for d in self.drafts)

    @cached_property
    def come_in(self):
        """The texts behind `<<` and `<<<`, also as `read` takes them, without each \\."""
        return {self.squared(self.full(x)) for text in self.fed for x in (text, text.replace('\\', ''))}

    @cached_property
    def tainted(self):
        """Whether one of the sources holds a command that runs if a shell reads it once more, or could make one with another."""
        if any(signs.search(text) for text in self.sources for signs in (RUNS, CODES)):
            return True
        return self.half and (any(map(SIDE_BY_SIDE.search, self.sources)) or any(
            len(values) > 1 and not GIVEN.match(name) and any(map(HALF.search, self.told_to(value))) for name, values in self.values.items() for value in values))

    @cached_property
    def half(self):
        """The same for a text that runs something only together with what comes right after it."""
        return any(HALF.search(re.sub('%[bqs]', '', text)) for text in (*self.sources, *(says[1] for says in self.says.values())))

    @cached_property
    def words_tainted(self):
        """The same for all words of the line, which may name a file or a folder, for example."""
        return self.tainted or self.half or any(signs.search(text) for text in self.everything for signs in (RUNS, CODES))

    def counted_code(self):
        """Whether something that is calculated may run a command that a text of the line holds."""
        texts = self.sources | {self.squared(w) for d in self.drafts if _name(d.words) in READ_AGAIN or _name(d.words) in NAMES for w in self.all(d.words[1:])}
        printed = {self.written(hole) for text in texts for hole in HOLE.findall(text)}       # what a program in $(...) may print
        printed = {x for x in printed if x[:2] == '$(' or x[:1] == '`'}
        for how, these in ('own', texts), ('own', printed), ('own', self.come_in if printed else ()), ('sum', self.sums):
            for text in these:
                self.again(len(text))
                for index, closed in _indexes(COLOR.sub('', text)):
                    if how == 'own' and (any(signs.search(index) for signs in (RUNS, CODES, CALLS)) or not closed and HALF.search(re.sub('%[bqs]', '', index))) or (
                            self.tainted and ((INSIDE if how == 'sum' or '[' in index else GAP).search(index) or not closed)) or self.half and SIDE_BY_SIDE.search(index):
                        return True
        return False

    def variables(self):
        """Refuse a line that sets a variable so that a shell may run a command in its value."""
        found, counted, refs = self.settings
        values, separators, codes = self.values, [], {'BASH_ENV', 'PS4'} | self.prompt_names()
        if self.prompts and self.words_tainted:
            raise _Unclear('a value that is read as a prompt may run a command that stands in a text')
        plain = {name for name, these in values.items() if all(
            isinstance(v, str) and not any(signs.search(v) for signs in (HOLE, RUNS, CODES, HALF)) for v in these)} if self.twice and self.tainted else ()
        for by, word in self.twice if self.tainted else ():
            if any(not m or m[1] not in plain for m in map(OF.match, map(self.written, HOLE.findall(word)))):
                raise _Unclear('%s may run a command that stands in a text' % by)
        self.calculates = self.calculates or bool(counted or refs) or any(
            COUNTS.match(name) or HOLE.search(name) or name in codes and any(map(CALCULATED.search, map(self.written, filter(None, these)))) for name, these in (
                (name, [v for v in given if isinstance(v, str)]) for name, given in values.items()))
        if self.calculates and self.counted_code():
            raise _Unclear('a value that is calculated may run a command that stands in a text')
        self.unsure = {name for name in values if HOLE.search(name) or name in refs}
        said = {m.group() for text in self.sources for m in READS.finditer(text)} if self.unsure else ()     # what a name not known here may be
        if self.by_user and any(map(POSIX.search, (*values, *self.sources, *(w for d in self.drafts for w in d.words)))):
            raise _Unclear('POSIXLY_CORRECT: how another program reads its options is not known here')
        begins = {name: HOLE.split(name)[0] for name in self.unsure}
        for name, value in found:
            unknown, texts, begin = name in self.unsure, self.told_to(value), begins.get(name)
            if value is None and not unknown:
                continue
            self.again(sum(map(len, texts)))
            if any(map(IMPORTED.match, texts)):
                raise _Unclear('a variable that is a function for some shells')
            if unknown and any(signs.search(text) for text in texts for signs in (RUNS, CODES)):
                raise _Unclear('a variable whose name is not known here gets a text that may run a command')
            self.again(20 * len(said) if unknown else 0)
            for name in {*said, *(code for code in CODE_NAMES if begin and code.startswith(begin))} if unknown else (name,):
                if TAKEN.match(name):
                    raise _Unclear('%s: what a shell reads there as code is not known here' % name)
                if name == 'SHELL' and self.by_shell and not (texts and all(posixpath.basename(text) in SHELLS for text in texts)):
                    raise _Unclear('SHELL: which program another one starts is not known here')
                if name in codes and (not isinstance(value, str) or any(self.odd(name, text) for text in texts) or name in counted and self.texts):       # some command gives it a value
                    raise _Unclear('%s may run a command that stands in a text' % name)
                if name == 'IFS':
                    separators.append(value)
        signs, names = self.signs(separators)
        separators = (signs | self.signs(value for name in names - {'IFS'} for value in values.get(name, ()))[0]) - {*' \t\n'}
        if separators and any(None in separators and len(text) > 1 or separators & {*text} for d in self.drafts for w in (
                d.words if _name(d.words) in {*STARTS, *OTHER_STARTS, *NAMES, *WHOLE} else d.words[:1]) for text in self.inner(w)):
            raise _Unclear('IFS: which words a value makes is not known here')

    def signs(self, values):
        """The signs that values for IFS may have, with None for what is not known here, and the names of other variables in them."""
        out, names = set(), set()
        for value in values:
            out |= {x for text in self.told_to(value) for x in text if not HOLE.match(x)} if isinstance(value, str) else {None}
            for m in map(OF.match, map(self.written, HOLE.findall(value) if isinstance(value, str) else ())):
                (names if m else out).add(m and m[1])
        return out, names

    def inner(self, word):
        """What the line says for each gap outside of quotes in a word, and for those in that."""
        for hole in self.told_gaps(word):
            how, text, *more = self.says[hole]
            if hole in self.loose and how != '{':
                yield text
            yield from self.inner(text + ''.join(more[0] if more else ()))

    def prompt_names(self):
        """The variables that the shells at a prompt read as code, if the line starts one."""
        names = set()
        for d in self.drafts:
            if (name := _name(d.words)) in SHELLS and (self.asks(d) or not any(f.filled for f in d.feeds) and any(stdin for _, stdin in _each(_shell, d.words, self))):
                names |= {'PS0', 'PS1', 'PS2', 'PS3', 'PROMPT_COMMAND', 'MAILPATH'}
                if 'bash' not in name or any('posix' in w for w in self.all(d.words)) or any(k == 'POSIXLY_CORRECT' for k, _ in d.env):
                    names.add('ENV')
        return names

    def odd(self, name, text):
        """Whether a value may run something where the shell reads it as code."""
        if name in ('PROMPT_COMMAND', 'MAILPATH'):
            return bool(text.strip())
        if any(signs.search(text) for signs in (RUNS, CODES, HALF)):
            return True
        if name in ('BASH_ENV', 'ENV'):                 # which gives the name of a script
            if self.names_input(text) or self.texts and re.search(r'\$|%s' % HOLE.pattern, text) and self.script_comes_in:
                return True
        elif ODD_PROMPT.search(text) or '\\s' in text and self.words_tainted:      # that is the name of the shell, which somebody may choose
            return True
        return any(not self.sound(self.written(m.group()), text[m.end():m.end() + 1]) for m in HOLE.finditer(text))

    def sound(self, gap, after):
        """Whether what a gap brings from elsewhere can run nothing where a shell reads it as code."""
        if gap == '~' and after not in tuple('0123456789+-'):
            gap = '$HOME'
        name = m[1] if (m := OF.match(gap)) and '@P' not in gap else None
        if name is None or GIVEN.match(name) or name in ('PWD', 'OLDPWD'):
            return not self.words_tainted
        if self.unsure or name in self.values and name not in self.known:
            return not self.words_tainted
        return not (self.tainted or self.half) or self.known.get(name, True)

    @cached_property
    def known(self):
        """The names of which the line says all that they get, and whether each of those texts does no harm in there."""
        given = {name: [v for v in values if v is not None] for name, values in self.values.items()}
        return {name: all(map(SIMPLE.fullmatch, values)) for name, values in given.items() if all(isinstance(v, str) and not HOLE.search(v) for v in values)}

    def names_input(self, text):
        """Whether a script with this name is what comes in."""
        self.again(len(text) + 1)
        return any(STDIN.match(posixpath.normpath(x)) for x in self.forms(text.lower()) if x)

    @cached_property
    def script_comes_in(self):
        """The same for what a variable may get."""
        return any(map(self.names_input, self.sources))

    @cached_property
    def texts(self):
        """Whether a text comes in anywhere in the line."""
        return any(self.fed)

    def behind(self, feed):
        """A feed, and for that of a function what its calls get."""
        seen, to_do = set(), [feed]
        while to_do:
            if (feed := to_do.pop()) not in seen:
                self.again(len(feed.calls))
                seen.add(feed)
                to_do += feed.calls
        return seen

    def done(self):
        calls, started, sources, takes, total = self.look_back(), {}, {}, {}, 0
        for n, d in enumerate(self.drafts):
            started.setdefault(d.by, []).append(n)

        def count(these):
            nonlocal total
            total += len(these)
            if total > MOST_TAKES:
                raise ShellError('too many commands that hand something on to each other')
            return these

        def feeds_of(draft):
            """Those that hold the output of a command."""
            out = set()
            for feed in draft.feeds:
                if feed.calls and feed not in sources:
                    sources[feed] = {f for f in self.behind(feed) if f.places}
                out |= count(sources[feed]) if feed.calls else {feed} if feed.places else set()
            return out

        def taken(feeds):
            """The commands whose output can reach these feeds, also by way of others."""
            found, known, inner, names, to_do = set(), set(), set(), set(), list(feeds)
            while to_do:
                if (feed := to_do.pop()) in known:
                    continue
                known.add(feed)
                for place in count(feed.places):
                    if place not in found:
                        found.add(place)
                        to_do += count(reads[place])
            left = list(found)                          # with what they start, and what stands in a function that they call
            while left:
                if (n := left.pop()) not in inner:
                    inner.add(n)
                    left += started.get(n, ())
                    if (name := _name(self.drafts[n].words)) in calls and name not in names:
                        names.add(name)
                        self.again(sum(map(len, calls[name])))
                        left += (m for places in calls[name] for m in places)
            return inner

        out, reads, word = [], [frozenset(feeds_of(d)) for d in self.drafts], cache(self.word)
        for n, d in enumerate(self.drafts):
            feeds = reads[n]
            if feeds not in takes:
                takes[feeds] = count(tuple(sorted(taken(feeds))))
            these, at = takes[feeds], bisect_left(takes[feeds], n)
            if these[at:at + 1] == (n,):                # which says nothing new of itself
                these = (*count(these)[:at], *these[at + 1:])
            out.append(Command(tuple(map(word, d.words)), tuple((self.written(k), word(v)) for k, v in d.env), tuple((k, word(v)) for k, v in d.files), these, d.by))
        return tuple(out)


class _Reader:
    """Reads one text from its start to its end. What it returns for commands are the places of those whose output leaves."""

    def __init__(self, text, run, plain, by=None, stdin=()):
        self.text, self.run, self.plain, self.by, self.stdin, self.at = text, run, plain, by, stdin, 0
        self.whole, self.joins = 0, []                  # up to where no line goes on in the next one, and where one did
        self.extglob = run.extglob                      # whether patterns such as !(a) are on from the start
        self.value = 0                                  # where the value begins in the word read last, if that is `a[...]=b`
        self.inside = 0                                 # how many $(...) or <(...) are open
        self.deep = 0                                   # how many ${...} and calculations, since the last $(...)
        self.twice = False                              # whether a ${...} between double quotes is among them
        self.bodies, self.after = [], 0                 # the here-documents whose text comes after this line, and where that of the last ones ended
        self.feed, self.gives = _Feed(), []             # what goes into the command being read, and the feeds that it fills
        self.leaves = []                                # what its >(...) write to where it writes

    @contextmanager
    def reading(self, stdin):
        """Read a command, or a group of them, that has `stdin` and a feed of its own. It yields the list for its output, and
        what the command can read. What the shell puts into its words has `stdin` and the texts of its redirections."""
        before, out = (self.feed, self.gives, self.leaves, self.stdin), []
        self.feed, self.gives, self.leaves = _Feed(), [], []
        self.feed.early = _Feed()
        self.stdin = (*stdin, self.feed.early)
        yield out, (*stdin, self.feed)
        self.run.again(len(out) * len(self.gives))
        for feed in self.gives:
            feed.places += out
        out += self.leaves
        self.feed, self.gives, self.leaves, self.stdin = before

    @cached_property
    def first(self):
        """Where it says that first, or -1."""
        return _joined(self.text).find('extglob')

    @cached_property
    def next(self):
        """Where the first line after that begins."""
        return self.text.find('\n', self.first) if self.first >= 0 else -1

    # Small steps

    def fail(self, why, kind=ShellError):
        raise kind('line %d: %s' % (self.text.count('\n', 0, self.at) + sum(at <= self.at for at in self.joins) + 1, why))

    def join(self):
        """Take out each backslash before the end of a line, from here on, as the shell does before it looks for words. It is
        for all places but those between single quotes and in a comment, so it stops where one of them may begin."""
        if self.at < self.whole:
            return
        parts, m = [], SPLIT.match(self.text, self.at)
        self.whole = m.end()
        while self.text.startswith('\\\n', m.end()):
            parts.append(m.group())
            self.joins.append(self.whole)
            m = SPLIT.match(self.text, m.end() + 2)
            self.whole += len(m.group())
        if parts:
            self.run.again(len(self.text) // 1000)      # which is copied, with all that comes before and after
            self.text = ''.join((self.text[:self.at], *parts, self.text[m.start():]))

    def more(self):
        self.join()
        return self.at < len(self.text)

    def sees(self, *what):
        self.join()
        return self.text.startswith(what, self.at)

    def take(self, *what):
        self.join()
        for w in what:
            if self.text.startswith(w, self.at):
                self.at += len(w)
                return w
        return ''

    def blank(self):
        """Pass over blanks and a comment."""
        self.join()
        if m := BLANK.match(self.text, self.at):
            self.at = m.end()
        if self.text.startswith('#', self.at) and (not self.at or self.text[self.at - 1] in ' \t\n;|&()'):
            end = self.text.find('\n', self.at)
            self.at = len(self.text) if end < 0 else end

    def gap(self):
        """Pass over blanks, comments and ends of lines."""
        self.blank()
        while self.sees('\n'):
            self.line_end()
            self.blank()

    def own(self):
        """The word here if it may be one of the shell's own."""
        self.join()
        m = RESERVED.match(self.text, self.at)
        return m.group() if m else ''

    def expect(self, *words):
        self.gap()
        word = self.own()
        if word not in words:
            self.fail('%s is missing' % ' or '.join(words))
        self.at += len(word)
        return word

    # Lists and pipelines

    def script(self):
        out = self.list((), self.stdin, True)
        self.no_bodies()
        return out

    def no_bodies(self):
        if self.bodies:
            self.fail('the text up to %s is missing' % self.bodies[0][2])

    def list(self, ends, stdin, empty=False):
        """The commands up to one of `ends`, which stays, or up to the end of the text if there are none. `empty` says that
        there may be no command at all."""
        out = []
        while True:
            self.gap()
            if self.at == len(self.text):
                if ends:
                    self.fail('%s is missing' % ' or '.join(ends))
                return out
            if self.own() in ends or ends and self.sees(*(e for e in ends if e in (')', ';;'))) or ';;' in ends and self.sees(';&'):
                if not empty:
                    self.fail('a command is missing')
                return out
            empty = True
            out += self.pipeline(stdin)
            while self.take('&&', '||'):
                self.gap()
                out += self.pipeline(stdin)
            if self.own() in ends:                      # as in `if (a) then b; fi`
                return out
            at = self.at
            if self.at < len(self.text) and not self.sees('\n', ')', ';;', ';&') and not self.take(';', '&'):
                self.fail('%r is not expected' % self.text[self.at])
            if self.inside and self.text[at:self.at] == ';' and (self.bodies and re.compile('[|;&]').search(self.text, self.bodies[0][4], at) or (
                    self.after and self.text.find('\n', self.after, at) < 0)):
                self.blank()
                if not self.sees(')'):                  # some versions of `bash` make one command of both, also on the lines after a here-document
                    self.fail('what follows ; is a command of its own for some shells, and not for others', _Unclear)
            if self.sees(')') and ')' not in ends:
                self.fail("')' is not expected")

    def pipeline(self, stdin):
        while (word := self.own()) in ('!', 'time'):
            at = self.at
            self.at += len(word)
            if word == '!' and self.sees('(') and (self.run.extglob or 0 <= self.first < at):
                self.fail('brackets in a pattern that not every shell reads in the same way', _Unclear)
            self.blank()
            for option in ('-p', '--') if word == 'time' else ():
                if self.own() == option:
                    self.at += 2
                    self.blank()
            if word == 'time' and self.plain and self.own() in ('!', 'time', *self.OWN):
                self.fail('time is a program for some shells, and a word of their own for others', _Unclear)
            if word == 'time' and (self.sees('-') or self.plain and not self.sees('(')):
                self.at = at                            # some shells start a program here, which has options of its own
                break
        out = self.command(stdin)
        self.blank()
        while not self.sees('||') and self.take('|&', '|'):
            if self.plain and self.sees('#'):           # as in [[ a =~ b|#c ]]
                self.fail('a # that not every shell reads in the same way', _Unclear)
            self.gap()
            out = self.command((_Feed(out),))
            self.blank()
        return out

    def command(self, stdin):
        word = self.own()
        if self.plain and word in ('coproc', 'function', 'select'):
            self.fail('not every shell knows %s' % word, _Unclear)
        read = self.OWN.get(word) if word != '[[' or not self.plain else None
        if read is None and not self.sees('('):
            return self.simple(stdin)
        with self.reading(stdin) as (out, whole):
            if read:
                self.at += len(word)
                out += read(self, whole)
            else:
                out += self.brackets(whole)
            self.blank()
            while self.redirect():
                self.blank()
            self.feed.whole = True
            if self.feed.files:
                self.add([], [], whole)
            out += self.feed.places                     # what stands in its words writes its mistakes there too
        return out

    def brackets(self, stdin):
        """`(...)`, or a calculation in `((...))`, which a plain shell takes for commands."""
        def group():
            self.at += 1
            out = self.list((')',), stdin)
            self.at += 1
            return out

        def found(*places):
            return {tuple(map(self.run.written, d.words)) for d in self.run.drafts[slice(*places)]}

        if not self.sees('(('):
            return group()
        start, bodies, first = self.at, len(self.bodies), len(self.run.drafts)
        if not self.plain and self.sum():
            return []
        out, end = group(), self.at
        text = self.text[start:end]
        if not _closes('()', text) or '\n' in text and (bodies or '<<' in text):
            self.fail('brackets that not every shell reads in the same way', _Unclear)
        if self.plain:                                  # read them as a calculation too, which must find nothing else
            self.run.again(end - start + 1000)          # so that many inside each other do not take for ever
            self.at, count, places = start, len(self.run.drafts), len(self.feed.places)
            if self.sum() and (self.at != end or len(self.bodies) != bodies or not found(count, None) <= found(first, count)):
                self.fail('brackets that not every shell reads in the same way', _Unclear)
            self.run.forget(count)
            del self.feed.places[places:]
            self.at = end
        return out

    # The shell's own words, each after the word itself

    def read_group(self, stdin):
        out = self.list(('}',), stdin)
        self.at += 1
        return out

    def read_if(self, stdin):
        out, word = [], 'if'
        while word != 'fi':
            if word in ('if', 'elif'):
                out += self.list(('then',), stdin)
                self.expect('then')
            out += self.list(('elif', 'else', 'fi') if word != 'else' else ('fi',), stdin)
            word = self.expect('elif', 'else', 'fi')
        return out

    def read_while(self, stdin):
        return self.list(('do',), stdin) + self.body(stdin)

    def read_for(self, stdin, select=False):
        self.blank()
        if not (self.sees('((') and self.sum()):
            name = self.word(False)
            self.gap()
            if self.own() == 'in':
                self.at += 2
                self.blank()
                while self.at < len(self.text) and not self.sees(';', '\n'):
                    self.run.loops.append((name, self.word(False)))
                    self.blank()
            else:
                self.run.loops.append((name, self.run.hole('"$@"')))
            self.run.loops += [('REPLY', self.run.hole('$REPLY'))] if select else []
        self.blank()
        self.take(';')
        return self.body(stdin)

    def read_select(self, stdin):
        return self.read_for(stdin, True)

    def body(self, stdin):
        end = {'do': 'done', '{': '}'}[self.expect('do', '{')]
        out = self.list((end,), stdin)
        self.expect(end)
        return out

    def read_case(self, stdin):
        self.blank()
        self.word(False)
        self.expect('in')
        out = []
        while True:
            self.gap()
            if self.own() == 'esac':
                self.at += 4
                return out
            if self.take('('):
                self.blank()
                if self.own() == 'esac':
                    self.fail('a pattern that not every shell reads in the same way', _Unclear)
            while True:
                self.blank()
                self.word(False)
                self.blank()
                if self.take(')'):
                    break
                if not self.take('|'):
                    self.fail("')' is missing")
            out += self.list((';;', 'esac'), stdin, True)
            self.take(';;&', ';;', ';&')

    def read_test(self, stdin):
        regex = first = odd = counts = False
        while True:
            self.gap()
            if self.own() == ']]':
                if odd and counts:
                    self.fail('[[ may run a command that stands in a text', _Unclear)
                self.at += 2
                return []
            if not regex and not self.sees('<(', '>(') and (sign := self.take('(', ')', '<', '>', '&', '|')):
                first = sign in '(&|'
                continue
            at = self.at
            word = self.operand(regex, first)
            odd = self.run.hides(word) or odd
            self.run.loops.append(('BASH_REMATCH', word))
            if re.fullmatch('-(?:[vR]|eq|ne|lt|le|gt|ge)', self.text[at:self.at]):
                counts = self.run.calculates = True
            regex, first = self.text[at:self.at] == '=~', self.text[at:self.at] == '!'
            if regex and re.compile(r'[ \t]*#').match(self.text, self.at):
                self.fail('a # that not every shell reads in the same way', _Unclear)

    def operand(self, regex, first):
        """One word of a test. The brackets of a pattern belong to it, and in a regular expression | does too. If it is the
        `first` after a sign, `bash` takes `a[` for the begin of a calculation."""
        start, out = self.at, []
        while True:
            c = self.text[self.at] if self.more() else ''
            if c == '(' and (regex or self.at > start and self.text[self.at - 1] in '?*+@!'):
                out.append(self.group_in_pattern(self.text[start:self.at] == '!'))
            elif c == '|' and regex:
                self.at += 1
            elif self.at == start or c and (c not in ' \t\n|&;()<>' or self.sees('<(', '>(')):
                out.append(self.word(False, ENDS if first and self.at == start else None, False))
            else:
                return ''.join(out)

    def group_in_pattern(self, test):
        """Pass over `(...)` in a pattern, where a blank or a # is a sign like any other. `test` says that some shells take it
        for a group of tests."""
        start, depth = self.at, 0
        while depth or self.at == start:
            self.join()
            c = self.text[self.at:self.at + 1]
            if c in ("'", '\\', ''):
                self.quote_or_fail(c)
            elif self.sees('<(', '>(') or c == '#' and test:
                self.fail('brackets in a pattern that not every shell reads in the same way', _Unclear)
            else:
                depth += (c == '(') - (c == ')')
                self.any(c, False)
        text = self.text[start:self.at]
        if not _closes('()', ANSI.sub('', text)):       # as `bash` looks for its end, which knows no ${...} here
            self.fail('brackets in a pattern that not every shell reads in the same way', _Unclear)
        return self.run.hole(text, True)

    def read_function(self, stdin):
        self.blank()
        name = self.word(False)
        self.blank()
        return self.function(name, stdin)

    def read_coproc(self, stdin):
        self.blank()
        self.join()
        m = re.compile(r'(?:[^ \t\n|&;()<>\\]|\\.)+[ \t]+').match(self.text, self.at)
        if m and self.own() not in self.OWN:            # a name can only stand before a group, a loop and the like
            after = RESERVED.match(self.text, m.end())
            group = after.group() in self.OWN if after else self.text.startswith('(', m.end())
            if group and IDENTIFIER.fullmatch(m.group().rstrip()):
                self.at = m.end()
            elif group or after and re.match(NAME + r'\[', after.group()) or re.match(NAME + r'\[', m.group()):
                self.fail('a name for coproc that not every shell reads in the same way', _Unclear)
        to = _Feed()
        out = self.command((*stdin, to))
        self.run.open.append((len(self.run.drafts) - 1, [to], _Feed(out), False))
        return out

    OWN = {'{': read_group, '[[': read_test, 'case': read_case, 'coproc': read_coproc, 'for': read_for, 'function': read_function,
           'if': read_if, 'select': read_select, 'until': read_while, 'while': read_while}

    # Simple commands

    def simple(self, stdin):
        start, words, env, apart, odd = self.at, [], [], False, False
        with self.reading(stdin) as (out, whole):
            while True:
                self.blank()
                at = self.at
                if self.redirect():
                    apart = apart or self.plain and self.text[at] == '&'
                    continue
                if self.at == len(self.text) or self.text[self.at] in '|&;\n)' or self.sees('(') and len(words) == 1 and not env and not self.feed.files:
                    break
                if odd:
                    self.fail('a test that not every shell reads in the same way', _Unclear)
                if apart:
                    self.fail('what follows &> is a command of its own for some shells, and not for others', _Unclear)
                raw = self.word(words[:1] != ['[['], None if words else ENDS if self.plain or self.feed.files else '')
                if self.text[at] == '{' and '[' in self.text[at:self.at] and self.sees('<', '>'):
                    self.fail('a redirection may run a command that stands in a text', _Unclear)
                if not words and self.text[at:self.at] in RESERVED_NAMES:
                    self.fail('%r is not expected' % raw)
                m = None if words else ASSIGN.match(self.text, at)
                if (value := m.end() - at if m else self.value) and self.plain and '/' in raw and self.text[at + len(IDENTIFIER.match(raw).group())] != '=':
                    self.fail('a word that sets a variable only for some shells', _Unclear)
                if value:
                    env.append((IDENTIFIER.match(raw).group(), self.run.unbraced(raw[value:])))
                else:
                    odd = odd or int(self.plain) <= len(words) < 2 and self.text[at:self.at] == '[['
                    words.append(raw)
            if self.at == start:
                self.fail('a command is missing')
            if self.plain and words[:1] == ['[['] and (words[-1] != ']]' or words.count(']]') > 1 or env or self.feed.files):
                self.fail('a test that not every shell reads in the same way', _Unclear)
            if not self.sees('('):
                out += self.add(words, env, whole)
        return out or self.function(*words, stdin)

    def function(self, name, stdin):
        """The rest of a function after its name. What it holds may run, so it counts."""
        if self.take('('):
            self.blank()
            if not self.take(')'):
                self.fail("')' is missing")
        self.gap()
        first, name = len(self.run.drafts), posixpath.basename(name)
        out = self.command((*stdin, self.run.feeds.setdefault(name, _Feed())))
        self.run.functions.append((name, range(first, len(self.run.drafts))))
        return out

    def add(self, words, env, stdin):
        place = len(self.run.drafts)
        self.run.add(_Draft(words, env, self.feed.files, stdin, self.by, self.plain))
        signs, last = [how for how, _ in self.feed.files], place
        while _name(self.run.drafts[last].words) in ('builtin', 'command') and last + 1 < len(self.run.drafts) and self.run.drafts[last + 1].by == last:
            last += 1
        if _empty(self.run.drafts[last], self.run) or any(how[0] == '{' for how in signs):
            self.run.open.append((place, self.gives, self.feed, any(how[0] in '0<' for how in signs)))
        for how, text in self.feed.files:
            if how.endswith('<<<'):
                self.run.told(self.feed, text + '\n')
        return [place]

    def redirect(self):
        self.join()
        m, files = REDIRECT.match(self.text, self.at), self.feed.files
        if not m:
            return False
        if re.match(r'\{(?:BASH_ENV|ENV|IFS|PS[0-4])\}', m.group()):
            self.fail('a number for a variable that a shell reads as code', _Unclear)
        if self.plain and re.match(r'\{|[0-9]{2}', m.group()):
            self.fail('a name or a number before a redirection that not every shell takes for a part of it', _Unclear)
        if re.match('0[0-9]|[0-9]{9}', m.group()):
            self.fail('a number before a redirection that not every shell takes for a part of it', _Unclear)
        self.at = m.end()
        self.blank()
        if m.group().endswith('&') and re.compile(r'-(?:[^ \t\n|&;()<>]|[<>]\()').match(self.text, self.at):
            self.fail('what follows - is a word of its own for some shells, and not for others', _Unclear)
        if m.group().endswith(('<<', '<<-')) and not m.group().endswith('<<<'):
            mark = MARK.match(self.text, self.at)
            if not mark:
                self.fail('the word that ends the text is missing, or not the same for every shell', _Unclear)
            self.at = mark.end()
            files.append((m.group(), ''))
            self.bodies.append((self.feed, len(files) - 1, mark.group(), self.stdin, self.at))
        else:
            count = len(self.feed.places)
            files.append((m.group(), self.word(False)))
            self.feed.early.places += self.feed.places[count:]
            if m.group().endswith('>&') and (self.run.brings(files[-1][1]) or any(map(RUNS.search, self.run.forms(files[-1][1])))):
                self.fail('a redirection may run a command that stands in a text', _Unclear)
            if m.group().endswith('>&') and HOLE.search(files[-1][1]):
                self.run.twice.append(('a redirection', files[-1][1]))
        return True

    def line_end(self):
        """Pass over the end of a line, and over the here-documents that start there."""
        self.at += 1
        bodies, self.bodies = self.bodies, []
        if self.inside and len(bodies) > 1:
            self.fail('two texts behind << of which not every shell finds the end', _Unclear)
        for feed, n, mark, stdin, _ in bodies:
            how, end = feed.files[n][0], mark.strip(mark[0]) if mark[0] in '''\\'"''' else mark
            tabs = '\t*' if how[-1] == '-' else ''
            m = re.compile(r'^%s%s$' % (tabs, re.escape(end)), re.M).search(self.text, self.at)
            if not m:
                self.fail('the text up to %s has no end' % mark)
            text = self.text[self.at:m.end()]
            lines = [x for x in (LINE if end == mark else re.compile('.*\n?')).findall(text) if x]
            early = re.compile(tabs + re.escape(end) + r'.*\)')         # which ends it for `bash` inside $(...)
            if lines[-1] != m.group() or any(re.fullmatch(tabs + re.escape(end), _joined(x).rstrip('\n')) for x in lines if '\\\n' in x) or (
                    self.inside and any(early.match(y) for x in lines for y in (x, _joined(x)))):
                self.fail('the text up to %s does not end in the same place for every shell' % mark, _Unclear)
            text = ''.join(x.lstrip('\t') if tabs else x for x in lines[:-1])
            if any(re.fullmatch(tabs + re.escape(end), y) for x in lines[:-1] if HOLE.search(x) for y in self.run.forms(x.rstrip('\n'))):
                self.fail('a value may end the text up to %s' % mark, _Unclear)
            self.at = min(m.end() + 1, len(self.text))
            if end == mark:
                joined = _joined(text)                  # `bash` does that first, and other shells not in single quotes
                reader = _Reader(text if self.plain else joined, self.run, self.plain, self.by, stdin)
                reader.deep = 1
                text = reader.quoted(False)
                if self.plain and reader.text != joined:
                    self.fail("a line in the text up to %s that not every shell joins with the next one" % mark, _Unclear)
                feed.places += reader.feed.places
                feed.early.places += reader.feed.places
            self.after = self.at
            feed.files[n] = how, text
            self.run.told(feed, text)

    # Words

    def word(self, array=True, apart=None, several=True, listed=False):
        """One word. A gap in it is one character of `HOLES`. `array` says whether it may be `a=(...)`, and `several` whether
        {a,b} are two words. Where it may be `a[...]=b`, `apart` holds the signs between those brackets that another shell
        reads in another way."""
        start, out, value, bare, brace = self.at, [], 0, {}, None      # `bare` holds what stands outside of quotes, by its place in `out`
        sign = -1                                       # where the last sign outside of quotes ends
        while self.more():
            c = self.text[self.at]
            if m := PLAIN.match(self.text, self.at):
                self.at = sign = m.end()
                bare[len(out)] = m.group()
                out.append(m.group() if self.by is None else HOLE.sub(self.run.open_gap, m.group()))
            elif c == "'":
                end = self.text.find("'", self.at + 1)
                if end < 0:
                    self.fail("a ' has no end")
                out.append(self.text[self.at + 1:end])
                self.at = end + 1
            elif c == '"':
                self.at += 1
                out.append(self.quoted())
            elif c == '\\':
                if self.at + 1 == len(self.text):       # which `bash` leaves out before version 4.4
                    self.fail('a \\ at the end that not every shell reads in the same way', _Unclear)
                out.append(self.text[self.at + 1])
                self.at += 2
            elif c == '$':
                out.append(self.dollar())
            elif c == '`':
                out.append(self.backquoted())
            elif c in '<>' and self.text.startswith('(', self.at + 1):
                out.append(self.process(c))
            elif c == '(' and array and len(out) == 1 and ASSIGN.fullmatch(self.text[start:self.at] if self.by is None else HOLE.sub('a', self.text[start:self.at])):
                out.append(self.array())
            elif c == '(' and several and not self.plain and sign == self.at and self.text[sign - 1] in '?*+@!' and (apart is None or not self.text.startswith('()', sign)):
                if listed and not (self.extglob or 0 <= self.next < start):
                    self.fail('a list with a pattern that not every shell knows', _Unclear)
                out.append(self.group_in_pattern(self.text[start:self.at] == '!'))          # which `bash` knows after `shopt -s extglob`
            elif c == '[' and apart is not None and len(out) == 1 and IDENTIFIER.fullmatch(self.text, start, self.at):
                at = self.at
                self.squares(apart)
                self.run.sums.append('a' + self.text[at:self.at])
                out.append(self.run.hole(self.text[at:self.at]))
                if m := SET.match(self.text, self.at):
                    self.at, value = m.end(), len(''.join(out))
                    if array and self.sees('('):
                        out.append(self.array())
            elif c == '{':
                brace = brace or (self.at, len(out))
                bare[len(out)] = c
                out.append(c)
                self.at += 1
            elif c in '*?[~':
                out.append(self.pattern(c, start))
                sign = self.at
            else:
                break
        if self.at == start:
            self.fail('%s is not expected' % (repr(self.text[start]) if start < len(self.text) else 'the end'))
        self.value = value
        text = ''.join(out[n] if n in bare else '\0' for n in range(brace[1], len(out))) if brace and several else ''
        if -1 < text.find(',') < text.rfind('}') or STEPS.search(text):
            text = ''.join(out[n] if n in bare else '\0%d\0' % (n - brace[1]) for n in range(brace[1], len(out)))
            out[brace[1]:] = [self.run.hole(self.text[brace[0]:self.at], True, ('{', text, tuple(out[brace[1]:]), self.plain))]
        return ''.join(out)

    def pattern(self, c, start):
        """A sign that may stand for names."""
        at, self.at = self.at, self.at + 1
        if at == start and (m := TEST.match(self.text, at)):
            self.at = m.end()
            return m.group()
        if c == '~' and at > start and self.text[at - 1] not in '=:':
            return c
        return self.run.hole(c, c != '~')

    def array(self):
        start, bodies, out = self.at, len(self.bodies), []
        self.at += 1
        while True:
            self.gap()
            if self.take(')'):
                text = self.text[start:self.at]
                if bodies and '\n' in text or self.inside and '\\' in QUOTED_TEXT.sub('', text):     # where `bash` goes on elsewhere
                    self.fail('a list that not every shell reads in the same way', _Unclear)
                return self.run.hole(text, False, ('(', ' '.join(out)))
            if self.sees('['):                          # what stands before the value in a=([1]=x) is calculated
                at = self.at
                self.squares()
                self.run.sums.append('a' + self.text[at:self.at])
                if self.more() and self.text[self.at] in ENDS:
                    continue
            if re.compile(NAME + r'\[[^]\s]*\s').match(self.text, self.at):
                self.fail('a list may run a command that stands in a text', _Unclear)
            out.append(self.word(False, listed=True))
            if self.run.hides('a' + out[-1], True):
                self.fail('a list may run a command that stands in a text', _Unclear)

    def quoted(self, ends=True):
        """The rest of a text in double quotes, or a here-document, which has no end."""
        out = []
        while self.more():
            c = self.text[self.at]
            if m := QUOTED.match(self.text, self.at):
                self.at = m.end()
                out.append(m.group())
            elif c == '"':
                self.at += 1
                if ends:
                    return ''.join(out)
                out.append(c)
            elif c == '\\':
                after = self.text[self.at + 1:self.at + 2]
                self.at += 1 + len(after)
                out.append(after if after and after in ('$`\\"' if ends else '$`\\') else c + after)
            else:
                out.append(self.dollar(True) if c == '$' else self.backquoted(True))
        if ends:
            self.fail('a " has no end')
        return ''.join(out)

    def dollar(self, quoted=False):
        """What begins with a dollar sign."""
        start, says = self.at, None
        if self.sees('$(('):
            self.at += 3
            if not self.until('))') or not _closes('()', self.text[start + 3:self.at - 2]):         # `bash` looks at its brackets once more
                self.fail('$(( begins a calculation, and a command in brackets needs a blank between them')
        elif self.sees('$('):
            self.at += 2
            self.feed.places += self.inner(self.stdin)
        elif self.sees('${'):
            self.at += 2
            says = self.parameter(quoted)
        elif self.sees('$['):
            if self.plain:
                self.fail('not every shell knows $[', _Unclear)
            self.at += 1
            self.squares()
        elif m := VARIABLE.match(self.text, self.at):
            self.at = m.end()
            if m.group() == '$$' and self.sees('(', '{', '['):
                self.fail('a $$ that not every shell reads in the same way', _Unclear)
        elif not quoted and self.sees("$'"):
            m = ANSI.match(self.text, self.at)
            if not m:
                self.fail("a ' has no end")
            self.at, text = m.end(), _escapes(m.group(1))
            if not self.plain:
                return text
            if re.fullmatch(r'(?!-)[\s\w.,:/=]*', text):
                return self.run.hole(m.group(), True, ('-', text))
            if self.by is not None or text[:1] == '-' or re.search(r"""[`$'"(<>;&|\n]""", m.group(1) + text):
                self.fail("a ' that not every shell reads in the same way", _Unclear)
            return self.run.hole(m.group())
        elif self.at == start:
            self.at += 1
            if self.twice and re.compile(r'["\\]+[({[]').match(self.text, self.at):     # `bash` takes out the quotes first
                self.fail('a $ that not every shell reads in the same way', _Unclear)
            if quoted or not self.sees('"'):
                return '$'
            return self.run.hole('$', False, ('-', '')) if self.plain else ''
        text = self.text[start:self.at]
        return self.run.hole(text, not quoted or '@' in text, says)

    def inner(self, stdin):
        """The commands up to a closing bracket, as the places of those whose output leaves."""
        before = self.bodies, self.after, self.deep, self.twice
        self.bodies, self.after, self.deep, self.twice = [], 0, 0, False
        self.inside += 1
        out = self.list((')',), stdin, True)
        self.no_bodies()
        self.at += 1
        self.inside -= 1
        self.bodies, self.after, self.deep, self.twice = before
        return out

    def process(self, c):
        """`<(...)` or `>(...)`."""
        start, to = self.at, _Feed()
        self.at += 2
        if c == '<':
            self.feed.places += self.inner(self.stdin)
        else:
            out = self.inner((to,))
            self.leaves += out
            self.run.again(len(out) * len(self.gives))
            for feed in self.gives:                     # to which it may write too
                feed.places += out
            self.gives.append(to)
        return self.run.hole(self.text[start:self.at])

    def backquoted(self, quoted=False):
        m = BACKQUOTED.match(self.text, self.at)
        if not m:
            self.fail('a ` has no end')
        if self.deep and '\\"' in m.group():
            self.fail('a ` that not every shell reads in the same way', _Unclear)
        self.at = m.end()
        text = re.sub(r'\\([$`\\"])' if quoted else r'\\([$`\\])', r'\1', _joined(m.group(1)))
        self.feed.places += _Reader(text, self.run, self.plain, self.by, self.stdin).script()
        return self.run.hole(m.group(), not quoted)

    def parameter(self, quoted):
        """The rest of `${...}`."""
        before, self.twice = self.twice, self.twice or quoted
        self.deep += 1
        says = self.value_of(quoted)
        self.deep -= 1
        self.twice = before
        return says

    def value_of(self, quoted):
        """The same. What the line itself says for this gap comes back, as `_Run.hole` wants it, or None."""
        if self.sees(' ', '\t', '\n', '|', '(') or self.plain and not PARAMETER.match(self.text, self.at):
            self.fail('a ${ that not every shell reads in the same way', _Unclear)
        at = self.at
        if m := PART.match(self.text, at):
            self.at = at = m.end()
            if at < len(self.text) and not self.sees(*'}:-+=?#%/^,@*[') or re.match('[!#][-+=?:#%/^,]', m.group() + self.text[at:at + 1]) and not self.sees('}'):
                self.fail('a ${ that not every shell reads in the same way', _Unclear)
            if self.sees('['):
                self.squares('}')
                at = self.at
            name = m.group()
            self.run.calculates = self.run.calculates or name[:1] == '!' and len(name) > 1 and not self.sees('[', '*}', '@}')
            if self.sees(':') and not self.sees(':-', ':=', ':?', ':+'):        # which the numbers follow in ${a:1:2}
                self.at += 1
                self.until('}')
                return None
        name = m.group() if m else ''
        how = self.text[at:at + 2]                      # and what follows the name, on which it depends whether a ' quotes
        cuts, puts, word = how[:1] in ('#', '%'), how[:1] == '/', re.match(':?[-+=]', how)
        self.run.prompts = self.run.prompts or how == '@P'
        self.at += len(word.group()) if word else 0
        out, sure = [], True
        while not self.take('}'):
            c, begin = self.text[self.at:self.at + 1], self.at
            if c == "'" and (cuts or puts):
                self.quote_or_fail(c)
            elif c == "'" and quoted and self.plain and re.match(':?[-+=?]', how):
                self.at += 1
                out.append(c)
            elif puts and c == '/' and self.at > at + (how == '//'):
                self.at, puts, out = self.at + 1, False, []        # what follows is no pattern
            elif quoted and c == "'":                  # between double quotes, some of them quote and some do not
                m = HARMLESS.match(self.text, self.at)
                if not m:
                    self.fail("a ' that not every shell reads in the same way", _Unclear)
                self.at = m.end()
                out.append(m.group())
                sure = sure and word is not None
            elif c in ("'", '\\', ''):
                self.quote_or_fail(c)
                text = self.text[begin + 1:self.at - (c == "'")]
                out.append(c + text if quoted and text not in '$`"\\}' else text or '\2')
            elif c in '<>' and self.text.startswith('(', self.at + 1):
                if quoted:                              # that depends on the sign before it, and on the shell
                    self.fail('a %s( that not every shell reads in the same way' % c, _Unclear)
                out.append(self.process(c))
            elif m := ANSI.match(self.text, self.at):   # some shells take the $ for a sign of its own here, or the quotes
                apart = r'''[$`()'"\\{}]''' if quoted or self.inside or self.plain else '[$`(]'
                if re.search(apart, _escapes(m.group(1))):
                    self.fail("a ' that not every shell reads in the same way", _Unclear)
                self.at = m.end()
                out.append(_escapes(m.group(1)) or '\2')
                sure = sure and not (quoted or self.plain)
            else:
                text = self.any(c, quoted)
                if c == '"':
                    sure = sure and not (quoted and self.plain and re.search(r'\s', text))
                    out.append(text or ('' if quoted else '\2'))
                elif c in '$`':
                    out.append(text)
                elif c == '&' and not word or not quoted and (c in '*?[' or c == '~' and not out):
                    out.append(self.run.hole(c, not quoted))
                else:
                    out.append('\1' if c in ' \t\n' and not quoted else c)
        text = ''.join(out)
        if word and '=' in how:
            self.run.loops.append((self.run.hole('$') if name[:1] in '!#' else name, text))
        if puts or not word and how[:1] != '/':
            return None
        return '?' if not sure else '+' if word and '+' in how else '-', text

    def quote_or_fail(self, c):
        end = self.at + 1 if c == '\\' else self.text.find("'", self.at + 1) if c else -1
        if not 0 < end < len(self.text):
            self.fail('a bracket or a quote has no end')
        self.at = end + 1

    def any(self, c, quoted):
        """One sign of a text in which only what the shell puts in matters. What stands in quotes and gaps comes back."""
        self.at += c not in '$`'
        return self.quoted() if c == '"' else self.dollar(quoted) if c == '$' else self.backquoted(quoted) if c == '`' else ''

    def until(self, end, apart=''):
        """Pass over a calculation. None if its brackets close, but not with `end`. A sign of `apart` must not stand in it."""
        depth, odd, opening, start, inside = 0, False, {']': '[', '}': '{'}.get(end, '('), self.at, end == ']'
        self.deep += 1
        while depth or not self.take(end):
            self.join()
            c = self.text[self.at:self.at + 1]
            inside = max(inside + (c == '[') - (c == ']'), 0)          # old versions start the command in a[<(b)], and none does in i<(b)
            odd = odd or c != '' and c in apart or c in '<>' and inside > 0 and self.sees('<(', '>(')
            if c in ('', '\\', "'"):
                known = HARMLESS.match(self.text, self.at)
                self.quote_or_fail(c)
                odd = odd or (self.text[self.at - 1] in '$`<>' if c == '\\' else not known or bool(re.search('[][()]', known.group())))
            elif c == '"':
                self.at += 1
                text = self.quoted()                    # where a $ had a \\ before it
                odd = any(re.search('[$`]', x) for x in (text, *self.run.forms(text))) or self.run.brings(text) or odd
            elif c == '#' and end != ']' and not re.match(r'[\w@}]', self.text[self.at - 1]):
                self.fail('a # that not every shell reads in the same way', _Unclear)
            else:
                depth += (c == opening) - (c == end[0])
                if depth < 0:
                    return None
                text = self.any(c, True)
                odd = text == '$' or c + end == '{}' or self.run.hides(text) or c in '$`' and self.sees('(') or odd
        self.deep -= 1
        names = re.compile('[$`]|' + FROM_ELSEWHERE.pattern).search(self.text, start, self.at)
        self.run.calculates = self.run.calculates or names is not None          # which may bring a text from elsewhere
        if '[' in self.text[start:self.at] or SAYS_ITSELF.search(self.text[start:self.at]):
            self.run.sums.append(self.text[start:self.at])
        if names and re.compile(r'\b(?:BASH_ENV|ENV|IFS|PS[0-4])\s*[-+*/%&|^<>]*=(?!=)').search(self.text, start, self.at):
            self.fail('a number for a variable that a shell reads as code', _Unclear)
        if odd:
            self.fail('a calculation that not every shell reads in the same way', _Unclear)
        return True

    def squares(self, apart=''):
        """Pass over a calculation in square brackets."""
        start = self.at
        self.at += 1
        self.until(']', apart)
        if not _closes('[]', self.text[start + 1:self.at - 1]):
            self.fail('a calculation that not every shell reads in the same way', _Unclear)

    def sum(self):
        """Pass over a calculation in double brackets, if it is one. One that cannot be read is no command either."""
        def whole():
            start = self.at
            self.at += 2
            result = self.until('))')
            if result and not _closes('()', self.text[start + 2:self.at - 2]):
                self.fail('brackets that not every shell reads in the same way', _Unclear)
            return result
        return self.tries(whole)

    def tries(self, how):
        """What `how` returns. If that is None, nothing of its try is left."""
        if self.run.failed >= TRIES:
            self.fail('too many brackets with more than one meaning', _Unclear)
        at, drafts, places = self.at, len(self.run.drafts), len(self.feed.places)
        before = self.feed, self.stdin, self.text, self.whole, self.deep
        lists = [(these, len(these)) for these in (self.gives, self.leaves, self.bodies, self.joins)]
        result = how()
        if result is None:
            self.run.failed += 1
            self.run.again(2 * (self.at - at))
            self.at = at
            self.feed, self.stdin, self.text, self.whole, self.deep = before
            self.gives, self.leaves, self.bodies, self.joins = (these for these, _ in lists)
            for these, count in lists:
                del these[count:]
            self.run.forget(drafts)
            del self.feed.places[places:]
        return result


def _range(text):
    """The words that {1..3} or {a..c} stands for, or None."""
    if not (m := RANGE.fullmatch(text)) or m[1].isalpha() != m[2].isalpha():
        return None
    first, last = (ord(x) if x.isalpha() else int(x) for x in m.groups())
    step = 1 if last >= first else -1
    return [chr(n) if m[1].isalpha() else str(n) for n in range(first, last + step, step)] if abs(last - first) < 1000 else None


def _joined(text):
    """The text with each line that goes on in the next one put together with it."""
    return re.sub(r'\\(.)', lambda m: '' if m[1] == '\n' else m[0], text, flags=re.S)


def _indexes(text):
    """What stands in each index of a text, as in a[...], and whether it has an end. An index within another one is not named."""
    ends, open_ones = {}, []
    if '[' not in text or text in ('[', '[['):
        return
    for m in BRACKETS.finditer(text):
        if m.group() == '[':
            open_ones.append(m.start())
        elif m.group() == ']' and open_ones:
            ends[open_ones.pop()] = m.start()
    at = 0
    while m := BRACKET.search(text, at):
        end = ends.get(m.end() - 1)
        index = text[m.end():end]
        if end is not None and (any(index.count(quote) % 2 for quote in '\'"`') or index.count('(') != index.count(')') or index.count('{') != index.count('}')):
            index = text[m.end():]                      # some shells may not take this ] for its end
        yield index, end is not None
        at = m.end() + len(index)


def _closes(pair, text):
    """Whether the brackets of a text close each other for a reader who knows nothing but quotes."""
    depth = 0
    for m in ROUGHLY.finditer(text):
        depth += (m.group() == pair[0]) - (m.group() == pair[1])
        if depth < 0 or m.group() in ("'", '"'):
            return False
    return not depth


def _escapes(text):
    """What stands between $' and '. Bytes from 128 on make a letter together."""
    text = re.sub('[\udc80-\udcff]+', lambda m: m.group().encode('ascii', 'surrogateescape').decode('utf-8', 'surrogateescape'), ESCAPE.sub(_escaped, text))
    if HOLE.search(text):
        raise ShellError('a character that no command has')
    return text.partition('\0')[0]                      # where a text ends for these shells


def _escaped(m):
    for text, base in ((m[1], 16), (m[2], 16), (m[3], 16), (m[4], 8)):
        if text:
            number = int(text, base) & (0xFF if base == 8 else 0x7FFFFFFF)
            if number in HOLES or number >= HOLES[-1]:
                raise ShellError('a character that no command has')
            return chr(number + 0xDC00 if number > 127 and not (m[2] or m[3]) else number)
    if m[5] or m[6] == 'x':
        raise _Unclear('%s: not every shell reads that in the same way' % m[0])
    return ESCAPED.get(m[6], m[6] if m[6] in '\\\'"?' else '\\' + m[6])


# What starts another command

@cache
def _table(name):
    flags, valued, attached, *long, own = USER if name in ('su', 'runuser') else STARTS[name]
    return flags, valued, attached, {**dict.fromkeys(long[0].split(), False), **dict.fromkeys(long[1].split(), True)}, own


def _options(name, words, run):
    """The options of a command as a dict, in the order in which each was set last, and the words after them. Some may come
    after other words: for `su` after any, and for `sudo` after a variable. After -S of `env`, all the words are its rest."""
    flags, valued, attached, long, _ = _table(name)
    options, rest, n = {}, [], 1

    def put(option, value):
        options.pop(option, None)
        options[option] = value

    def value():
        if run.several(''.join(words[n:n + 1])):
            raise _Several(name)
        return ''.join(words[n:n + 1])

    while n < len(words) and not (name == 'env' and {'S', 'split-string'} & set(options)):
        word = value()
        n += 1
        if word == '--':
            break
        if word[:1] != '-' or word == '-':
            rest.append(word)
            if name not in ('su', 'runuser') and not (name == 'sudo' and SETS[name].match(word)):
                break
        elif word.startswith('--'):
            start, is_set, text = word[2:].partition('=')
            fits = [start] if start in long else [x for x in long if x.startswith(start)]
            if len(fits) != 1:
                raise _Unclear('%s: the option %s is not known here' % (name, word))
            if long[fits[0]] and not is_set:
                text, n = value(), n + 1
            put(fits[0], text)
        else:
            number = word[1:].isdigit()
            for k, letter in enumerate(word[1:], 2):
                if name == 'nice' and letter.isdigit() and not number:
                    raise _Unclear('nice: %s may be one option or two' % word)
                if letter in valued:
                    put(letter, word[k:] or value())
                    n += not word[k:]
                    break
                if letter in attached:
                    put(letter, word[k:])
                    break
                if letter not in flags:
                    raise _Unclear('%s: the option %s is not known here' % (name, word))
                put(letter, '')
    return options, rest + words[n:]


def _shell(words, run, sure=True):
    """What a shell is told to run: its script or None, and whether it may read one from its input. If these may be no options,
    `sure` is False."""
    name, n, script, stdin, short = _name(words), 1, False, False, False
    known, bash = 'abefhilmnprstuvxBCDEPco', name in ('sh', 'bash', 'rbash')

    def unknown():
        if sure or any(re.match('[-+][^-]*c', w) for w in words):
            raise _Unclear('%s: the option %s is not known here' % (words[0], word))
        return None, True

    while n < len(words) and not run.several(words[n]) and words[n][:1] in ('-', '+') and words[n] != '-':
        word = words[n]
        n += 1
        if word == '--':
            break
        if word == '+':
            return unknown()
        single = bash and word[0] == '-' and not short  # after the first short ones, `bash` takes all others with one - for short ones too
        if (long := word.removeprefix('-').removeprefix('-')) in ('rcfile', 'init-file') and (single or word[1:2] == '-') and name not in ('ash', 'dash'):
            if n < len(words) and (HOLE.search(words[n]) or run.from_input(words[n])):
                return unknown()
            n += 1
            continue
        if word.startswith('--') or single and long in SHELL_LONG:
            if long not in SHELL_LONG or name in ('ash', 'dash'):
                return unknown()
            if long in ('help', 'version'):
                return None, False
            continue
        short, sign = True, max(k for k, letter in enumerate(word, 1) if not letter.isalpha())
        for k, letter in enumerate(word[1:], 2):
            apart = bash or k == len(word) or name in ('ash', 'dash')          # whether the value of -o is the next word
            if letter in 'oO' and (apart and ''.join(words[n:n + 1])[:1] in ('-', '+') or sign > k and not bash) or word[:2] == '+c':
                return unknown()
            if letter not in known + 'OT' * bash or word[0] == '+' and letter == 'B' or name == 'fish' and (letter == 'C' or script and 'c' in word[1:]) or letter in 'oO' and not CHANGES.isdisjoint(run.all(words[n:n + 1]) if apart else [word[k:]]):
                return unknown()
            script, stdin = script or letter == 'c', stdin or letter == 's'
            if letter == 'o' and not apart:
                break                                   # the rest of the word is its value
            n += letter in 'oO'
    if any(map(run.several, words[1:n + 1])):
        raise _Several(name)
    if n < len(words) and words[n] == '-':
        n += 1
    if script and name == 'fish' and any(re.match('-(?!-$)', w) for w in words[n + 1:]):          # it may take more than one
        return unknown()
    if script:                                          # after which some shells read their input too
        return words[n] if n < len(words) else None, stdin and name in ('ash', 'dash', 'sh')
    if n < len(words) and words[n - 1] not in ('-', '--') and HOLE.search(words[n]):
        for bare in sorted(run.forms(words[n])):        # as in bash $X -c a, where the gap may be an option, or nothing
            run.again(len(words))
            if bare[:1] in ('', '-', '+') and ((told := _shell([name, *([bare] if bare else ()), *words[n + 1:]], run, False))[0] is not None or bare and told[1]):
                return told
    return None, stdin or n >= len(words) or run.from_input(words[n])


def _name(words):
    name = posixpath.basename(words[0]) if words else ''
    return m[1] if name[-1:] in 'c.0123456789' and (m := VERSION.match(name)) and m[1] in {*SHELLS, 'busybox'} else name


def _last(options, *names):
    """The value of the one of these options that was set last, or None."""
    return ([None] + [value for option, value in options.items() if option in names])[-1]


def _sourced(words, run):
    """Those words of `.` or `source` that may name the script."""
    if any(map(run.several, words[1:3])):
        raise _Several(words[0])
    return words[1:3 if words[1:2] and words[1][:1] == '-' else 2]


def _each(how, words, run):
    """What `how` says of the words of a command, in each way in which it may get them where the line itself says that. It is
    asked again only if it finds that one of them matters."""
    out, to_do, count = [], [words], 0
    while to_do:
        way = to_do.pop()
        try:
            out.append(how(way, run))
        except _Several:
            n = next((n for n, w in enumerate(way) if n and run.several(w)), 0)
            count += len(run.may(way[n])) if n else MOST
            if count > 64:
                raise
            run.again(len(way) * len(run.may(way[n])))
            to_do += ([*way[:n], *these, *way[n + 1:]] for these in reversed(run.may(way[n])))
    return out


def _started(words, run):
    """What a command starts by its own words: the words and the variables of each command, or a script and None."""
    found, known = [], set()
    if words and run.told_gaps(words[0]):               # as in ${SUDO:-sudo} a, and in ${DRY:+echo} a
        run.again(len(words) * len(run.may(words[0])))
        ways = [[*way, *words[1:]] for way in run.may(words[0])]
        found += ([(way, [])] for way in ways if way and not re.match('-|[^=(]*[=(]', way[0]) and run.written(way[0]) != run.written(words[0]))
    for these in (*found, *_each(lambda way, run: [*_starts(way, run)], words, run)):
        for what, env in these:
            key = what if env is None else (*map(run.written, what), None, *env)
            if key not in known:
                known.add(key)
                yield what, env


def _starts(words, run):
    """The same with the words as they are."""
    name, count = _name(words), len(words)
    if name == 'compgen' and any(map(HOLE.search, words)):
        run.twice += ((name, w) for w in words if HOLE.search(w))
    if name == 'set':                                   # what follows its options is only text
        count = 1
        while count < len(words) and words[count][:1] in ('-', '+') and words[count] not in ('-', '--'):
            count += 1 + bool(re.match('[-+][A-Za-z]*o$', words[count]))
        count += words[count:count + 1] != ['--']
    elif name == 'trap':
        count = 2 + (words[1:2] == ['--'])
    if (name in WHOLE or name == 'busybox') and any(map(run.several, words[1:count])):
        raise _Several(name)
    if name in SHELLS:
        if (script := _shell(words, run)[0]) is not None:
            yield script, None
    elif name == 'eval':
        yield ' '.join(words[2:] if words[1:2] == ['--'] else words[1:]), None
    elif name == 'trap' and len(words) > 2 and words[1] not in ('-', '-l', '-p'):
        yield words[2] if words[1] == '--' else words[1], None
    elif name == 'busybox' and len(words) > 1 and words[1][:1] != '-':
        if words[1] in SHELLS and any(w[:2] == '--' and w != '--' for w in words):
            raise _Unclear('busybox: the options of its shell are not known here')
        yield words[1:], []
    elif name == 'find':
        n, odd = 1, False
        if any(map(run.several, words[1:])):
            raise _Several(name)
        while n < len(words):
            word = words[n]
            if HOLE.search(word) and HOLE.sub('', word) in FIND_STARTS:
                raise _Unclear('find: a word that may be %s' % HOLE.sub('', word))
            if word in FIND_STARTS:
                end = next((m for m in range(n + 1, len(words)) if words[m] == ';' or words[m] == '+'), len(words))
                if odd or words[end:] and words[end] == '+' and (words[end - 1] != '{}' or word[:3] == '-ok'):
                    raise _Unclear('find: where the command after %s begins or ends is not known here' % word)
                yield _filled(words[n + 1:end], '{}', run), []
                n = end
            n += 1 + (word in FIND_VALUES or word[:6] == '-newer') + (word == '-fprintf')
            odd = word[:1] == '-' and word not in FIND_ALONE and word not in FIND_VALUES and word[:6] != '-newer' and word not in FIND_STARTS       # which may take a value or not
    elif name in ('su', 'runuser'):
        run.by_shell = run.by_user = True
        options, rest = _options(name, words, run)
        rest = rest[rest[:1] == ['-']:]
        if name == 'su' or _last(options, 'u', 'user') is None:
            shell, script = _last(options, 's', 'shell'), _last(options, 'c', 'command', 'session-command')
            if HOLE.search(shell or ''):
                yield [shell], []
                shell = 'sh'
            rest = [shell or 'sh', *(['-f'] if {'f', 'fast'} & set(options) else ()),
                    *(() if script is None else ('-c', script)), *rest[1:]]
        elif {'c', 'command', 'session-command'} & set(options):
            raise _Unclear('runuser: a script and a user')
        yield rest, []
    elif name in ('set', 'shopt') and any(w in CHANGES and (name == 'shopt' or w in ('braceexpand', 'interactive', 'interactive_comments') or words[n][:1] == '-') or name == 'set' and re.match(r'-[A-Za-z]*[kHi]|\+[A-Za-z]*B', w)
                                          for n, w in enumerate(words[1:count])) or (
            name == 'hash' and any(re.match('-[a-z]*p', w) for w in words) or name == 'fc'):
        raise _Unclear('%s: how the lines after it are read is not known here' % name)
    elif name == 'alias' and any(re.match(r'''[^ \t\n|&;()<>'"\\$`=]+=''', w) for w in words):
        raise _Unclear('alias: which command a name stands for from here on is not known here')
    elif name in STARTS:
        yield from _wrapped(name, words, run)
    elif name in READ_AGAIN and any(re.match(READ_AGAIN[name], w) or HOLE.search(w) for w in words) and _calculated(run, words) and any(
            run.hides(w, name in NAMES) for w in words) or run.hides(words[0] if words else '') or (
            name in ('compgen', 'mapfile', 'readarray') and any(re.match('-[A-Za-z]*C', w) or name == 'compgen' and (
                re.match('-[A-Za-z]*F', w) or any(map(RUNS.search, run.forms(w)))) for w in words)):
        raise _Unclear('%s may run a command that stands in a text' % name)


def _calculated(run, words):
    """Whatever such a command calculates may come from a variable."""
    def named():
        return any(FROM_ELSEWHERE.search(index) for w in words for index, _ in _indexes(run.squared(w)))

    name, gaps = _name(words), [w for w in words[1:] if HOLE.search(w) and not NUMBER.match(run.written(w))]
    if name in ('[', 'test'):                           # where only some comparisons are for numbers
        numbers = any(re.match(READ_AGAIN[name], w) for w in words)
        run.calculates = run.calculates or any(numbers or w in run.loose or w in words[2:3] for w in gaps) or numbers and named()
    elif name in NAMES:
        run.calculates = run.calculates or name == 'unset' and bool(gaps) or named()
        if name in DECLARES or name == 'export':
            if any(re.match('-[A-Za-z]*[aAgGI]', w) for w in words):
                run.twice += ((name, w) for w in gaps)
    else:
        run.calculates = run.calculates or name in ('integer', 'let', '[[') or bool(gaps)
    return True


def _filled(words, sign, run):
    """The words with a gap wherever `sign` stands, because the command that starts them puts something there."""
    if HOLE.search(sign):
        raise _Unclear('where xargs puts its input is only known when it runs')
    return [word.replace(sign, run.hole(sign)) if sign in word else word for word in words]


def _wrapped(name, words, run):
    options, rest = _options(name, words, run)
    if name in ('doas', 'sudo') and {'i', 'login', 's', 'shell'} & set(options) or name == 'chroot':
        run.by_shell = True
    if name == 'command' and {'v', 'V'} & set(options) or name == 'jobs' and 'x' not in options or (
            name in ('sudo', 'doas') and {'e', 'edit', 'l', 'list', 'v', 'validate'} & set(options)):
        return
    split = _last(options, 'S', 'split-string') if name == 'env' else None
    if split is not None:                               # as in the first line of a script
        m = re.fullmatch(r'''(?:[^\s\\$'"#]|[ \t]|'[^'\\]*'|"[^"\\$]*")*''', split)
        if not m or HOLE.search(split):
            raise _Unclear('env: what the signs in -S stand for is not known here')
        run.again(sum(map(len, words)) + len(words))
        parts = re.findall(r'''(?:[^ \t'"]|'[^']*'|"[^"]*")+''', split)
        yield from _wrapped(name, ['env', *(re.sub(r"""'([^']*)'|["]([^"]*)["]""", lambda m: m[1] or m[2] or '', part) for part in parts), *rest], run)
        return
    if name == 'exec' and 'a' in options and _name(rest) == 'busybox':
        raise _Unclear('exec: a program that starts another one for each name')
    env, n = [], int(name == 'env' and rest[:1] == ['-'])       # which is the same as -i
    while name in SETS and n < len(rest) and not run.several(rest[n]) and (m := SETS[name].match(rest[n])):
        env.append((m.group(1), rest[n][m.end():]))
        n += 1
    if name == 'time' and n < len(rest) and re.match(NAME + r'\[', run.written(rest[n])):
        raise _Unclear('time: whether %s sets a variable is not known here' % rest[n])
    rest = rest[n + _table(name)[4]:]
    if any(map(run.several, words[1:len(words) - len(rest) + 1])):
        raise _Several(name)
    if name == 'watch' and not {'x', 'exec'} & set(options):
        rest = ['sh', '-c', ' '.join(rest)]
    if name == 'xargs':
        adds = True
        if re.match('(?:BASH_ENV|ENV|IFS|PS[0-4])$', options.get('process-slot-var', '')):
            raise _Unclear('xargs: a number for a variable that a shell reads as code')
        for option in options:                          # of which the last one counts
            if option in ('I', 'J', 'i', 'replace'):
                rest, adds = _filled(rest, options[option] or '{}', run), False
            adds = adds or option in ('L', 'l', 'max-lines', 'n', 'max-args')
        if rest and adds and (_name(rest) in STARTS or _name(rest) in OTHER_STARTS):
            own = _table(_name(rest))[4] if _name(rest) in STARTS else 0
            rest = [*rest, *(run.hole('{}', True) for _ in range(1 + own))]         # the words that it adds, which may bring the command
    if name == 'sudo' and {'s', 'shell', 'i', 'login'} & set(options):      # whose shell puts in the variables of its words
        rest = [re.sub(r'\$%s' % NAME, lambda m: run.hole(m.group(), True), w) for w in rest if w]
        if any(re.search(r'[\n$]', w) for w in rest):
            raise _Unclear('sudo: a shell reads these words once more')
    if name == 'time' and env and not rest:             # which sets them for the shell itself, where it is a word of its own
        yield [], env
    if rest or name == 'chroot' or name in ('sudo', 'doas') and {'s', 'shell', 'i', 'login'} & set(options):
        yield rest or ['sh', *(['-i'] if name == 'chroot' else ())], env
