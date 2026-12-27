"""What the command says that a hook of git runs under. Where nothing is to be pushed, git tells its hook just that much: nothing. The
same comes to a hook in which another command has read the lines of git before."""
import os
import re
import subprocess
from dataclasses import dataclass, field

ABOVE = 8                               # how many programs can stand between git and this one, such as a shell
MODES = ('--all', '--branches', '--mirror', '--tags', '--follow-tags', '--prune', '--delete')          # which refs go out
TAKEN_BACK = {'--no-tags': '--tags', '--no-follow-tags': '--follow-tags'}                     # what stands last counts
VALUE = re.compile(r'-[vqnfu46]*o|--(?:pu[a-z-]*|repo|receive-pack|exec)')           # what takes the next word too. No other name starts with `pu`
TEXT, WITH = re.compile(r'-[vqnfu46]*o|--pu[a-z-]*'), re.compile(r'(?s)(?:-[vqnfu46]*o|--pu[a-z-]*=)(.+)')              # of an option, and both in one
OTHERS = re.compile(r'-[vqnfu46]+|-[vqnfu46]*o.+|--(?:pu[a-z-]*|repo|receive-pack|exec|signed|force-with-lease|recurse-submodules)=.*|--(?:no-)?'
                    r'(?:verbose|quiet|dry-run|force|force-with-lease|force-if-includes|set-upstream|progress|thin|atomic|signed|porcelain|verify|recurse-submodules)|'
                    r'--ipv[46]', re.S)
FREE = re.compile(r'--(?:rep|rec|e)[a-z-]*(?:=.*)?')      # what can hold a space, beside the text of an option
BEFORE = re.compile(r'-[cC]|--(?:git-dir|work-tree|namespace|config-env|attr-source)')          # what takes the next word before the name of a command


@dataclass(frozen=True, slots=True)
class Push:
    """What a `git push` names: the refs as they were typed, which of `MODES` it has, the texts of its options, and whether that is
    `sure`, as nothing else in the command can send something."""
    refs: tuple[str, ...]
    modes: frozenset[str] = field(default_factory=frozenset)
    options: tuple[str, ...] = ()
    sure: bool = True


def _program(number):
    """(its words, whether each is one of its own, the number of the one above it) for a program that runs, or None where the system does
    not tell that."""
    try:                                                # as Linux has it
        with open('/proc/%d/cmdline' % number, 'rb') as f:
            words = os.fsdecode(f.read()).split('\0')[:-1]
        with open('/proc/%d/stat' % number, 'rb') as f:
            return words, True, int(f.read().rpartition(b')')[2].split()[1])
    except (OSError, ValueError, IndexError):
        pass
    try:                                                # others give the words in one line, so one with a space becomes two
        row = subprocess.run(['ps', '-ww', '-o', 'ppid=', '-o', 'args=', '-p', str(number)], capture_output=True).stdout
        above, *words = os.fsdecode(row).split()
        return words, False, int(above)
    except (OSError, ValueError):
        return None


def _pushes(words):
    """The words behind `git push`, or None for another command of git, such as a name that a setting gives to a push of its own."""
    rest = iter(words[1:])
    for word in rest:
        if BEFORE.fullmatch(word):
            next(rest, None)
        elif not word.startswith('-'):
            return list(rest) if word == 'push' else None
    return None


def push():
    """The `git push` that this program runs under, or None where there is no git above it, or the system does not tell."""
    number = os.getppid()
    for _ in range(ABOVE):
        found = _program(number)
        if not found:
            break
        words, single, number = found
        if words and re.fullmatch(r'git(?:\.exe)?', os.path.basename(words[0])):
            words = _pushes(words)
            if words is None:                           # it can be a push by another name
                return Push((), sure=False)
            if single:
                return parsed(words)
            # nobody knows where the text of an option ends, so all that follows can be a part of it
            for n, word in enumerate(words):
                if TEXT.fullmatch(word) or WITH.fullmatch(word):
                    first = WITH.fullmatch(word)
                    return Push((), options=(' '.join([*([first[1]] if first else []), *words[n + 1:]]),), sure=False)
            return Push((), sure=False) if any(FREE.fullmatch(x) for x in words) else parsed(words)
    return None


def parsed(words):
    """The same from the words behind `git push`. It is not sure where one of them is not known here."""
    plain, modes, options, rest, named, sure = [], set(), [], iter(words), False, True
    for word in rest:
        if word == '--':
            plain += rest
        elif VALUE.fullmatch(word):
            named |= word == '--repo'
            text = next(rest, '')
            options += [text] if TEXT.fullmatch(word) else []
        elif word in MODES or word == '-d':
            modes.add('--delete' if word == '-d' else word)
        elif word in TAKEN_BACK:
            modes.discard(TAKEN_BACK[word])
        elif OTHERS.fullmatch(word):
            named |= word.startswith('--repo=')
            options += [WITH.fullmatch(word)[1]] if WITH.fullmatch(word) else []
        elif word.startswith('-'):
            sure = False
        else:
            plain.append(word)
    refs, rest = [], iter(plain[1:])
    for word in rest:
        refs.append('refs/tags/' + next(rest, '') if word == 'tag' else word)
    # beside --repo, git takes the first word for the place all the same
    return Push(tuple(refs), frozenset(modes), tuple(options), sure and not (named and plain))
