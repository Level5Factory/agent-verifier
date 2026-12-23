"""The commands that a line for the shell runs, read as `sh` and `bash` read it, without running anything.

`commands` finds each of them: after `;`, `&&`, `||` and `|`, inside groups, loops and functions, in `$(...)`, backquotes
and `<(...)`, and what another command starts, such as `env`, `sudo`, `xargs`, `find -exec`, `eval` and `sh -c`. It does
not follow what only the run can tell: the value of a variable, a script in a file, what a program prints. A word with
such a gap in it says so. Whatever cannot be read is a `ShellError`, never a guess, and so are the rare ways to write a
line that serve best to hide a command. docs/PROTOCOL.md names the limits."""
import posixpath
import re
import shlex
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

HOLES = range(0xF2000, 0xFFFFE)                         # characters that nobody uses: each stands for one gap in a word
HOLE = re.compile('[%s-%s]' % (chr(HOLES[0]), chr(HOLES[-1])))
TRIES = 100                                             # how often a line may turn out to be something else than it looked like
MOST = 100_000                                          # how many commands a line may have
MOST_TAKES = 1_000_000                                  # and how many all their `takes`
MOST_READ = 2_000_000                                   # how many characters may be read once more, such as those of the scripts in a line
NAME = r'[A-Za-z_][A-Za-z_0-9]*'
BLANK = re.compile(r'[ \t]+')
PLAIN = re.compile(r'''[^ \t\n\\'"$`|&;()<>*?\[{~]+''')
QUOTED = re.compile(r'[^\\"$`]+')
PARTS = re.compile(r',|\.\.')                           # what makes several words of {a,b} or {1..3}
HARMLESS = re.compile(r"'[^'\"}$`\\]*'")
ROUGHLY = re.compile(r'''\\.|'[^']*'|"(?:[^"\\]|\\.)*"|[][()'"]''', re.S)     # brackets and quotes, for who does not look at the rest
SPLIT = re.compile(r"""(?:[^\\'\n#]|\\[^\n]|(?<![ \t\n;|&()<>])(?<!^)#)*""")        # up to the end of a line that goes on, or a sign that may change that
TEST = re.compile(r'\[\[?(?=[ \t\n;]|$)')                 # the commands `[` and `[[`
VARIABLE = re.compile(r'\$(?:%s|[0-9*@#?$!-])' % NAME)
IDENTIFIER = re.compile(NAME)
ASSIGN = re.compile(r'(%s)\+?=' % NAME)
SET = re.compile(r'\+?=')
ENDS = ' \t\n|&;()<>'                                   # what ends a word
RESERVED = re.compile(r'[^ \t\n|&;()<>]+')              # what may be a word of the shell's own, where a command begins
REDIRECT = re.compile(r'(?:[0-9]{1,9}|\{%s\})?(?:<<<|<<-|<<|<>|<&|>>|>&|>\||[<>](?!\())|&>>|&>' % NAME)
MARK = re.compile(r'''(?:\\?[^\0-\x0c\x0e-\x20\x7f|&;()<>'"\\$`]+|'[^\0-\x1f\x7f'\\]+'|"[^\0-\x1f\x7f"\\$`]+")(?=[ \t\n|&;)]|[<>](?!\()|\Z)''')
ANSI = re.compile(r"\$'((?:[^\\']|\\.)*)'", re.S)
ESCAPE = re.compile(r'\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|c(.)|(.))', re.S)
ESCAPED = {'n': '\n', 't': '\t', 'r': '\r', 'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'v': '\v'}
BACKQUOTED = re.compile(r'`((?:[^\\`]|\\.)*)`', re.S)
# Some commands of the shell read their words once more, and run the `b` in 'a[$(b)]' or 'a=($(b))' then.
# For each of them, how one of its words has to begin.
DECLARES = ('declare', 'integer', 'local', 'readonly', 'typeset')
NAMES = {*DECLARES, 'export', 'mapfile', 'printf', 'read', 'readarray', 'unset'}            # which take names of variables, and calculate only those
READ_AGAIN = {**dict.fromkeys((*DECLARES, 'let', 'read', 'shift', 'ulimit', 'unset', 'wait', '[['), ''),
              **dict.fromkeys(('[', 'test'), '-(?:v|eq|ne|lt|le|gt|ge)$'), 'printf': '-v', 'export': '-[A-Za-z]*[aA]'}
HIDDEN = re.compile(r'\$\(|`|[<>]\(|\$\{[ \t\n|]')           # what runs a command, in a text that is read once more
BRINGS = re.compile(r'''(?:\$?\{|\().*(?:(?:\\|'[^']*)(?:`|\$(?![\w@*#?!$-]))|\$(?![\w({@*#?!$'-]))''', re.S)     # a gap that brings it
# Variables whose value is calculated, those whose value a shell reads as code, those of a shell at a prompt, and those that
# change what a name stands for or how a line is read.
COUNTS = re.compile(r'(?:RANDOM|SRANDOM|SECONDS|OPTIND|HISTCMD)$')
EXPANDS = re.compile(r'(?:BASH_ENV|ENV|PS4)$')
PROMPTS = re.compile(r'(?:PS[012]|PROMPT_COMMAND)$')
TAKEN = re.compile(r'BASH_FUNC_|(?:BASH_CMDS|BASH_ALIASES|BASHOPTS|SHELLOPTS)$')
INDEX = re.compile(r'[A-Za-z_0-9](?:\[|\+?=\()')
NAMED = re.compile(r'[-\w]*(?:\[|\+?=\()')               # for a command that takes names, where only the begin counts
# What a gap says itself for the case that a variable has no value, or some: the `a` of ${x:-a}.
DEFAULT = re.compile(r'\$\{(?:[!#]?(?:%s|[0-9]+|[@*#?$!-])(?:\[[^][{}]*(?:\[[^][{}]*\][^][{}]*)*\])?:?[-+=?]([^{}]*)|[^{}]*)\}' % NAME)
SETTING = re.compile(r'\$\{(%s)(?:\[.*?\])?:?=.*\}' % NAME, re.S)
BRACES = re.compile(r'\{([^{}]*)\}')
QUOTES = re.compile(r"""'([^']*)'|\\(.)|"|([$<>]\(.*\)|`.*`|\$(?:%s|[0-9@*#?!$-]))""" % NAME, re.S)
PART = re.compile(r'[!#]?(?:%s|[0-9]+|[@*#?$!-])' % NAME)                             # the name in ${...}
STDIN = re.compile(r'(?:^|[/-])(?:stdin\b|fd/)')          # where a script is what comes in
NUMBER = re.compile(r'(?:\./+)*[0-9]+$')                  # and that after a `cd /dev/fd`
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
CHANGES = {'execfail', 'histexpand', 'interactive_comments', 'keyword'}
# What sets a variable among the words of a command that starts another one. `time` is also a word of the shell's own.
SETS = {'env': re.compile(r'([^=]*)='), 'sudo': re.compile(r'(?!/)([^=]*)='), 'time': ASSIGN}
USER = ('flmpPThV', 'cgGsuw', '', 'fast login pty no-pty preserve-environment help version',
        'command session-command group supp-group shell user whitelist-environment', 0)


class ShellError(ValueError):
    """A line that cannot be read. The message says where and why."""


class _Unclear(ShellError):
    """A line that shells read in different ways, or that this module does not know well enough."""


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
    if '\0' in line or HOLE.search(line):
        raise ShellError('a character that no command has')
    run = _Run()
    try:
        _Reader(line, run, plain).script()
        return run.done()
    except RecursionError:
        raise ShellError('nested too deep') from None
    except ShellError as e:
        raise ShellError(run.written(str(e))) from None         # without the signs that stand for gaps


class _Feed:
    """What a command, or a group of them, can read: the output of the commands at `places`, and `files`, its redirections.
    `shells` are the places of the shells that read their script from there, and `texts` what the redirections hold. `early`
    is a feed for the commands in its words, which get those texts too, at least from some shells. A function has a feed of
    its own, and `calls` are the feeds of the commands that call it."""

    def __init__(self, places=()):
        self.places, self.files, self.shells, self.texts, self.calls = list(places), [], [], [], []
        self.early = None


class _Draft:
    def __init__(self, words, env, files, feeds, by, plain):
        self.words, self.env, self.files, self.feeds, self.by, self.plain = words, env, files, feeds, by, plain


def _by_number(draft):
    """Whether a command reads from something that is open under a number."""
    return any(how.endswith('<&') and to not in ('0', '-') for how, to in draft.files)


class _Run:
    """What the readers of a line and of the scripts inside it share."""

    def __init__(self):
        self.drafts, self.holes, self.failed, self.read = [], [], 0, 0
        self.loose, self.wide = set(), set()            # gaps that may stand for no word or several, and those where the line says which
        self.functions, self.feeds = [], {}             # name and places of each function, and a feed for each name
        self.loops = []                                 # the variable of each `for`, with each of its words
        self.open = []                                  # what stays open: from which place, the feeds that it fills, what it holds, for whom

    def hole(self, written, loose=False, wide=False):
        """A character for a gap that is written so."""
        if len(self.holes) == len(HOLES):
            raise ShellError('too many words that only the run can tell')
        self.holes.append(self.written(written))
        hole = chr(HOLES[len(self.holes) - 1])
        for these, fits in (self.loose, loose), (self.wide, wide):
            if fits:
                these.add(hole)
        return hole

    def open_gap(self, m):
        """The same gap where a script has it outside of quotes, so that it may be no word there, or several."""
        return m.group() if m.group() in self.loose else self.hole(m.group(), True, m.group() in self.wide)

    def is_wide(self, *words):
        """Whether one of the words may be several, and the line itself says which. What the command gets is then another
        one than it looks like."""
        return any(hole in self.wide for word in words for hole in HOLE.findall(word))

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
        return any(BRINGS.match(how) for hole in HOLE.findall(text) if (how := self.written(hole))[0] != '(' or hole not in self.wide)

    def hides(self, word, names=False):
        """Whether a text holds a command that runs if the shell reads it once more, or a gap in it brings one from the line.
        `names` says that the shell only looks at the name with which it begins."""
        if self.brings(word):
            return True
        for word in {word, self.filled(word)}:
            word = _joined(HOLE.sub(lambda m: '[' if self.written(m.group()) == '[' else 'a', word))
            m = NAMED.match(word) if names else INDEX.search(word)
            if m and (HIDDEN.search(word, m.end()) or word[m.end() - 1] == '(' and re.search('[$`]', word)):      # a list is read like a line
                return True
        return False

    def fill(self, words):
        """The words with what the line itself says for their gaps: a value for the case that a variable has none, or the words
        between braces. They may be others then, and more."""
        out = []
        for word in words:
            gaps = HOLE.findall(word)
            if gaps and gaps[-1] in self.wide and self.written(gaps[-1])[0] == '{':
                texts = [_unquoted(text, gaps[-1]) for text in self.braces(word[:-1] + self.written(gaps[-1]))]
            else:
                texts = [HOLE.sub(lambda m: _brought(self.written(m.group()), m.group()), word)] if gaps else [word]
            for text in texts:
                out += text.split() if text != word and self.loose & {*gaps} else [text]
        return out

    def filled(self, word):
        return ' '.join(self.fill([word])) if HOLE.search(word) else word

    def braces(self, text):
        """The words that one with braces stands for."""
        self.again(len(text))
        m = next((m for m in BRACES.finditer(text) if ',' in m[1]), None)
        return [x for part in m[1].split(',') for x in self.braces(text[:m.start()] + part + text[m.end():])] if m else [text]

    def from_input(self, word):
        """Whether a script with this name may be what comes in."""
        gaps, bare = self.loose & {*word}, HOLE.sub('', word)
        return bool(STDIN.search(bare) or STDIN.search(self.written(self.filled(word))) or NUMBER.match(word) or gaps and (
            not bare or any(self.written(gap) in '*?[' for gap in gaps)))

    def add(self, draft):
        """Take a command, and what it starts."""
        place, name = len(self.drafts), _name(draft.words)
        if place == MOST:
            raise ShellError('too many commands')
        if draft.words and (re.match(r'[-=]|[!(),]$', draft.words[0]) or draft.by is not None and draft.words[0] in RESERVED_NAMES):
            raise _Unclear('a command with the name %s' % draft.words[0])
        if draft.by is not None:
            self.again(3 * (len(draft.words) + len(draft.files)))
        self.drafts.append(draft)
        file = draft.words[2 if draft.words[1:2] == ['--'] else 1:][:1]
        if name in SHELLS and _shell(draft.words, self)[1] or name in ('.', 'source') and any(map(self.from_input, file)):
            for feed in draft.feeds:
                feed.shells.append(place)
                for text in feed.texts[:]:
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
        self.again(len(text) + 100)                     # an empty one takes its time too
        if self.is_wide(text):
            raise _Unclear('%s: a script with a word that may be several' % _name(draft.words))
        if self.brings(text):
            raise _Unclear('%s: a script in which a value may bring a command' % _name(draft.words))
        try:
            _Reader(text, self, SHELLS.get(_name(draft.words), draft.plain), place, draft.feeds).script()
        except ShellError as e:
            raise _Unclear('in the script of %s, %s' % (_name(draft.words), e)) from None

    def told(self, feed, text):
        """Read the text that a redirection holds as a script, for each shell that gets its script from there."""
        for feed in (feed, feed.early):
            feed.texts.append(text)
            for place in feed.shells[:]:
                if self.asks(self.drafts[place]):
                    raise _Unclear('the script of a shell that works as at a prompt, which goes on after a mistake')
                self.script(place, text)

    def forget(self, count):
        """Leave only so many of the commands."""
        for feed in {feed for draft in self.drafts[count:] for feed in draft.feeds}:
            feed.shells = [place for place in feed.shells if place < count]
        del self.drafts[count:]
        self.functions = [f for f in self.functions if f[1].stop <= count]
        self.open = [x for x in self.open if x[0] < count]

    def asks(self, draft):
        """Whether it is a shell that works as at a prompt."""
        options = draft.words[1:draft.words.index('--') if '--' in draft.words else None]
        return _name(draft.words) in SHELLS and any(re.match('-[A-Za-z]*i', w) for w in options)

    def look_back(self):
        """What only the whole line can tell: commands that get their input from elsewhere, and variables that are read as code."""
        calls = {}
        for name, places in self.functions:
            calls.setdefault(name, []).append(places)
        for d in self.drafts:
            if _name(d.words) in calls:
                self.feeds[_name(d.words)].calls += d.feeds
        for place, gives, feed, everyone in self.open:  # what comes later writes there, or reads from it
            later = [*range(place + 1, len(self.drafts)), *(n for _, places in self.functions if places.stop <= place for n in places)]
            self.again(len(later))
            for to in gives:
                to.places += later
            for n in later if feed.places else ():
                if everyone or _by_number(self.drafts[n]):
                    self.drafts[n].feeds = feed, *self.drafts[n].feeds
        self.inputs(calls)
        self.variables()
        return calls

    def inputs(self, calls):
        """Refuse a shell whose script comes from a place that only the whole line can tell."""
        feeds = {feed for d in self.drafts for feed in d.feeds}
        readers = {place for feed in feeds for place in feed.shells}
        if not readers:
            return
        texts, trapped = {text for feed in feeds for text in feed.texts}, []
        for n, d in enumerate(self.drafts):
            trapped.append(d.by is not None and (trapped[d.by] or _name(self.drafts[d.by].words) == 'trap'))
            if n in readers and trapped[n]:
                raise _Unclear('trap: a shell reads what comes in where the trap starts it')
            empty = _name(d.words) == 'exec' and not _options('exec', d.words)[1]
            if d.feeds[-1].texts and (empty or any(how[0] == '{' for how, _ in d.files)):
                raise _Unclear('a shell reads what comes in from here on')
        for name in calls:
            if self.feeds[name].shells and (any(feed.texts for feed in self.behind(self.feeds[name])) or texts and name == 'command_not_found_handle'):
                raise _Unclear('%s: a shell in a function reads what the function gets' % name)
        alone = [d for d in map(self.drafts.__getitem__, readers) if not (own := {text for feed in d.feeds for text in feed.texts}) or _by_number(d) and texts - own]
        if any(map(_by_number, (*alone, *(d for d in self.drafts if _name(d.words) in ('', 'exec'))))) or any('fd/' in self.written(w) for d in alone for w in d.words[1:]):
            if any(re.match(r'(?:[1-9]|\{).*<<', how) or how.endswith('<&') and _name(d.words) == 'exec' for d in self.drafts for how, _ in d.files):
                raise _Unclear('a shell reads what comes in under a number')

    def variables(self):
        """Refuse a line that sets a variable so that the shell may run a command in its value."""
        prompt, same, counted, found = any(map(self.asks, self.drafts)), {}, set(), list(self.loops)
        for d in self.drafts:
            found += d.env
            name = _name(d.words)
            words = self.fill(d.words[1:]) if name in NAMES else ()
            if name in ('mapfile', 'printf', 'read', 'readarray'):
                found += ((re.sub(r'^-[a-z]+|\[.*', '', self.written(w), flags=re.S), d) for w in words)
            elif words:
                pairs = [(m[1], w[m.end():]) if (m := ASSIGN.match(w)) else (w, '') for w in words]
                flags = ''.join(w for w in words if w[:1] == '-') + 'i' * (name == 'integer')
                found += pairs
                if name != 'export' and re.search('[in]', flags):
                    counted |= {k for k, _ in pairs}
                    same.update(pairs if 'n' in flags else ())
        found += ((m[1], _brought(m.group(), 'a')) for m in map(SETTING.match, self.holes) if m)
        for name, value in found:
            counts, name = name in counted, same.get(name) or name
            counts = counts or name in counted or COUNTS.match(name)
            expands = EXPANDS.match(name) or prompt and PROMPTS.match(name)
            if not (counts or expands or TAKEN.match(name)):
                continue
            if isinstance(value, _Draft):
                value = ' '.join(value.words if _name(value.words) == 'printf' else (text for feed in value.feeds for text in feed.texts))
                value += re.sub(r'\\(.)', r'\1', value)         # as `read` takes them out
            self.again(len(value))
            if counts and self.hides(value):
                raise _Unclear('a value that is calculated may run a command that stands in a text')
            value = self.filled(value)
            if TAKEN.match(name) or name == 'PROMPT_COMMAND' and prompt or expands and (
                    HIDDEN.search(value) or STDIN.search(value) or name[:2] == 'PS' and re.search(r'\\0?(?:44|50)|\\140|\$$', value)):
                raise _Unclear('%s may run a command that stands in a text' % name)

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
                        left += (m for places in calls[name] for m in places)
            return inner

        out, reads = [], [frozenset(feeds_of(d)) for d in self.drafts]
        for n, d in enumerate(self.drafts):
            feeds = reads[n]
            if feeds not in takes:
                takes[feeds] = count(tuple(sorted(taken(feeds))))
            out.append(Command(tuple(map(self.word, d.words)), tuple((k, self.word(v)) for k, v in d.env), tuple((k, self.word(v)) for k, v in d.files),
                               tuple(m for m in takes[feeds] if m != n) if n in takes[feeds] else takes[feeds], d.by))
        return tuple(out)


class _Reader:
    """Reads one text from its start to its end. What it returns for commands are the places of those whose output leaves."""

    def __init__(self, text, run, plain, by=None, stdin=()):
        self.text, self.run, self.plain, self.by, self.stdin, self.at = text, run, plain, by, stdin, 0
        self.whole, self.joins = 0, []                  # up to where no line goes on in the next one, and where one did
        self.value = 0                                  # where the value begins in the word read last, if that is `a[...]=b`
        self.inside = 0                                 # how many $(...) or <(...) are open
        self.deep = 0                                   # how many ${...} and calculations, since the last $(...)
        self.twice = False                              # whether a ${...} between double quotes is among them
        self.bodies = []                                # the here-documents whose text comes after this line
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
        for feed in self.gives:
            self.run.again(len(out))
            feed.places += out
        out += self.leaves
        self.feed, self.gives, self.leaves, self.stdin = before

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
            if self.inside and self.bodies and self.text[at:self.at] == ';' and re.search(r'[|;]|&&', self.text[self.bodies[0][4]:at]):
                self.blank()
                if self.at < len(self.text) and self.text[self.at] not in '\n)':        # some versions of `bash` make one command of both
                    self.fail('what follows ; is a command of its own for some shells, and not for others', _Unclear)
            if self.sees(')') and ')' not in ends:
                self.fail("')' is not expected")

    def pipeline(self, stdin):
        while (word := self.own()) in ('!', 'time'):
            at = self.at
            self.at += len(word)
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
            if self.feed.files:
                self.add([], [], whole)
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

    def read_for(self, stdin):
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
        self.blank()
        self.take(';')
        return self.body(stdin)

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
            self.take('(')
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
            odd = self.run.hides(self.operand(regex, first)) or odd
            counts = counts or bool(re.fullmatch('-(?:[vR]|eq|ne|lt|le|gt|ge)', self.text[at:self.at]))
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
        m = re.compile(r'%s[ \t]+' % NAME).match(self.text, self.at)
        if m and (self.text.startswith('(', m.end()) or (o := RESERVED.match(self.text, m.end())) and o.group() in self.OWN):
            self.at = m.end()                           # a name can only stand before a group, a loop and the like
        to = _Feed()
        out = self.command((*stdin, to))
        self.run.open.append((len(self.run.drafts) - 1, [to], _Feed(out), False))
        return out

    OWN = {'{': read_group, '[[': read_test, 'case': read_case, 'coproc': read_coproc, 'for': read_for, 'function': read_function,
           'if': read_if, 'select': read_for, 'until': read_while, 'while': read_while}

    # Simple commands

    def simple(self, stdin):
        start, words, env, apart = self.at, [], [], False
        with self.reading(stdin) as (out, whole):
            while True:
                self.blank()
                at = self.at
                if self.redirect():
                    apart = apart or self.plain and self.text[at] == '&'
                    continue
                if self.at == len(self.text) or self.text[self.at] in '|&;\n)' or self.sees('(') and len(words) == 1 and not env and not self.feed.files:
                    break
                if apart:
                    self.fail('what follows &> is a command of its own for some shells, and not for others', _Unclear)
                raw = self.word(words[:1] != ['[['], None if words else ENDS if self.plain or self.feed.files else '')
                if self.text[at] == '{' and '[' in self.text[at:self.at] and self.sees('<', '>'):
                    self.fail('a redirection may run a command that stands in a text', _Unclear)
                if not words and self.text[at:self.at] in RESERVED_NAMES:
                    self.fail('%r is not expected' % raw)
                m = None if words else ASSIGN.match(self.text, at)
                if m:
                    env.append((m.group(1), raw[m.end() - at:]))
                elif self.value:
                    env.append((IDENTIFIER.match(raw).group(), raw[self.value:]))
                else:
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
        signs = [how for how, _ in self.feed.files]
        if _name(words) == 'exec' and not _options('exec', words)[1] or any(how[0] == '{' for how in signs):
            comes = [how for how in signs if '<' in how]
            self.run.open.append((place, self.gives, self.feed if comes else _Feed(), any(how[0] in '0<' for how in comes)))
        for how, text in self.feed.files:
            if how.endswith('<<<'):
                self.run.told(self.feed, text + '\n')
        return [place]

    def redirect(self):
        self.join()
        m, files = REDIRECT.match(self.text, self.at), self.feed.files
        if not m:
            return False
        if self.plain and re.match(r'\{|[0-9]{2}', m.group()):
            self.fail('a name or a number before a redirection that not every shell takes for a part of it', _Unclear)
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
            files.append((m.group(), self.word(False)))
            if m.group().endswith('>&') and re.search(r'''[$<>]\(|`|\$\{.*["'\\].*[(`]''', self.run.filled(files[-1][1]) + self.run.written(files[-1][1])):
                self.fail('a redirection may run a command that stands in a text', _Unclear)
        return True

    def line_end(self):
        """Pass over the end of a line, and over the here-documents that start there."""
        self.at += 1
        bodies, self.bodies = self.bodies, []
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
            self.at = min(m.end() + 1, len(self.text))
            if end == mark:
                joined = _joined(text)                  # `bash` does that first, and other shells not in single quotes
                reader = _Reader(text if self.plain else joined, self.run, self.plain, self.by, stdin)
                reader.deep = 1
                text = reader.quoted(False)
                if self.plain and reader.text != joined:
                    self.fail("a line in the text up to %s that not every shell joins with the next one" % mark, _Unclear)
                feed.places += reader.feed.places
            feed.files[n] = how, text
            self.run.told(feed, text)

    # Words

    def word(self, array=True, apart=None, several=True):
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
                out.append(self.text[self.at + 1:self.at + 2] or c)
                self.at = min(self.at + 2, len(self.text))
            elif c == '$':
                out.append(self.dollar())
            elif c == '`':
                out.append(self.backquoted())
            elif c in '<>' and self.text.startswith('(', self.at + 1):
                out.append(self.process(c))
            elif c == '(' and array and (ASSIGN.fullmatch(self.text, start, self.at) or self.by is not None and ASSIGN.fullmatch(HOLE.sub('a', ''.join(out)))):
                out.append(self.array())
            elif c == '(' and several and not self.plain and sign == self.at and self.text[sign - 1] in '?*+@!' and (apart is None or not self.text.startswith('()', sign)):
                out.append(self.group_in_pattern(False))                    # which `bash` knows after `shopt -s extglob`
            elif c == '[' and apart is not None and IDENTIFIER.fullmatch(self.text, start, self.at):
                at = self.at
                self.squares(apart)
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
        text = ''.join(bare.get(n, ' ') for n in range(brace[1], len(out))) if brace and several else ''
        if (m := PARTS.search(text)) and '}' in text[m.end():]:
            out[brace[1]:] = [self.run.hole(self.text[brace[0]:self.at], True, True)]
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
        start, bodies = self.at, len(self.bodies)
        self.at += 1
        while True:
            self.gap()
            if self.take(')'):
                text = self.text[start:self.at]
                if bodies and '\n' in text or self.inside and re.search(r'\\[;&|()<>]', text):     # where `bash` goes on elsewhere
                    self.fail('a list that not every shell reads in the same way', _Unclear)
                return self.run.hole(text, False, True)
            if self.sees('['):                          # what stands before the value in a=([1]=x) is calculated
                self.squares()
                if self.more() and self.text[self.at] in ENDS:
                    continue
            if self.run.hides('a' + self.word(False), True):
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
        start = self.at
        if self.sees('$(('):
            self.at += 3
            if not self.until('))') or not _closes('()', self.text[start + 3:self.at - 2]):         # `bash` looks at its brackets once more
                self.fail('$(( begins a calculation, and a command in brackets needs a blank between them')
        elif self.sees('$('):
            self.at += 2
            self.feed.places += self.inner(self.stdin)
        elif self.sees('${'):
            self.at += 2
            self.parameter(quoted)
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
            if not re.fullmatch(r'(?!-)[\s\w.,:/=]*', text):
                self.fail("a ' that not every shell reads in the same way", _Unclear)
            return self.run.hole(m.group(), True, True)
        elif self.at == start:
            self.at += 1
            if self.twice and re.compile(r'["\\]+[({[]').match(self.text, self.at):     # `bash` takes out the quotes first
                self.fail('a $ that not every shell reads in the same way', _Unclear)
            if quoted or not self.sees('"'):
                return '$'
            return self.run.hole('$') if self.plain else ''
        text = self.text[start:self.at]
        return self.run.hole(text, not quoted or '@' in text, not quoted and text[1] == '{' and re.search(r'[\s;|&]', text))

    def inner(self, stdin):
        """The commands up to a closing bracket, as the places of those whose output leaves."""
        before, self.bodies, self.deep, self.twice = (self.bodies, self.deep, self.twice), [], 0, False
        self.inside += 1
        out = self.list((')',), stdin, True)
        self.no_bodies()
        self.at += 1
        self.inside -= 1
        self.bodies, self.deep, self.twice = before
        return out

    def process(self, c):
        """`<(...)` or `>(...)`."""
        start, to = self.at, _Feed()
        self.at += 2
        if c == '<':
            self.feed.places += self.inner(self.stdin)
        else:
            self.leaves += self.inner((to,))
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
        self.value_of(quoted)
        self.deep -= 1
        self.twice = before

    def value_of(self, quoted):
        if self.sees(' ', '\t', '\n', '|', '(') or self.plain and not PARAMETER.match(self.text, self.at):
            self.fail('a ${ that not every shell reads in the same way', _Unclear)
        at = self.at
        if m := PART.match(self.text, at):
            self.at = at = m.end()
            if self.sees('['):
                self.squares('}')
                at = self.at
            if self.sees(':') and not self.sees(':-', ':=', ':?', ':+'):        # which the numbers follow in ${a:1:2}
                self.at += 1
                self.until('}')
                return
        how = self.text[at:at + 2]                      # and what follows the name, on which it depends whether a ' quotes
        cuts, puts = how[:1] in ('#', '%'), how[:1] == '/' and not self.plain
        while not self.take('}'):
            c = self.text[self.at:self.at + 1]
            if c == "'" and (cuts or puts):
                self.quote_or_fail(c)
            elif c == "'" and quoted and self.plain and re.match(':?[-+=?]', how):
                self.at += 1
            elif puts and c == '/' and self.at > at + (how == '//'):
                self.at, puts = self.at + 1, False      # what follows is no pattern
            elif quoted and c == "'":                  # between double quotes, some of them quote and some do not
                m = HARMLESS.match(self.text, self.at)
                if not m:
                    self.fail("a ' that not every shell reads in the same way", _Unclear)
                self.at = m.end()
            elif c in ("'", '\\', ''):
                self.quote_or_fail(c)
            elif c in '<>' and self.text.startswith('(', self.at + 1):
                if quoted:                              # that depends on the sign before it, and on the shell
                    self.fail('a %s( that not every shell reads in the same way' % c, _Unclear)
                self.process(c)
            elif m := ANSI.match(self.text, self.at):   # some shells take the $ for a sign of its own here, or the quotes
                apart = r'''[$`()'"\\{}]''' if quoted or self.inside or self.plain else '[$`(]'
                if re.search(apart, _escapes(m.group(1))):
                    self.fail("a ' that not every shell reads in the same way", _Unclear)
                self.at = m.end()
            else:
                self.any(c, quoted)

    def quote_or_fail(self, c):
        end = self.at + 1 if c == '\\' else self.text.find("'", self.at + 1) if c else -1
        if not 0 < end < len(self.text):
            self.fail('a bracket or a quote has no end')
        self.at = end + 1

    def any(self, c, quoted):
        """One sign of a text in which only what the shell puts in matters. A gap that a $ makes comes back."""
        if c == '"':
            self.at += 1
            self.quoted()
        elif c == '$':
            return self.dollar(quoted)
        elif c == '`':
            self.backquoted(quoted)
        else:
            self.at += 1
        return ''

    def until(self, end, apart=''):
        """Pass over a calculation. None if its brackets close, but not with `end`. A sign of `apart` must not stand in it."""
        depth, odd, opening = 0, False, {']': '[', '}': '{'}.get(end, '(')
        self.deep += 1
        while depth or not self.take(end):
            self.join()
            c = self.text[self.at:self.at + 1]
            odd = odd or c != '' and c in apart or c in '<>' and self.sees('<(', '>(')
            if c in ('', '\\', "'"):
                known = HARMLESS.match(self.text, self.at)
                self.quote_or_fail(c)
                odd = odd or (self.text[self.at - 1] in '$`' if c == '\\' else not known or bool(re.search('[][()]', known.group())))
            elif c == '"':
                self.at += 1
                odd = bool(re.search('[$`]', self.quoted())) or odd              # which had a \\ before it
            elif c == '#' and end != ']' and not re.match(r'[\w@}]', self.text[self.at - 1]):
                self.fail('a # that not every shell reads in the same way', _Unclear)
            else:
                depth += (c == opening) - (c == end[0])
                if depth < 0:
                    return None
                odd = self.run.hides(self.any(c, True)) or odd
        self.deep -= 1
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
        before = self.feed, self.gives[:], self.leaves[:], self.stdin, self.bodies[:], self.text, self.whole, self.joins[:], self.deep
        result = how()
        if result is None:
            self.run.failed += 1
            self.at = at
            self.feed, self.gives, self.leaves, self.stdin, self.bodies, self.text, self.whole, self.joins, self.deep = before
            self.run.forget(drafts)
            del self.feed.places[places:]
        return result


def _joined(text):
    """The text with each line that goes on in the next one put together with it."""
    return re.sub(r'\\(.)', lambda m: '' if m[1] == '\n' else m[0], text, flags=re.S)


def _closes(pair, text):
    """Whether the brackets of a text close each other for a reader who knows nothing but quotes."""
    depth = 0
    for m in ROUGHLY.finditer(text):
        depth += (m.group() == pair[0]) - (m.group() == pair[1])
        if depth < 0 or m.group() in ("'", '"'):
            return False
    return not depth


def _unquoted(text, sign):
    """The text without its quotes, and with `sign` for what the shell puts in."""
    return QUOTES.sub(lambda m: sign if m[3] else m[1] or (m[2] if m[2] and m[2] != '\n' else ''), text)


def _brought(gap, sign):
    """What the line itself says for a gap that is written so, such as the `a` of ${x:-a}, or `sign` if it says nothing."""
    if gap[0] == '(':
        return _unquoted(gap[1:-1], sign)
    if gap == '$':                                      # before a ", where it is no sign for some shells
        return ''
    if gap[:2] != '${':
        return sign
    for _ in range(9):                                  # from the inner ones to the outer one
        gap = DEFAULT.sub(lambda m: sign if m[1] is None else m[1], gap)
    return sign if gap[:2] == '${' else _unquoted(gap, sign)


def _escapes(text):
    """What stands between $' and '. Bytes from 128 on make a letter together."""
    return re.sub('[\udc80-\udcff]+', lambda m: m.group().encode('ascii', 'surrogateescape').decode('utf-8', 'surrogateescape'), ESCAPE.sub(_escaped, text))


def _escaped(m):
    for text, base in ((m[1], 16), (m[2], 16), (m[3], 16), (m[4], 8)):
        if text:
            number = int(text, base) & (0xFF if base == 8 else 0x7FFFFFFF)
            if number in HOLES or number >= HOLES[-1] or not number:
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


def _options(name, words):
    """The options of a command as a dict, in the order in which each was set last, and the words after them. Some may come
    after other words: for `su` after any, and for `sudo` after a variable. After -S of `env`, all the words are its rest."""
    flags, valued, attached, long, _ = _table(name)
    options, rest, n = {}, [], 1

    def put(option, value):
        options.pop(option, None)
        options[option] = value

    while n < len(words) and not (name == 'env' and {'S', 'split-string'} & set(options)):
        word = words[n]
        n += 1
        if word == '--':
            break
        if word[:1] != '-' or word == '-':
            rest.append(word)
            if name not in ('su', 'runuser') and not (name == 'sudo' and SETS[name].match(word)):
                break
        elif word.startswith('--'):
            start, is_set, value = word[2:].partition('=')
            fits = [start] if start in long else [x for x in long if x.startswith(start)]
            if len(fits) != 1:
                raise _Unclear('%s: the option %s is not known here' % (name, word))
            if long[fits[0]] and not is_set:
                value, n = ''.join(words[n:n + 1]), n + 1
            put(fits[0], value)
        else:
            for k, letter in enumerate(word[1:], 2):
                if name == 'nice' and letter.isdigit() and not word[1:].isdigit():
                    raise _Unclear('nice: %s may be one option or two' % word)
                if letter in valued:
                    put(letter, word[k:] or ''.join(words[n:n + 1]))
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

    while n < len(words) and words[n][:1] in ('-', '+') and words[n] != '-':
        word = words[n]
        n += 1
        if word == '--':
            break
        single = bash and word[0] == '-' and not short  # after the first short ones, `bash` takes all others with one - for short ones too
        if (long := word.removeprefix('-').removeprefix('-')) in ('rcfile', 'init-file') and (single or word[1:2] == '-'):
            if n < len(words) and (HOLE.search(words[n]) or STDIN.search(words[n])):
                return unknown()
            n += 1
            continue
        if word.startswith('--') or single and long in SHELL_LONG:
            if long not in SHELL_LONG:
                return unknown()
            if long in ('help', 'version'):
                return None, False
            continue
        short = True
        for k, letter in enumerate(word[1:], 2):
            if letter not in known + 'OT' * bash or letter in 'oO' and ''.join(words[n:n + 1]) in CHANGES:
                return unknown()
            script, stdin = script or letter == 'c', stdin or letter == 's'
            if letter == 'o' and word[k:] and not bash and name not in ('ash', 'dash'):
                break                                   # the rest of the word is its value
            n += letter in 'oO'
    if run.is_wide(*words[:n + 1]):
        raise _Unclear('%s: a word that may be several' % words[0])
    if n < len(words) and words[n] == '-':
        n += 1
    if script:                                          # after which some shells read their input too
        return words[n] if n < len(words) else None, stdin and name in ('ash', 'dash', 'sh')
    if n < len(words) and words[n - 1] not in ('-', '--') and HOLE.match(words[n]):
        bare = HOLE.sub('', words[n])                   # as in bash $X -c a, where the gap may be an option, or nothing
        if bare[:1] in ('', '-', '+') and (told := _shell([name, *([bare] if bare else ()), *words[n + 1:]], run, False))[0] is not None:
            return told
    return None, stdin or n >= len(words) or run.from_input(words[n])


def _name(words):
    return posixpath.basename(words[0]) if words else ''


def _last(options, *names):
    """The value of the one of these options that was set last, or None."""
    return ([None] + [value for option, value in options.items() if option in names])[-1]


def _started(words, run):
    """What a command starts by its own words: the words and the variables of each command, or a script and None. That counts
    also what it starts if its gaps are what the line itself says for them, and only then."""
    found = list(_starts(words, run))
    yield from found
    if any(map(HOLE.search, words)) and not HOLE.search(words[0]) and (full := run.fill(words)) != words:
        known = {what if env is None else what[0] for what, env in found if what} | {None for _, env in found if env is None}
        for what, env in _starts(full, run):
            if what and (None if env is None else what[0]) not in known:
                yield what, env


def _starts(words, run):
    """The same with the words as they are."""
    name, count = _name(words), len(words)
    if name == 'set':                                   # what follows its options is only text
        count = 1
        while words[count:] and words[count][:1] in ('-', '+') and words[count] not in ('-', '--'):
            count += 1 + bool(re.match('[-+][A-Za-z]*o$', words[count]))
        count += words[count:count + 1] != ['--']
    elif name == 'trap':
        count = 2 + (words[1:2] == ['--'])
    if name in WHOLE and run.is_wide(*words[:count]):
        raise _Unclear('%s: a word that may be several' % name)
    if name in SHELLS:
        if (script := _shell(words, run)[0]) is not None:
            yield script, None
    elif name == 'eval':
        yield ' '.join(words[2:] if words[1:2] == ['--'] else words[1:]), None
    elif name == 'trap' and len(words) > 2 and words[1] not in ('-', '-l', '-p'):
        yield words[2] if words[1] == '--' else words[1], None
    elif name == 'busybox' and len(words) > 1 and words[1][:1] != '-':
        yield words[1:], []
    elif name == 'find':
        end = 0
        for n, word in enumerate(words):
            if run.is_wide(word) and re.search('-.*(?:exec|ok)|;', run.filled(word), re.S):
                raise _Unclear('find: a word that may be several')
            if n >= end and word in ('-exec', '-execdir', '-ok', '-okdir'):
                ends = (m for m in range(n + 1, len(words)) if words[m] == ';' or words[m] == '+' and words[m - 1] == '{}')
                end = next(ends, len(words))
                yield _filled(words[n + 1:end], '{}', run), []
    elif name in ('su', 'runuser'):
        options, rest = _options(name, words)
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
    elif name in ('set', 'shopt') and any(w in CHANGES and (name == 'shopt' or w[0] == 'i' or words[n][0] == '-') or name == 'set' and re.match('-[A-Za-z]*[kH]', w)
                                          for n, w in enumerate(words[1:count])) or (
            name == 'hash' and any(re.match('-[a-z]*p', w) for w in words) or name == 'fc'):
        raise _Unclear('%s: how the lines after it are read is not known here' % name)
    elif name == 'alias' and any(re.match(r'''[^ \t\n|&;()<>'"\\$`=]+=''', w) for w in words):
        raise _Unclear('alias: which command a name stands for from here on is not known here')
    elif name in STARTS:
        yield from _wrapped(name, words, run)
    elif name in READ_AGAIN and any(re.match(READ_AGAIN[name], w) or HOLE.search(w) for w in words) and any(
            run.hides(w, name in NAMES) for w in words) or run.hides(words[0] if words else '') or (
            name in ('compgen', 'mapfile', 'readarray') and any(re.match('-[A-Za-z]*C', w) or name == 'compgen' and (
                re.match('-[A-Za-z]*F', w) or HIDDEN.search(w)) for w in words)):
        raise _Unclear('%s may run a command that stands in a text' % name)


def _filled(words, sign, run):
    """The words with a gap wherever `sign` stands, because the command that starts them puts something there."""
    if HOLE.search(sign):
        raise _Unclear('where xargs puts its input is only known when it runs')
    return [word.replace(sign, run.hole(sign)) if sign in word else word for word in words]


def _wrapped(name, words, run):
    options, rest = _options(name, words)
    if name == 'command' and {'v', 'V'} & set(options) or name == 'jobs' and 'x' not in options or (
            name in ('sudo', 'doas') and {'e', 'edit', 'l', 'list', 'v', 'validate'} & set(options)):
        return
    split = _last(options, 'S', 'split-string') if name == 'env' else None
    if split is not None:                               # as in the first line of a script
        m = re.fullmatch(r'''(?:[^\s\\$'"#]|[ \t]|'[^'\\]*'|"[^"\\$]*")*''', split)
        if not m or HOLE.search(split):
            raise _Unclear('env: what the signs in -S stand for is not known here')
        yield from _wrapped(name, ['env', *shlex.split(split), *rest], run)
        return
    env, n = [], int(name == 'env' and rest[:1] == ['-'])       # which is the same as -i
    while name in SETS and n < len(rest) and (m := SETS[name].match(rest[n])):
        env.append((m.group(1), rest[n][m.end():]))
        n += 1
    if name == 'time' and n < len(rest) and re.match(NAME + r'\[', run.written(rest[n])):
        raise _Unclear('time: whether %s sets a variable is not known here' % rest[n])
    rest = rest[n + _table(name)[4]:]
    if run.is_wide(*words[:len(words) - len(rest) + 1]):
        raise _Unclear('%s: a word that may be several' % name)
    if name == 'watch' and not {'x', 'exec'} & set(options):
        rest = ['sh', '-c', ' '.join(rest)]
    if name == 'xargs':
        adds = True
        for option in options:                          # of which the last one counts
            if option in ('I', 'J', 'i', 'replace'):
                rest, adds = _filled(rest, options[option] or '{}', run), False
            adds = adds or option in ('L', 'l', 'max-lines', 'n', 'max-args')
        if rest and adds and (_name(rest) in STARTS or _name(rest) in OTHER_STARTS):
            own = _table(_name(rest))[4] if _name(rest) in STARTS else 0
            rest = [*rest, *(run.hole('{}', True) for _ in range(1 + own))]         # the words that it adds, which may bring the command
    if name == 'sudo' and {'s', 'shell', 'i', 'login'} & set(options):      # whose shell puts in the variables of its words
        rest = [re.sub(r'\$%s' % NAME, lambda m: run.hole(m.group(), True), w) for w in rest]
        if any(re.search(r'[\n$]', w) for w in rest):
            raise _Unclear('sudo: a shell reads these words once more')
    if rest or name == 'chroot' or name in ('sudo', 'doas') and {'s', 'shell', 'i', 'login'} & set(options):
        yield rest or ['sh', *(['-i'] if name == 'chroot' else ())], env
