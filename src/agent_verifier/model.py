"""The records that every layer shares. Fixed fields, fixed types, no input or output.

An input is a surface (what kind of thing is looked at) and its parts (the named texts in it). A message is one part.
A change is one part per file, commit message and branch name. A push is one part per ref and per root commit. A tool
call is one part per value in the tool's input and, once it ran, in its output.

The surface `commits` is what a push sends, commit by commit, or all that a repository has ever kept: what one commit adds
is there though a later one takes it out. It has a part for each version of a file (`data` where it is no text), message (of
a commit or of a tag with one), person (who made it: `name <address> +0200`), other line of its header, and name of a branch
or tag. A change that several commits make alike comes once, with the last of them."""
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

SHADOW, WARN, ASK, ENFORCE = 0, 1, 2, 3
LEVELS = ('shadow', 'warn', 'ask', 'enforce')
SURFACES = ('change', 'push', 'message', 'tool', 'commits')
KINDS = ('file', 'commit', 'branch', 'message', 'ref', 'root', 'input', 'output', 'data', 'person', 'header')               # of the parts
# The kinds of tools, and what a tool of each is to do. All but `other` are the words of an open standard, Agent Plugins 1.1
# (docs/PROTOCOL.md, section 2), so that they mean the same for every agent.
PROFILES = {'shell': {'command': str}, 'file.read': {'path': str}, 'file.modify': {'operations': list}, 'web.fetch': {'url': str},
            'web.search': {'queries': list}, 'mcp': {'name': str, 'arguments': dict}, 'other': {}}
SUMMED = re.compile('(.+)_(?:[01][0-9a-z]{6}|[0-9a-f]{12})')                    # a name with a sum after it, in the two forms that we know


def level_number(name):
    """The number of a level's name. ValueError for a name that is no level."""
    if name not in LEVELS:
        raise ValueError('%r is not a level (%s)' % (name, ', '.join(LEVELS)))
    return LEVELS.index(name)


@dataclass(frozen=True, slots=True)
class Part:
    """A named text. `before` is the text it replaces: None when there is none, or when it was not text. On the surface
    `commits`, `commit` is the full id of the commit or the tag that it comes from, or that the name of a branch or tag stands
    for. `before` then holds the texts from all parents of a merge, and is empty where the old file was too large to read. Of a
    message, `commit` is the id that git gives such a text, where a check looks at notes."""
    name: str
    text: str
    kind: str = 'file'
    before: str | None = None
    commit: str = ''


@dataclass(frozen=True, slots=True)
class Profile:
    """What kind of tool it is and what it is to do, in words that are the same for every agent: `shell` with its `command`. `given`
    is None when the harness knows the kind alone."""
    name: str
    given: Mapping[str, Any] | None = field(default_factory=dict, hash=False)


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A tool that an agent calls, by the name that its harness gives it. `failed` is None before the tool ran, and when
    the harness does not say. `profile` is None when it does not say what kind of tool it is. What goes into the tool and
    what comes out are the parts of the input."""
    name: str
    failed: bool | None = None
    profile: Profile | None = None

    def kind(self):
        """The name of its profile. ValueError if nobody knows it: to take it for another kind would pass over a check."""
        if self.profile is None:
            raise ValueError('the event does not say what kind of tool %s is (tool.profile)' % self.name)
        return self.profile.name

    def given(self, kind):
        """What a tool of this kind is to do, such as {'command': ...} for `shell`, and None for a tool of another kind. ValueError
        if nobody knows it."""
        if self.kind() != kind:
            return None
        if self.profile.given is None:
            raise ValueError('the event does not say what %s is to do (tool.profile.input)' % self.name)
        return self.profile.given

    def mcp(self, name):
        """What the tool `name` of an MCP server is to do, and None if this is another tool. It takes `name` as the server
        writes it. Some harnesses write `_` for its other signs, put the server's name before it or a sum after it, and cut the
        end if all of that is long, which means over 60 signs. Two such names that begin alike are then the same here."""
        given = self.given('mcp')
        if given is None:
            return None
        want, have = (re.sub('[^A-Za-z0-9]', '_', x) for x in (name, given['name']))
        begin = m[1] if (m := SUMMED.fullmatch(have)) else ''
        same = any(('__' + x).endswith('__' + want) for x in (have, begin) if x) or len(self.name) > 60 and any(
            x and want.startswith(x) for x in (begin, begin.rpartition('__')[2]))
        return given['arguments'] if same else None


@dataclass(frozen=True, slots=True)
class Prompt:
    """An instruction that the agent was given and that is in force. `context` says what it is for, `kind` is a word of its
    author's, and `rule` names the check that enforces it, if there is one."""
    id: str
    text: str = ''
    title: str = ''
    source: str = ''
    lines: tuple[int, ...] = ()
    digest: str = ''
    context: Mapping[str, tuple[str, ...]] = field(default_factory=dict, hash=False)
    kind: str = ''
    rule: str = ''


@dataclass(frozen=True, slots=True)
class Input:
    """What is checked. `tree` holds every path that exists around the parts, and `unread` the parts that are not
    text, so that a check can tell "absent" from "not looked at".

    `still` holds the files that a change leaves alone and some check `needs`, and `still_unread` those that are not
    text. No guard looks at them. Each check gets the ones that it needs itself among its parts and `unread`.

    `tool` is the call that the surface `tool` is about. `role` says who wrote a message, `context` what the agent works on,
    such as its stage or its task, and `prompts` which instructions it has. A harness gives them (docs/PROTOCOL.md).

    On the surface `commits`, `tree` holds only the paths that these commits change, and `to` is the address that they go to,
    without a password in it. What is too large to hold at once comes as several inputs, and each of them is a `piece`, for the
    checks that are `alone`.

    `was` says how the files of a change were before it. Only a suite with `new` asks for it, and no check needs to look at it.

    `notes` holds what git's notes say of these commits, tags and messages, as id -> ((name, text), ...). They stay in the
    clone. Only the notes that some check names are there."""
    surface: str
    parts: tuple[Part, ...] = ()
    event: str = ''
    session: str = ''
    source: str = ''
    time_ns: int = 0
    tree: frozenset[str] = frozenset()
    unread: tuple[str, ...] = ()
    still: tuple[Part, ...] = ()
    still_unread: tuple[str, ...] = ()
    tool: ToolCall | None = None
    role: str = ''
    context: Mapping[str, tuple[str, ...]] = field(default_factory=dict, hash=False)
    prompts: tuple[Prompt, ...] = ()
    to: str = ''
    piece: bool = False
    notes: Mapping[str, tuple[tuple[str, str], ...]] = field(default_factory=dict, hash=False)
    was: 'Before | None' = field(default=None, hash=False, repr=False)


@dataclass(frozen=True, slots=True)
class Before:
    """How the files of a change were before it. `rest` has the old tree, the files that the change leaves alone and no part. `parts` has
    each old text by its name, `files` the path of each file, and `changed` those that the change touches."""
    rest: Input
    parts: Mapping[str, Part]
    files: frozenset[str]
    changed: frozenset[str]

    def of(self, i):
        """The files of this input as they were. Each text is the one that it replaces, as nobody had changed it then."""
        names = dict.fromkeys([*(p.name for p in i.parts if p.kind == 'file'), *i.unread])
        there = [name for name in names if name in self.files]
        return replace(self.rest, parts=tuple(self.parts[name] for name in there if name in self.parts),
                       unread=tuple(name for name in there if name not in self.parts))


@dataclass(frozen=True, slots=True)
class Finding:
    """One thing wrong: the rule, where, why it holds, and the fix. `level` None takes the level of its check. `hides` is a
    name that must not be printed, such as that of a file: the command leaves it out of all that it says. `words` are parts
    of the text that no other check may quote. `about` is all of the text that this is about, such as a
    sentence, if the check says it of each such text, whatever else it finds. Only a finding that has it, and a line, can be an old one,
    which `new` leaves out."""
    rule: str
    where: str
    why: str
    fix: str = ''
    line: int = 0
    level: int | None = None
    hides: str = ''
    words: tuple[str, ...] = ()
    about: str = field(default='', compare=False)       # two that print the same are one, whatever text they are about

    def key(self):
        return (self.where, self.line, self.rule, self.why, self.fix, -1 if self.level is None else self.level, self.hides, self.words)


@dataclass(slots=True)
class Report:
    """What a suite found. `errors` names each check that could not finish: such a run is never a pass. `ran` counts
    each time that a check looked at an input (under `each`, once for a part), `skipped` the checks that a guard or a gate kept from it, `other` the ones
    that read other kinds of input, and `known` holds the findings that `new` leaves out. `hide` has the name of each check in the
    suite that hides something, and how."""
    findings: list[Finding] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    ran: int = 0
    skipped: int = 0
    other: int = 0
    known: list[Finding] = field(default_factory=list)
    hide: tuple[tuple[str, Callable[[Sequence[str]], Sequence[str]]], ...] = ()

    def blocks(self, level=ENFORCE):
        return any(f.level >= level for f in self.findings)

    def outcome(self, level=ENFORCE):
        """'fail', 'unchecked' or 'pass'. A run in which a check broke is 'unchecked', and so is one without a check for
        this kind of input: nobody looked, so it is not a pass."""
        if self.blocks(level):
            return 'fail'
        return 'unchecked' if self.errors or not (self.ran or self.skipped) else 'pass'
