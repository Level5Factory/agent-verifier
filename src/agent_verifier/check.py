"""The one interface that every check has."""
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from agent_verifier.match import idle
from agent_verifier.model import LEVELS, SURFACES, WARN, Finding, Input

COSTS = ('structural', 'textual', 'stateful', 'networked')


@dataclass(frozen=True, slots=True)
class Check:
    """A check: `run` takes an input and gives its findings, with no input or output of its own.

    `reads` names the surfaces it applies to. `needs` holds patterns of files it must see even where a change leaves
    them alone. They come to this check alone, as parts whose `before` equals their text. `provenance` says where the rule comes
    from. `alone` says that it judges each part by itself. Only then does it get a push that comes in pieces, because what it
    compares could lie in another piece. `notes` names the notes of git that it looks at, such as `leaks/reader` for
    refs/notes/leaks/reader. `hide` gives texts back without what may not be printed: what other packs say goes through it. `state`
    says that it judges the files as they stand, and not what a change does to them. Only of such a check can anybody tell which
    findings were there before the change, by asking it about the files as they were."""
    name: str
    run: Callable[[Input], Iterable[Finding]]
    reads: frozenset[str]
    level: int = WARN
    cost: str = 'textual'
    needs: tuple[str, ...] = ()
    provenance: str = ''
    alone: bool = False
    notes: tuple[str, ...] = ()
    hide: Callable[[Sequence[str]], Sequence[str]] | None = None
    state: bool = False

    def __post_init__(self):
        if self.cost not in COSTS:
            raise ValueError('%s: %r is not a cost class (%s)' % (self.name, self.cost, ', '.join(COSTS)))
        if isinstance(self.reads, str) or not self.reads:
            raise ValueError('%s: reads must be a set of surfaces' % self.name)
        if self.level not in range(len(LEVELS)):
            raise ValueError('%s: %r is not a level' % (self.name, self.level))
        if isinstance(self.needs, str):
            raise ValueError('%s: needs must be a tuple of patterns' % self.name)
        if isinstance(self.notes, str) or not all(self.notes):
            raise ValueError('%s: notes must be a tuple of names' % self.name)
        if idle(self.needs):                            # the check would not be told that the file never comes
            raise ValueError('%s: needs %s, which matches no file (write AGENTS.md, or folder/**)' % (self.name, ', '.join(idle(self.needs))))
        odd = sorted(set(self.reads) - set(SURFACES))
        if odd:                                         # it would never run, and nobody would notice
            raise ValueError('%s: %s is no surface (%s)' % (self.name, ', '.join(odd), ', '.join(SURFACES)))


def told(e):
    """An exception as text. One whose text cannot be made is still named: its fault must not become ours."""
    try:
        return '%s: %s' % (type(e).__name__, e)
    except Exception:
        return '%s, whose text cannot be made' % type(e).__name__
