"""Types: what an item of each kind must hold.

The core declares no type. Packs declare them (`Pack.types`), and a type may refine another: a release note is a document
with a version and a date. A refinement keeps every field of its parent and adds its own, so whatever its parent must
hold it must hold too. No input or output."""
import re
from dataclasses import dataclass
from functools import lru_cache


class TypesError(ValueError):
    """Types that do not hold together: a kind declared twice, a parent that is not declared, a cycle, a field
    declared again, or a form that is no pattern."""


@dataclass(frozen=True, slots=True)
class Field:
    """A field of a type: its name, and the form that the item's text must hold, a pattern searched in it. A field
    that is not `required` may be missing."""
    name: str
    form: str
    required: bool = True


@dataclass(frozen=True, slots=True)
class Type:
    """The type of one kind: its fields, and the kind it refines, if any. `by` names who declared it, such as a pack."""
    kind: str
    fields: tuple[Field, ...] = ()
    refines: str = ''
    by: str = ''


@lru_cache(maxsize=1024)
def _form(text):
    return re.compile(text, re.M)


class Types:
    """The types in force, from what packs declare. Raises TypesError when they do not hold together."""

    def __init__(self, declared=()):
        self._of = {}
        for t in declared:
            if not t.kind:
                raise TypesError('a type with no kind (declared by %s)' % (t.by or 'no one named'))
            if t.kind in self._of:
                raise TypesError('the kind %r is declared twice (by %s and %s)' % (t.kind, self._of[t.kind].by or 'no one named',
                                                                                    t.by or 'no one named'))
            self._of[t.kind] = t
        self._fields = {}
        for kind in sorted(self._of):
            self._fields[kind] = self._resolve(kind, ())

    def _resolve(self, kind, seen):
        if kind in self._fields:
            return self._fields[kind]
        if kind in seen:
            raise TypesError('the kinds refine each other in a cycle: %s' % ' -> '.join((*seen, kind)))
        t = self._of[kind]
        inherited = ()
        if t.refines:
            if t.refines not in self._of:
                raise TypesError('%r refines %r, which no type declares' % (kind, t.refines))
            inherited = self._resolve(t.refines, (*seen, kind))
        names = {f.name for f in inherited}
        own = set()
        for f in t.fields:
            try:
                _form(f.form)
            except re.error as e:
                raise TypesError('%s.%s: the form %r is no pattern: %s' % (kind, f.name, f.form, e)) from e
            if f.name in names or f.name in own:
                raise TypesError('%s declares the field %r again; a refinement keeps its parent\'s fields as they are' % (kind, f.name))
            own.add(f.name)
        out = inherited + tuple(t.fields)
        self._fields[kind] = out
        return out

    def kinds(self):
        """Every kind declared, in order of name."""
        return tuple(sorted(self._of))

    def __contains__(self, kind):
        return kind in self._of

    def get(self, kind):
        return self._of.get(kind)

    def parents(self, kind):
        """The kinds that this one refines, nearest first."""
        out = []
        while kind in self._of and self._of[kind].refines:
            kind = self._of[kind].refines
            out.append(kind)
        return tuple(out)

    def fields(self, kind):
        """The fields of a kind: its parents' first, then its own. Empty for a kind no type declares."""
        return self._fields.get(kind, ())

    def missing(self, kind, text):
        """The names of the required fields of a kind that the text does not hold, in the order of `fields`."""
        return tuple(f.name for f in self.fields(kind) if f.required and not _form(f.form).search(text))

    def unknown(self, items):
        """The items that declare a kind no type declares."""
        return tuple(i for i in items if i.kind and i.kind not in self._of)


__all__ = ['Field', 'Type', 'Types', 'TypesError']
