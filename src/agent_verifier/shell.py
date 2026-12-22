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
NAME = r'[A-Za-z_][A-Za-z_0-9]*'
BLANK = re.compile(r'(?:[ \t]|\\\n)+')
PLAIN = re.compile(r'''[^ \t\n\\'"$`|&;()<>*?\[{~]+''')
QUOTED = re.compile(r'[^\\"$`]+')
BRACES = re.compile(r'''\{(?:[^ \t\n|&;()<>'"\\]|'[^']*'|"[^"]*"|\\.)*?(?:,|\.\.)''')
HARMLESS = re.compile(r"'[^'\"}$`\\]*'")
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

SHELLS = {'sh': True, 'ash': True, 'dash': True, 'bash': False, 'ksh': False, 'mksh': False, 'zsh': False}      # whether it is a plain one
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
    """What a command, or a group of them, can read: the output of the commands at `places`, and `files`, its redirections."""

    def __init__(self, places=()):
        self.places, self.files = list(places), []


class _Draft:
    def __init__(self, words, env, files, feeds, by, plain):
        self.words, self.env, self.files, self.feeds, self.by, self.plain = words, env, files, feeds, by, plain


class _Run:
    """What the readers of a line and of the scripts inside it share."""

    def __init__(self):
        self.drafts, self.holes, self.failed = [], [], 0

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

    def add(self, draft):
        """Take a command, and what it starts."""
        place = len(self.drafts)
        self.drafts.append(draft)
        for words, env in _started(draft.words, self):
            if env is None:
                self.script(place, words)
            else:
                self.add(_Draft(words, env, draft.files, draft.feeds, place, draft.plain))

    def script(self, place, text):
        """Read a script that the command at `place` runs."""
        draft = self.drafts[place]
        try:
            _Reader(text, self, SHELLS.get(_name(draft.words), draft.plain), place, draft.feeds).script()
        except ShellError as e:
            raise _Unclear('in the script of %s, %s' % (_name(draft.words), e)) from None

    def told(self, files, text):
        """Read the text that a redirection holds as a script, for each shell that gets its script from there."""
        for place, draft in enumerate(self.drafts[:]):
            if any(feed.files is files for feed in draft.feeds) and _name(draft.words) in SHELLS and _shell(draft.words) is True:
                self.script(place, text)

    def done(self):
        started, reach = {}, {}
        for n, d in enumerate(self.drafts):
            started.setdefault(d.by, []).append(n)

        def with_started(n):
            yield n
            for m in started.get(n, ()):
                yield from with_started(m)

        def reaching(n):
            if n not in reach:
                reach[n], d = set(), self.drafts[n]
                found = set()
                for m in {m for feed in d.feeds for m in feed.places}:
                    found |= {*with_started(m), *reaching(m)}
                reach[n] = found - {n}
            return reach[n]

        return tuple(Command(tuple(map(self.word, d.words)), tuple((k, self.word(v)) for k, v in d.env),
                             tuple((k, self.word(v)) for k, v in d.files), tuple(sorted(reaching(n))), d.by)
                     for n, d in enumerate(self.drafts))


class _Reader:
    """Reads one text from its start to its end. What it returns for commands are the places of those whose output leaves."""

    def __init__(self, text, run, plain, by=None, stdin=()):
        self.text, self.run, self.plain, self.by, self.stdin, self.at = text, run, plain, by, stdin, 0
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
        raise kind('line %d: %s' % (self.text.count('\n', 0, self.at) + 1, why))

    def sees(self, *what):
        return self.text.startswith(what, self.at)

    def take(self, *what):
        for w in what:
            if self.text.startswith(w, self.at):
                self.at += len(w)
                return w
        return ''

    def blank(self):
        """Pass over blanks and a comment."""
        if m := BLANK.match(self.text, self.at):
            self.at = m.end()
        if self.sees('#') and (not self.at or self.text[self.at - 1] in ' \t\n;|&()'):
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
            self.blank()
            while self.take('&&', '||'):
                self.gap()
                out += self.pipeline(stdin)
                self.blank()
            if self.own() in ends:                      # as in `if (a) then b; fi`
                return out
            if self.at < len(self.text) and not self.sees('\n', ')', ';;', ';&') and not self.take(';', '&'):
                self.fail('%r is not expected' % self.text[self.at])
            if self.sees(')') and ')' not in ends:
                self.fail("')' is not expected")

    def pipeline(self, stdin):
        while (word := self.own()) in ('!', 'time'):
            self.at += len(word)
            self.blank()
            if word == 'time' and self.own() == '-p':
                self.at += 2
                self.blank()
        out = self.command(stdin)
        self.blank()
        while not self.sees('||') and self.take('|&', '|'):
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
        while True:
            self.gap()
            if self.own() == ']]':
                self.at += 2
                return []
            if self.sees('<(', '>(') or not self.take('(', ')', '<', '>', '&', '|'):
                self.word()

    def read_function(self, stdin):
        self.blank()
        self.word()
        self.blank()
        return self.function(stdin)

    def read_coproc(self, stdin):
        self.blank()
        if m := re.compile(NAME + r'[ \t]+(?=[{(])').match(self.text, self.at):
            self.at = m.end()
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
                self.run.told(self.feed.files, text)
        return [place]

    def redirect(self):
        m, files = REDIRECT.match(self.text, self.at), self.feed.files
        if not m:
            return False
        self.at = m.end()
        self.blank()
        if m.group().endswith(('<<', '<<-')) and not m.group().endswith('<<<'):
            mark = MARK.match(self.text, self.at)
            if not mark or re.search(r'''\$['"]''', mark.group()):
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
            m = re.compile(r'^%s%s$' % ('\t*' if how[-1] == '-' else '', re.escape(end)), re.M).search(self.text, self.at)
            if not m:
                self.fail('the text up to %s has no end' % mark)
            text = self.text[self.at:m.start()]
            self.at = min(m.end() + 1, len(self.text))
            if how[-1] == '-':
                text = re.sub(r'^\t+', '', text, flags=re.M)
            if end == mark:
                reader = _Reader(text, self.run, self.plain, self.by, self.stdin)
                text = reader.quoted(False)
                feed.places += reader.feed.places
            feed.files[n] = how, text
            self.run.told(feed.files, text)

    # Words

    def word(self):
        """One word. A gap in it is one character of `HOLES`."""
        start, out = self.at, []
        while self.at < len(self.text):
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
                if not self.sees('\\\n'):
                    out.append(self.text[self.at + 1:self.at + 2] or c)
                self.at = min(self.at + 2, len(self.text))
            elif c == '$':
                out.append(self.dollar())
            elif c == '`':
                out.append(self.backquoted())
            elif c in '<>' and self.text.startswith('(', self.at + 1):
                out.append(self.process(c))
            elif c == '(' and ASSIGN.fullmatch(self.text, start, self.at):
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
        if c == '{' and not BRACES.match(self.text, at) or c == '~' and at > start and self.text[at - 1] not in '=:':
            return c
        return self.run.hole(c)

    def array(self):
        start = self.at
        self.at += 1
        while True:
            self.gap()
            if self.take(')'):
                return self.run.hole(self.text[start:self.at])
            self.word()

    def quoted(self, ends=True):
        """The rest of a text in double quotes, or a here-document, which has no end."""
        out = []
        while self.at < len(self.text):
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
                out.append('' if after == '\n' else after if after and after in ('$`\\"' if ends else '$`\\') else c + after)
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
            if not self.until('))'):                    # `bash` looks for its end in a way of its own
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
        text = re.sub(r'\\([$`\\"])' if quoted else r'\\([$`\\])', r'\1', m.group(1))
        self.feed.places += _Reader(text, self.run, self.plain, self.by, self.stdin).script()
        return self.run.hole(m.group())

    def parameter(self, quoted):
        """The rest of `${...}`."""
        if self.sees(' ', '\t', '\n', '|'):
            self.fail('${ with a command is not known here', _Unclear)
        while not self.take('}'):
            c = self.text[self.at:self.at + 1]
            if quoted and c == "'":                     # between double quotes, some of them quote and some do not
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
        depth = 0
        while depth or not self.take(end):
            c = self.text[self.at:self.at + 1]
            if c == '' or c == '\\':
                self.quote_or_fail(c)
                continue
            depth += (c == '(') - (c == ')')
            if depth < 0:
                return None
            self.any(c, True)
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
        before = self.feed, self.gives, self.stdin, self.bodies
        try:
            result = how()
        except ShellError as e:
            if not or_not or isinstance(e, _Unclear):
                raise
            result = None
        if result is None:
            self.run.failed += 1
            self.at = at
            self.feed, self.gives, self.stdin, self.bodies = before
            del self.run.drafts[drafts:], self.feed.places[places:]
        return result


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


def _options(name, words, mixed=False):
    """The options of a command as a dict, and the words after them. `mixed` says that options may come after other words."""
    flags, valued, attached, long, _ = _table(name)
    options, rest, n = {}, [], 1
    while n < len(words):
        word = words[n]
        n += 1
        if word == '--':
            break
        if word[:1] != '-' or word == '-':
            rest.append(word)
            if not mixed:
                break
        elif word.startswith('--'):
            start, is_set, value = word[2:].partition('=')
            fits = [start] if start in long else [x for x in long if x.startswith(start)]
            if len(fits) != 1:
                raise _Unclear('%s: the option %s is not known here' % (name, word))
            if long[fits[0]] and not is_set:
                value, n = ''.join(words[n:n + 1]), n + 1
            options[fits[0]] = value
        else:
            for k, letter in enumerate(word[1:], 2):
                if letter in valued:
                    options[letter] = word[k:] or ''.join(words[n:n + 1])
                    n += not word[k:]
                    break
                if letter in attached:
                    break
                if letter not in flags:
                    raise _Unclear('%s: the option %s is not known here' % (name, word))
                options[letter] = ''
    return options, rest + words[n:]


def _shell(words):
    """What a shell is told to run: its script, True if it reads one from its input, or None if that is in a file."""
    n, script, stdin = 1, False, False
    while n < len(words) and words[n][:1] in ('-', '+') and len(words[n]) > 1:
        word = words[n]
        n += 1
        if word == '--':
            break
        if word.startswith('--'):
            if word[2:] in ('rcfile', 'init-file'):
                n += 1
            elif word[2:] not in SHELL_LONG:
                raise _Unclear('%s: the option %s is not known here' % (words[0], word))
            continue
        for letter in word[1:]:
            if not (letter.isascii() and letter.isalpha()):
                raise _Unclear('%s: the option %s is not known here' % (words[0], word))
            script, stdin = script or letter == 'c' and word[0] == '-', stdin or letter == 's'
            n += letter in 'oO'
    if n < len(words) and words[n] == '-':
        n += 1
    if script:
        return words[n] if n < len(words) else None
    return True if stdin or n >= len(words) or words[n] == '/dev/stdin' else None


def _name(words):
    return posixpath.basename(words[0]) if words else ''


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
        for n, word in enumerate(words):
            if word in ('-exec', '-execdir', '-ok', '-okdir'):
                ends = (m for m in range(n + 1, len(words)) if words[m] == ';' or words[m] == '+' and words[m - 1] == '{}')
                yield words[n + 1:next(ends, len(words))], []
    elif name in ('su', 'runuser'):
        direct = name == 'runuser' and any(re.match('-u|--u', w) for w in words)
        options, rest = _options(name, words, mixed=not direct)
        script = options.get('c', options.get('command', options.get('session-command')))
        rest = rest if direct else rest[1 + (rest[:1] == ['-']):]
        yield rest if direct else ['sh', *rest] if script is None else ['sh', '-c', script, *rest], []
    elif name in STARTS:
        yield from _wrapped(name, words, run)


def _wrapped(name, words, run):
    options, rest = _options(name, words)
    if name == 'command' and {'v', 'V'} & set(options) or name in ('sudo', 'doas') and {'e', 'edit', 'l', 'list', 'v', 'validate'} & set(options):
        return
    split = options.get('S', options.get('split-string')) if name == 'env' else None
    if split is not None:                               # as in the first line of a script
        reader, parts = _Reader(split, run, False), []
        reader.blank()
        while reader.at < len(split):
            parts.append(reader.word())
            reader.blank()
        yield from _wrapped(name, ['env', *parts, *rest], run)
        return
    env = []
    if name == 'env' and rest[:1] == ['-']:              # the same as -i
        rest = rest[1:]
    while name in ('env', 'sudo', 'doas') and rest and (m := re.match(r'([^=]*)=', rest[0])):
        env.append((m.group(1), rest[0][m.end():]))
        rest = rest[1:]
    rest = rest[_table(name)[4]:]
    if name == 'watch' and not {'x', 'exec'} & set(options):
        rest = ['sh', '-c', ' '.join(rest)]
    if rest or name == 'chroot' or name in ('sudo', 'doas') and {'s', 'shell', 'i', 'login'} & set(options):
        yield rest or ['sh'], env
