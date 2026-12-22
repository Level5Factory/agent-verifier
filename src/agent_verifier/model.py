"""The records that every layer shares. Fixed fields, fixed types, no input or output.

An input is a surface (what kind of thing is looked at) and its parts (the named texts in it). A message is one part.
A change is one part per file, commit message and branch name. A push is one part per ref and per root commit."""
from dataclasses import dataclass, field

SHADOW, WARN, ASK, ENFORCE = 0, 1, 2, 3
LEVELS = ('shadow', 'warn', 'ask', 'enforce')
SURFACES = ('change', 'push', 'message')
KINDS = ('file', 'commit', 'branch', 'message', 'ref', 'root')          # of the parts


def level_number(name):
    """The number of a level's name. ValueError for a name that is no level."""
    if name not in LEVELS:
        raise ValueError('%r is not a level (%s)' % (name, ', '.join(LEVELS)))
    return LEVELS.index(name)


@dataclass(frozen=True, slots=True)
class Part:
    """A named text. `before` is the text it replaces: None when there is none, or when it was not text."""
    name: str
    text: str
    kind: str = 'file'
    before: str | None = None


@dataclass(frozen=True, slots=True)
class Input:
    """What is checked. `tree` holds every path that exists around the parts, and `unread` the parts that are not
    text, so that a check can tell "absent" from "not looked at".

    `still` holds the files that a change leaves alone and some check `needs`, and `still_unread` those that are not
    text. No guard looks at them. Each check gets the ones that it needs itself among its parts and `unread`."""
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


@dataclass(frozen=True, slots=True)
class Finding:
    """One thing wrong: the rule, where, why it holds, and the fix. `level` None takes the level of its check."""
    rule: str
    where: str
    why: str
    fix: str = ''
    line: int = 0
    level: int | None = None

    def key(self):
        return (self.where, self.line, self.rule, self.why, self.fix, -1 if self.level is None else self.level)


@dataclass(slots=True)
class Report:
    """What a suite found. `errors` names each check that could not finish: such a run is never a pass. `ran` counts
    each time that a check looked at an input (under `each`, once for a part), `skipped` the checks that a guard or a gate kept from it, and `other` the ones
    that read other kinds of input."""
    findings: list[Finding] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    ran: int = 0
    skipped: int = 0
    other: int = 0

    def blocks(self, level=ENFORCE):
        return any(f.level >= level for f in self.findings)

    def outcome(self, level=ENFORCE):
        """'fail', 'unchecked' or 'pass'. A run in which a check broke is 'unchecked', and so is one without a check for
        this kind of input: nobody looked, so it is not a pass."""
        if self.blocks(level):
            return 'fail'
        return 'unchecked' if self.errors or not (self.ran or self.skipped) else 'pass'
