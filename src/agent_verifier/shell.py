"""The commands that a line for the shell runs, read as `sh` and `bash` read it, without running anything.

`commands` finds each of them: after `;`, `&&`, `||` and `|`, inside groups, loops and functions, in `$(...)`, backquotes
and `<(...)`, and what another command starts, such as `env`, `sudo`, `xargs`, `find -exec`, `eval` and `sh -c`. It does
not follow what only the run can tell: the value of a variable, a script in a file, what a program prints. A word with
such a gap in it says so. Whatever cannot be read is a `ShellError`, never a guess."""
import posixpath
import re
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

HOLES = range(0xF0000, 0x110000)                        # characters that nobody uses: each stands for one gap in a word
HOLE = re.compile('[%s-%s]' % (chr(HOLES[0]), chr(HOLES[-1])))
TRIES = 100                                             # how often a line may turn out to be something else than it looked like
MOST = 100_000                                          # how many commands a line may have, and how many all their `takes`
MOST_READ = 2_000_000                                   # how many characters may stand in all the scripts in a line
NAME = r'[A-Za-z_][A-Za-z_0-9]*'
BLANK = re.compile(r'[ \t]+')
PLAIN = re.compile(r'''[^ \t\n\\'"$`|&;()<>*?\[{~]+''')
QUOTED = re.compile(r'[^\\"$`]+')
BRACES = re.compile(r'''\{(?:(?!,|\.\.)[^ \t\n|&;()<>'"\\]|'[^']*'|"[^"]*"|\\.)*(,|\.\.)?''', re.S)
HARMLESS = re.compile(r"'[^'\"}$`\\]*'")
ROUGHLY = re.compile(r'''\\.|'[^']*'|"(?:[^"\\]|\\.)*"|[()'"]''', re.S)       # brackets and quotes, for who does not look at the rest
SPLIT = re.compile(r"""(?:[^\\'\n#]|\\[^\n]|(?<![ \t\n;|&()<>])(?<!^)#)*""")        # up to the end of a line that goes on, or a sign that may change that
TEST = re.compile(r'\[\[?(?=[ \t\n;]|$)')                 # the commands `[` and `[[`
VARIABLE = re.compile(r'\$(?:%s|[0-9*@#?$!-])' % NAME)
ASSIGN = re.compile(r'''(%s)(?:\[[^]$`\\'"]*\])?\+?=''' % NAME)
RESERVED = re.compile(r'[^ \t\n|&;()<>]+')              # what may be a word of the shell's own, where a command begins
REDIRECT = re.compile(r'(?:[0-9]+|\{%s\})?(?:<<<|<<-|<<|<>|<&|>>|>&|>\||[<>](?!\())|&>>|&>' % NAME)
MARK = re.compile(r'''(?:[^ \t\n|&;()<>'"\\]|'[^']*'|"[^"]*"|\\.)+''', re.S)
ANSI = re.compile(r"\$'((?:[^\\']|\\.)*)'", re.S)
ESCAPE = re.compile(r'\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|c(.)|(.))', re.S)
ESCAPED = {'n': '\n', 't': '\t', 'r': '\r', 'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'v': '\v'}
BACKQUOTED = re.compile(r'`((?:[^\\`]|\\.)*)`', re.S)
# Some commands of the shell read their words once more, and run the `b` in 'a[$(b)]' or 'a=($(b))' then.
READ_AGAIN = {'declare', 'let', 'local', 'read', 'readonly', 'typeset', 'unset', 'wait'}
INDEX = re.compile(r'[A-Za-z_0-9](?:\[|\+?=\()')
COUNTED = re.compile(r'[!#]?(?:%s|[0-9@*]+)(?:\[|:(?![-=?+]))' % NAME)       # `${a[` or `${a:`, where a calculation follows
STDIN = re.compile('/dev/stdin|(?:/dev|/proc/self)/fd/[0-9]+')              # where a script is what comes in
LINE = re.compile(r'(?:[^\\\n]|\\.)*(?:\n|\Z)', re.S)      # with those in which it goes on

SHELLS = {**dict.fromkeys(('sh', 'ash', 'dash'), True), **dict.fromkeys(('bash', 'rbash', 'ksh', 'ksh93', 'mksh', 'zsh'), False)}   # whether it is a plain one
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
    'setsid': ('cfwhV', '', '', 'ctty fork wait help version', '', 0),
    'stdbuf': ('', 'ioe', '', 'help version', 'input output error', 0),
    'sudo': ('AbBEeHiKklnNPSsVv', 'aCcDghpRrTtUu', '',
             'askpass background bell edit help set-home login remove-timestamp reset-timestamp list no-update non-interactive '
             'preserve-groups preserve-env stdin shell version validate',
             'auth-type close-from login-class chdir group host prompt chroot role command-timeout type other-user user', 0),
    'time': ('apvqV', 'fo', '', 'append portability verbose quiet help version', 'format output', 0),
    'timeout': ('fpv', 'ks', '', 'foreground preserve-status verbose help version', 'kill-after signal', 1),
    'watch': ('bcCegprtwxhv', 'nqs', 'd', 'beep color no-color differences errexit chgexit precise no-rerun no-title no-wrap exec help version',
              'interval equexit shotsdir', 0),
    'xargs': ('0rtpxo', 'adEILnPsJRS', 'eil',
              'null no-run-if-empty verbose interactive open-tty exit show-limits eof replace max-lines help version',
              'arg-file delimiter max-args max-procs max-chars process-slot-var', 0),
}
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
        """The program without its folder, or '' where only the run can tell."""
        return posixpath.basename(self.words[0]) if self.words and self.words[0].literal else ''


def commands(line, plain=False):
    """Every command that a line, or a whole script, can run, about in the order in which it stands there. `plain` is for a
    line that `sh` gets, which is a smaller shell than `bash` on some systems. Where the two differ, a word is not literal, or
    what either of them would run is found."""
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
    `shells` are the places of the shells that read their script from there."""

    def __init__(self, places=()):
        self.places, self.files, self.shells = list(places), [], []


class _Draft:
    def __init__(self, words, env, files, feeds, by, plain):
        self.words, self.env, self.files, self.feeds, self.by, self.plain = words, env, files, feeds, by, plain


class _Run:
    """What the readers of a line and of the scripts inside it share."""

    def __init__(self):
        self.drafts, self.holes, self.failed, self.read = [], [], 0, 0

    def hole(self, written):
        """A character for a gap that is written so."""
        if len(self.holes) == len(HOLES):
            raise ShellError('too many words that only the run can tell')
        self.holes.append(self.written(written))
        return chr(HOLES[len(self.holes) - 1])

    def written(self, raw):
        return HOLE.sub(lambda m: self.holes[ord(m.group()) - HOLES[0]], raw)

    def word(self, raw):
        word = Word(self.written(raw))
        if HOLE.search(raw):
            word.literal = False
        return word

    def hides(self, word):
        """Whether a text holds a command that runs if the shell reads it once more."""
        word = HOLE.sub(lambda m: '[' if self.written(m.group()) == '[' else '', word)
        m = INDEX.search(word)
        return bool(m) and max(word.rfind('$('), word.rfind('`')) > m.start()

    def add(self, draft):
        """Take a command, and what it starts."""
        place, name = len(self.drafts), _name(draft.words)
        if place == MOST:
            raise ShellError('too many commands')
        self.drafts.append(draft)
        if name in SHELLS and _shell(draft.words) is True or name in ('.', 'source') and any(map(STDIN.fullmatch, draft.words)):
            for feed in draft.feeds:
                feed.shells.append(place)
        for words, env in _started(draft.words, self):
            if env is None:
                self.script(place, words)
            else:
                self.add(_Draft(words, env, draft.files, draft.feeds, place, draft.plain))

    def script(self, place, text):
        """Read a script that the command at `place` runs."""
        draft = self.drafts[place]
        self.read += len(text) + 100                    # an empty one takes its time too
        if self.read > MOST_READ:
            raise ShellError('too much to read')
        try:
            _Reader(text, self, SHELLS.get(_name(draft.words), draft.plain), place, draft.feeds).script()
        except ShellError as e:
            raise _Unclear('in the script of %s, %s' % (_name(draft.words), e)) from None

    def told(self, feed, text):
        """Read the text that a redirection holds as a script, for each shell that gets its script from there."""
        for place in feed.shells[:]:
            self.script(place, text)

    def forget(self, count):
        """Leave only so many of the commands."""
        for feed in {feed for draft in self.drafts[count:] for feed in draft.feeds}:
            feed.shells = [place for place in feed.shells if place < count]
        del self.drafts[count:]

    def done(self):
        started, reach, total = {}, {}, 0
        for n, d in enumerate(self.drafts):
            started.setdefault(d.by, []).append(n)

        def with_started(n):
            yield n
            for m in started.get(n, ()):
                yield from with_started(m)

        def reaching(n):
            nonlocal total
            if n not in reach:
                reach[n], d = set(), self.drafts[n]
                found = set()
                for m in {m for feed in d.feeds for m in feed.places}:
                    found |= {*with_started(m), *reaching(m)}
                reach[n] = found - {n}
                total += len(found)
                if total > MOST:
                    raise ShellError('too many commands that hand something on to each other')
            return reach[n]

        return tuple(Command(tuple(map(self.word, d.words)), tuple((k, self.word(v)) for k, v in d.env),
                             tuple((k, self.word(v)) for k, v in d.files), tuple(sorted(reaching(n))), d.by)
                     for n, d in enumerate(self.drafts))


class _Reader:
    """Reads one text from its start to its end. What it returns for commands are the places of those whose output leaves."""

    def __init__(self, text, run, plain, by=None, stdin=()):
        self.text, self.run, self.plain, self.by, self.stdin, self.at = text, run, plain, by, stdin, 0
        self.whole, self.joins = 0, []                  # up to where no line goes on in the next one, and where one did
        self.flat = 0                                   # up to where no { stands for several words
        self.bodies = []                                # the here-documents whose text comes after this line
        self.feed, self.gives = _Feed(), []             # what goes into the command being read, and the feeds that it fills

    @contextmanager
    def reading(self, stdin):
        """Read a command, or a group of them, that has `stdin` and a feed of its own. It yields the list for its output, and
        what the command can read. What the shell puts into its words has only `stdin`."""
        before, out = (self.feed, self.gives, self.stdin), []
        self.feed, self.gives = _Feed(), []
        self.stdin = stdin
        yield out, (*stdin, self.feed)
        for feed in self.gives:
            feed.places += out
        self.feed, self.gives, self.stdin = before

    # Small steps

    def fail(self, why, kind=ShellError):
        raise kind('line %d: %s' % (self.text.count('\n', 0, self.at) + sum(at <= self.at for at in self.joins) + 1, why))

    def join(self):
        """Take out each backslash before the end of a line, from here on, as the shell does before it looks for words. It is
        for all places but those between single quotes and in a comment, so it stops where one of them may begin."""
        if self.at < self.whole:
            return
        parts, m = [self.text[:self.at]], SPLIT.match(self.text, self.at)
        self.whole = m.end()
        while self.text.startswith('\\\n', m.end()):
            parts.append(m.group())
            self.joins.append(self.whole)
            m = SPLIT.match(self.text, m.end() + 2)
            self.whole += len(m.group())
        if len(parts) > 1:
            self.text = ''.join(parts) + self.text[m.start():]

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
        out = self.list((), self.stdin)
        self.no_bodies()
        return out

    def no_bodies(self):
        if self.bodies:
            self.fail('the text up to %s is missing' % self.bodies[0][2])

    def list(self, ends, stdin):
        """The commands up to one of `ends`, which stays, or up to the end of the text if there are none."""
        out = []
        while True:
            self.gap()
            if self.at == len(self.text):
                if ends:
                    self.fail('%s is missing' % ' or '.join(ends))
                return out
            if self.own() in ends or ends and self.sees(*(e for e in ends if e in (')', ';;'))) or ';;' in ends and self.sees(';&'):
                return out
            out += self.pipeline(stdin)
            while self.take('&&', '||'):
                self.gap()
                out += self.pipeline(stdin)
            if self.own() in ends:                      # as in `if (a) then b; fi`
                return out
            if self.at < len(self.text) and not self.sees('\n', ')', ';;', ';&') and not self.take(';', '&'):
                self.fail('%r is not expected' % self.text[self.at])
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
            if word == 'time' and (self.sees('-') or self.plain and not self.sees('(') and self.own() not in ('!', 'time', *self.OWN)):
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

        if not self.sees('(('):
            return group()
        out = self.tries(group, or_not=True) if self.plain else None
        if out is None and not self.sum():
            out = group()
        return out or []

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
            self.word()
            self.gap()
            if self.own() == 'in':
                self.at += 2
                self.blank()
                while self.at < len(self.text) and not self.sees(';', '\n'):
                    self.word()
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
        self.word()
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
                self.word()
                self.blank()
                if self.take(')'):
                    break
                if not self.take('|'):
                    self.fail("')' is missing")
            out += self.list((';;', 'esac'), stdin)
            self.take(';;&', ';;', ';&')

    def read_test(self, stdin):
        regex = False
        while True:
            self.gap()
            if self.own() == ']]':
                self.at += 2
                return []
            if not regex and not self.sees('<(', '>(') and self.take('(', ')', '<', '>', '&', '|'):
                continue
            at = self.at
            if self.run.hides(self.operand(regex)):
                self.fail('[[ may run a command that stands in a text', _Unclear)
            regex = self.text[at:self.at] == '=~'
            if regex and re.compile(r'[ \t]*#').match(self.text, self.at):
                self.fail('a # that not every shell reads in the same way', _Unclear)

    def operand(self, regex):
        """One word of a test. The brackets of a pattern belong to it, and in a regular expression | does too."""
        start, out = self.at, []
        while True:
            c = self.text[self.at] if self.more() else ''
            if c == '(' and (regex or self.at > start and self.text[self.at - 1] in '?*+@!'):
                out.append(self.group_in_pattern(self.text[start:self.at] == '!'))
            elif c == '|' and regex:
                self.at += 1
            elif self.at == start or c and (c not in ' \t\n|&;()<>' or self.sees('<(', '>(')):
                out.append(self.word(False))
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
        if self.run.hides(re.sub(r'''['"\\]''', '', self.text[start:self.at])):
            self.fail('[[ may run a command that stands in a text', _Unclear)
        return self.run.hole(self.text[start:self.at])

    def read_function(self, stdin):
        self.blank()
        self.word()
        self.blank()
        return self.function(stdin)

    def read_coproc(self, stdin):
        def named():
            if begins():
                return None
            self.word()
            self.blank()
            return True if begins() else None

        def begins():
            return self.own() in self.OWN or self.sees('(')

        self.blank()
        self.tries(named, or_not=True)                  # a name can only stand before a group, a loop and the like
        return self.command(stdin)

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
                if self.at == len(self.text) or self.text[self.at] in '|&;\n)' or self.sees('(') and len(words) == 1:
                    break
                if apart:
                    self.fail('what follows &> is a command of its own for some shells, and not for others', _Unclear)
                raw = self.word()
                if raw[:1] == '{' and self.sees('<', '>') and self.run.hides(raw):
                    self.fail('a redirection may run a command that stands in a text', _Unclear)
                m = None if words else ASSIGN.match(self.text, at)
                if m:
                    env.append((m.group(1), raw[m.end() - at:]))
                else:
                    words.append(raw)
            if self.at == start:
                self.fail('a command is missing')
            if not self.sees('('):
                out += self.add(words, env, whole)
        return out or self.function(stdin)

    def function(self, stdin):
        """The rest of a function after its name. What it holds may run, so it counts."""
        if self.take('('):
            self.blank()
            if not self.take(')'):
                self.fail("')' is missing")
        self.gap()
        return self.command(stdin)

    def add(self, words, env, stdin):
        place = len(self.run.drafts)
        self.run.add(_Draft(words, env, self.feed.files, stdin, self.by, self.plain))
        for how, text in self.feed.files:
            if how.endswith('<<<'):
                self.run.told(self.feed, text)
        return [place]

    def redirect(self):
        self.join()
        m, files = REDIRECT.match(self.text, self.at), self.feed.files
        if not m:
            return False
        self.at = m.end()
        self.blank()
        if m.group().endswith(('<<', '<<-')) and not m.group().endswith('<<<'):
            mark = MARK.match(self.text, self.at)
            if not mark or re.search(r'''\n|\$['"]''', mark.group()):
                self.fail('the word that ends the text is missing, or not the same for every shell', _Unclear)
            self.at = mark.end()
            files.append((m.group(), ''))
            self.bodies.append((self.feed, len(files) - 1, mark.group()))
        else:
            files.append((m.group(), self.word()))
        return True

    def line_end(self):
        """Pass over the end of a line, and over the here-documents that start there."""
        self.at += 1
        bodies, self.bodies = self.bodies, []
        for feed, n, mark in bodies:
            how, end = feed.files[n][0], re.sub(r'''\\(.)|['"]''', r'\1', mark, flags=re.S)
            tabs = '\t*' if how[-1] == '-' else ''
            m = re.compile(r'^%s%s$' % (tabs, re.escape(end)), re.M).search(self.text, self.at)
            if not m:
                self.fail('the text up to %s has no end' % mark)
            text = self.text[self.at:m.end()]
            lines = [x for x in (LINE if end == mark else re.compile('.*\n?')).findall(text) if x]
            if lines[-1] != m.group() or any(re.fullmatch(tabs + re.escape(end), _joined(x).rstrip('\n')) for x in lines if '\\\n' in x):
                self.fail('the text up to %s does not end in the same place for every shell' % mark, _Unclear)
            text = ''.join(x.lstrip('\t') if tabs else x for x in lines[:-1])
            self.at = min(m.end() + 1, len(self.text))
            if end == mark:
                joined = _joined(text)                  # `bash` does that first, and other shells not in single quotes
                reader = _Reader(text if self.plain else joined, self.run, self.plain, self.by, self.stdin)
                text = reader.quoted(False)
                if self.plain and reader.text != joined:
                    self.fail("a line in the text up to %s that not every shell joins with the next one" % mark, _Unclear)
                feed.places += reader.feed.places
            feed.files[n] = how, text
            self.run.told(feed, text)

    # Words

    def word(self, array=True):
        """One word. A gap in it is one character of `HOLES`. `array` says whether it may be `a=(...)`."""
        start, out = self.at, []
        while self.more():
            c = self.text[self.at]
            if m := PLAIN.match(self.text, self.at):
                self.at = m.end()
                out.append(m.group())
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
            elif c == '(' and array and ASSIGN.fullmatch(self.text, start, self.at):
                out.append(self.array())
            elif c in '*?[{~':
                out.append(self.pattern(c, start))
            else:
                break
        if self.at == start:
            self.fail('%s is not expected' % (repr(self.text[start]) if start < len(self.text) else 'the end'))
        return ''.join(out)

    def pattern(self, c, start):
        """A sign that may stand for names or for several words."""
        at, self.at = self.at, self.at + 1
        if at == start and (m := TEST.match(self.text, at)):
            self.at = m.end()
            return m.group()
        if c == '{':
            m = BRACES.match(self.text, at) if at >= self.flat else None
            if m and not m.group(1):                    # so no other { up to there does either
                self.flat = min(m.end(), self.whole)
            if not m or not m.group(1):
                return c
        elif c == '~' and at > start and self.text[at - 1] not in '=:':
            return c
        return self.run.hole(c)

    def array(self):
        start = self.at
        self.at += 1
        while True:
            self.gap()
            if self.take(')'):
                return self.run.hole(self.text[start:self.at])
            if self.run.hides('a' + self.word()):       # what stands before the value in a=([1]=x) is calculated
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
            if not self.until('))') or not _closes(self.text[start + 3:self.at - 2]):       # `bash` looks at its brackets once more
                self.fail('$(( begins a calculation, and a command in brackets needs a blank between them')
        elif self.sees('$('):
            self.at += 2
            self.feed.places += self.inner(self.stdin)
        elif self.sees('${'):
            self.at += 2
            self.parameter(quoted)
        elif self.sees('$['):
            self.at += 2
            self.until(']')
        elif m := VARIABLE.match(self.text, self.at):
            self.at = m.end()
        elif not quoted and self.sees("$'"):
            m = ANSI.match(self.text, self.at)
            if not m:
                self.fail("a ' has no end")
            self.at = m.end()
            if not self.plain:
                return ESCAPE.sub(_escaped, m.group(1))
            if "\\'" in m.group():
                self.fail("a ' that not every shell reads in the same way", _Unclear)
        elif self.at == start:
            self.at += 1
            if quoted or not self.sees('"'):
                return '$'
            return self.run.hole('$') if self.plain else ''
        return self.run.hole(self.text[start:self.at])

    def inner(self, stdin):
        """The commands up to a closing bracket, as the places of those whose output leaves."""
        bodies, self.bodies = self.bodies, []
        out = self.list((')',), stdin)
        self.no_bodies()
        self.at += 1
        self.bodies = bodies
        return out

    def process(self, c):
        """`<(...)` or `>(...)`."""
        start, to = self.at, _Feed()
        self.at += 2
        if c == '<':
            self.feed.places += self.inner(self.stdin)
        else:
            self.inner((to,))
            self.gives.append(to)
        return self.run.hole(self.text[start:self.at])

    def backquoted(self, quoted=False):
        m = BACKQUOTED.match(self.text, self.at)
        if not m:
            self.fail('a ` has no end')
        self.at = m.end()
        text = re.sub(r'\\([$`\\"])' if quoted else r'\\([$`\\])', r'\1', _joined(m.group(1)))
        self.feed.places += _Reader(text, self.run, self.plain, self.by, self.stdin).script()
        return self.run.hole(m.group())

    def parameter(self, quoted):
        """The rest of `${...}`."""
        if self.sees(' ', '\t', '\n', '|'):
            self.fail('${ with a command is not known here', _Unclear)
        counted = COUNTED.match(self.text, self.at)
        while not self.take('}'):
            c = self.text[self.at:self.at + 1]
            if (quoted or counted) and c == "'":        # between double quotes, some of them quote and some do not
                m = HARMLESS.match(self.text, self.at)
                if not m:
                    self.fail("a ' that not every shell reads in the same way", _Unclear)
                self.at = m.end()
            elif c in ("'", '\\', ''):
                self.quote_or_fail(c)
            elif c in '<>' and not quoted and self.text.startswith('(', self.at + 1):
                self.process(c)
            else:
                self.any(c, quoted)

    def quote_or_fail(self, c):
        end = self.at + 1 if c == '\\' else self.text.find("'", self.at + 1) if c else -1
        if not 0 < end < len(self.text):
            self.fail('a bracket or a quote has no end')
        self.at = end + 1

    def any(self, c, quoted):
        """One sign of a text in which only what the shell puts in matters."""
        if c == '"':
            self.at += 1
            self.quoted()
        elif c == '$':
            self.dollar(quoted)
        elif c == '`':
            self.backquoted(quoted)
        else:
            self.at += 1

    def until(self, end):
        """Pass over a calculation. None if its brackets close, but not with `end`."""
        depth, odd = 0, False
        while depth or not self.take(end):
            self.join()
            c = self.text[self.at:self.at + 1]
            if c in ('', '\\', "'"):
                start, known = self.at, HARMLESS.match(self.text, self.at)
                self.quote_or_fail(c)
                odd = odd or c == "'" and (not known or bool(re.search('[()]', self.text[start:self.at])))
                continue
            depth += (c == '(') - (c == ')')
            if depth < 0:
                return None
            self.any(c, True)
        if odd:
            self.fail("a calculation with a ' that not every shell reads in the same way", _Unclear)
        return True

    def sum(self):
        """Pass over a calculation in double brackets, if it is one. One that cannot be read is no command either."""
        def whole():
            self.at += 2
            return self.until('))')
        return self.tries(whole)

    def tries(self, how, or_not=False):
        """What `how` returns, and with `or_not` None if it finds a mistake. With None, nothing of its try is left."""
        if self.run.failed >= TRIES:
            self.fail('too many brackets with more than one meaning', _Unclear)
        at, drafts, places = self.at, len(self.run.drafts), len(self.feed.places)
        before = self.feed, self.gives, self.stdin, self.bodies[:], self.text, self.whole, self.joins[:]
        try:
            result = how()
        except ShellError as e:
            if not or_not or isinstance(e, _Unclear):
                raise
            result = None
        if result is None:
            self.run.failed += 1
            self.at = at
            self.feed, self.gives, self.stdin, self.bodies, self.text, self.whole, self.joins = before
            self.run.forget(drafts)
            del self.feed.places[places:]
        return result


def _joined(text):
    """The text with each line that goes on in the next one put together with it."""
    return re.sub(r'\\(.)', lambda m: '' if m[1] == '\n' else m[0], text, flags=re.S)


def _closes(text):
    """Whether the brackets of a text close each other for a reader who knows nothing but quotes."""
    depth = 0
    for m in ROUGHLY.finditer(text):
        depth += (m.group() == '(') - (m.group() == ')')
        if depth < 0 or m.group() in ("'", '"'):
            return False
    return not depth


def _escaped(m):
    for text, base in ((m[1], 16), (m[2], 16), (m[3], 16), (m[4], 8)):
        if text:
            number = int(text, base) & (0xFF if base == 8 else 0x7FFFFFFF)
            if number in HOLES or number >= HOLES[-1] or not number:
                raise ShellError('a character that no command has')
            return chr(number)
    if m[5]:
        return chr(ord(m[5]) & 0x1F)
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


def _shell(words, sure=True):
    """What a shell is told to run: its script, True if it reads one from its input, or None if that is in a file, or in one if
    these are not options, for which `sure` is False."""
    name, n, script, stdin = _name(words), 1, False, False
    known = 'abefhiklmnprstuvxBCDEHPco' + ('OT' if name in ('sh', 'bash', 'rbash') else '')

    def unknown():
        if sure or any(re.match('[-+][^-]*c', w) for w in words):
            raise _Unclear('%s: the option %s is not known here' % (words[0], word))

    while n < len(words) and words[n][:1] in ('-', '+') and len(words[n]) > 1:
        word = words[n]
        n += 1
        if word == '--':
            break
        if word.startswith('--'):
            if word[2:] in ('rcfile', 'init-file'):
                n += 1
            elif word[2:] not in SHELL_LONG:
                return unknown()
            continue
        for k, letter in enumerate(word[1:], 2):
            if letter not in known:
                return unknown()
            script, stdin = script or letter == 'c', stdin or letter == 's'
            if letter == 'o' and word[k:] and name not in ('sh', 'ash', 'dash', 'bash', 'rbash'):
                break                                   # the rest of the word is its value
            n += letter in 'oO'
    if n < len(words) and words[n] == '-':
        n += 1
    if script:
        return words[n] if n < len(words) else None
    if n < len(words) and words[n - 1] not in ('-', '--') and HOLE.match(words[n]):
        bare = HOLE.sub('', words[n])                   # as in bash $X -c a, where the gap may be an option, or nothing
        if bare[:1] in ('', '-', '+') and isinstance(told := _shell([name, *([bare] if bare else ()), *words[n + 1:]], False), str):
            return told
    return True if stdin or n >= len(words) or STDIN.fullmatch(words[n]) else None


def _name(words):
    return posixpath.basename(words[0]) if words else ''


def _last(options, *names):
    """The value of the one of these options that was set last, or None."""
    return ([None] + [value for option, value in options.items() if option in names])[-1]


def _started(words, run):
    """What a command starts by its own words: the words and the variables of each command, or a script and None."""
    name = _name(words)
    if name in SHELLS:
        if isinstance(told := _shell(words), str):
            yield told, None
    elif name == 'eval':
        yield ' '.join(words[2:] if words[1:2] == ['--'] else words[1:]), None
    elif name == 'trap' and len(words) > 2 and words[1] not in ('-', '-l', '-p'):
        yield words[2] if words[1] == '--' else words[1], None
    elif name == 'busybox' and len(words) > 1:
        yield words[1:], []
    elif name == 'find':
        end = 0
        for n, word in enumerate(words):
            if n >= end and word in ('-exec', '-execdir', '-ok', '-okdir'):
                ends = (m for m in range(n + 1, len(words)) if words[m] == ';' or words[m] == '+' and words[m - 1] == '{}')
                end = next(ends, len(words))
                yield _filled(words[n + 1:end], '{}', run), []
    elif name in ('su', 'runuser'):
        options, rest = _options(name, words)
        rest = rest[rest[:1] == ['-']:]
        if name == 'su' or _last(options, 'u', 'user') is None:
            shell, script = _last(options, 's', 'shell'), _last(options, 'c', 'command', 'session-command')
            rest = [shell if shell and not HOLE.search(shell) else 'sh', *(['-f'] if {'f', 'fast'} & set(options) else ()),
                    *(() if script is None else ('-c', script)), *rest[1:]]
        yield rest, []
    elif name == 'alias' and any(re.match(r'''[^ \t\n|&;()<>'"\\$`=]+=''', w) for w in words):
        raise _Unclear('alias: which command a name stands for from here on is not known here')
    elif name in STARTS:
        yield from _wrapped(name, words, run)
    elif (name in READ_AGAIN or name in ('[', 'test') and '-v' in words or name == 'printf' and any(w.startswith('-v') for w in words)
          ) and any(map(run.hides, words)) or run.hides(words[0] if words else '') or (
            name in ('compgen', 'mapfile', 'readarray') and any(re.match('-[A-Za-z]*C', w) or name == 'compgen' and re.search(r'\$\(|`', w) for w in words)):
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
        if re.search(r'[\\$]', split):
            raise _Unclear('env: what a \\ or a $ stands for in -S is not known here')
        reader, parts = _Reader(split, run, False), []
        reader.blank()
        while reader.at < len(split):
            parts.append(reader.word())
            reader.blank()
        yield from _wrapped(name, ['env', *parts, *rest], run)
        return
    env, n = [], int(name == 'env' and rest[:1] == ['-'])       # which is the same as -i
    while name in SETS and n < len(rest) and (m := SETS[name].match(rest[n])):
        env.append((m.group(1), rest[n][m.end():]))
        n += 1
    rest = rest[n + _table(name)[4]:]
    if name == 'watch' and not {'x', 'exec'} & set(options):
        rest = ['sh', '-c', ' '.join(rest)]
    if name == 'xargs':
        for option in ('I', 'J', 'i', 'replace'):
            if option in options:
                rest = _filled(rest, options[option] or '{}', run)
    if rest or name == 'chroot' or name in ('sudo', 'doas') and {'s', 'shell', 'i', 'login'} & set(options):
        yield rest or ['sh'], env
