"""Packs: how checks from outside the core are found and loaded.

A pack is found by an entry point of the group `agent_verifier.packs`, or by a path in `verifier.toml`. Nothing is
imported until a suite names the pack."""
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from agent_verifier.check import Check, told
from agent_verifier.model import Input
from agent_verifier.types import Type, Types

INTERFACE = (1, 3)
GROUP = 'agent_verifier.packs'


class PackError(ValueError):
    """A pack that is missing, does not fit this version, or refuses its settings."""


@dataclass(frozen=True, slots=True)
class Fixture:
    """An input that a check must find something in (`finds`), or nothing. `settings` are the ones it runs with."""
    check: str
    finds: bool
    input: Input
    settings: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Pack:
    """`checks` makes the pack's checks from its settings. `settings` holds every setting with its default, whose type
    is the type a value must have. `interface` is the version of the interface the pack was written for. `types` are the
    types of the kinds that the pack declares (since interface 1.3)."""
    name: str
    interface: tuple[int, int]
    checks: Callable[[Mapping[str, Any]], Sequence[Check]]
    settings: Mapping[str, Any] = field(default_factory=dict)
    fixtures: Sequence[Fixture] = ()
    types: Sequence[Type] = ()



def types_of(packs):
    """The types that these packs declare, together, each with the pack that declared it. TypesError where they do not
    hold together, such as two packs that declare one kind."""
    return Types(tuple(Type(t.kind, t.fields, t.refines, t.by or p.name) for p in packs for t in p.types))


def fits(wanted, have=INTERFACE):
    """Whether a pack written for one version of the interface runs on another: the same major version, and no newer
    minor one."""
    return wanted[0] == have[0] and wanted[1] <= have[1]


def _by_path(name, path):
    import importlib.util
    import sys
    file = os.path.join(path, '__init__.py') if os.path.isdir(path) else path
    if not os.path.isfile(file):
        raise PackError('pack %s: there is no pack at %s' % (name, path))
    title = 'agent_verifier_pack_at_%s' % name.replace('-', '_')
    spec = importlib.util.spec_from_file_location(title, file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[title] = module             # so that the pack's own modules can be imported from it
    write, sys.dont_write_bytecode = sys.dont_write_bytecode, True      # leave no cache in the repository checked
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = write
    if not hasattr(module, 'pack'):
        raise PackError('pack %s: %s defines no `pack`' % (name, file))
    return module.pack


def _by_entry_point(name):
    from importlib.metadata import entry_points
    found = list(entry_points(group=GROUP, name=name))
    if not found:
        raise PackError('pack %s is not installed, and verifier.toml gives no path for it' % name)
    if len(found) > 1:
        raise PackError('pack %s is installed twice: %s' % (name, ', '.join(sorted(e.value for e in found))))
    return found[0].load()


def installed():
    """The names of the installed packs. None of them is imported."""
    from importlib.metadata import entry_points
    return sorted({e.name for e in entry_points(group=GROUP)})


def _same_type(value, default):
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def find(name, path=None):
    """The pack of a name, imported, and refused when it does not fit this version of the interface."""
    try:
        pack = _by_path(name, path) if path else _by_entry_point(name)
    except PackError:
        raise
    except (Exception, SystemExit) as e:                # a pack that exits must not end the run with its own status
        raise PackError('pack %s could not be loaded: %s' % (name, told(e))) from e
    if not isinstance(pack, Pack):
        raise PackError('pack %s: `pack` is a %s, not a Pack' % (name, type(pack).__name__))
    if pack.name != name:
        raise PackError('pack %s calls itself %s' % (name, pack.name))
    if not fits(pack.interface):
        raise PackError('pack %s was written for interface %d.%d, and this is %d.%d' % (name, *pack.interface, *INTERFACE))
    return pack


def checks_of(pack, settings=None):
    """The checks of a pack, made with these settings over its defaults."""
    values = dict(pack.settings)
    for key, value in (settings or {}).items():
        if key not in values:
            raise PackError('pack %s has no setting %r (it has: %s)' % (
                pack.name, key, ', '.join(sorted(values)) or 'none'))
        if not _same_type(value, values[key]):
            raise PackError('pack %s: %s must be a %s' % (pack.name, key, type(values[key]).__name__))
        values[key] = value
    try:
        checks = list(pack.checks(values))
    except (Exception, SystemExit) as e:
        raise PackError('pack %s refuses its settings: %s' % (pack.name, e)) from e
    names = [c.name for c in checks]
    if len(set(names)) < len(names):                    # a suite could name only one of the two
        raise PackError('pack %s has two checks of one name: %s' % (pack.name, ', '.join(sorted({n for n in names if names.count(n) > 1}))))
    for c in checks:
        if not c.name.startswith(pack.name + '.'):
            raise PackError('pack %s: the check %s must be named %s.<rule>' % (pack.name, c.name, pack.name))
    return checks
