"""`verifier.toml`: which packs run, with what settings, at which events. Every unknown key is refused.

    [pack.guidance]                      # a pack, and what is set for it (all optional)
    level = "enforce"                    # every finding of the pack at this level
    path = "tools/verifier/guidance"     # only for a pack kept in this repository
    settings = { documents = ["AGENTS.md"] }

    [suite.pre-merge]                    # one suite per event, with one combinator
    all = [
      "guidance",                        # every check of a pack
      "records.copies",                  # one check of a pack
      "suite:quick",                     # another suite
      { when = { path = ["docs/**"] }, run = "guidance" },
      { gate = ["records", "guidance"] },
      { only = "new", run = "guidance" },   # what each check would have said before the change does not count
    ]

An item is a name, or a table with one of: `all`, `gate`, `first` (lists of items), or `when`, `each`, `at`, `only` with `run`
(an item). `when` takes `event` (the name of a suite), `surface`, `path`, `kind`, `profile` (the kind of tool that an agent calls, such as
`shell` or `file.*`, the same for every agent) and `tool` (its name, as this agent's harness spells it, or a pattern such as `mail_*`, where `*`
crosses a slash too), and holds when each one given matches. Its item then sees the whole input, not only what matched. `each = "part"` runs its item on one part at a time. For both, a file that could not
be read counts too, and one that only comes because a check `needs` it does not. What a push does to its refs and the commits
that it sends are two inputs. Each goes through `gate` and `first` by itself."""
import os
import tomllib
from dataclasses import dataclass, field, replace

from agent_verifier import compose, ext
from agent_verifier.match import idle, matches, named
from agent_verifier.model import KINDS, PROFILES, SURFACES, level_number

NAME = 'verifier.toml'


class ConfigError(ValueError):
    """A configuration that cannot be used. The message says where and why."""


@dataclass(slots=True)
class Config:
    root: str
    packs: dict = field(default_factory=dict)
    suites: dict = field(default_factory=dict)
    loaded: dict = field(default_factory=dict)


def _keys(table, allowed, where):
    if not isinstance(table, dict):
        raise ConfigError('%s must be a table' % where)
    odd = sorted(set(table) - set(allowed))
    if odd:
        raise ConfigError('%s: unknown key %s (known: %s)' % (where, ', '.join(odd), ', '.join(allowed)))


def load(root='.', name=NAME):
    """The configuration at `root`, or None when there is none."""
    path = os.path.join(root, name)
    try:
        with open(path, 'rb') as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError('%s: %s' % (name, e)) from e
    _keys(data, ('pack', 'suite'), name)
    packs, suites = data.get('pack', {}), data.get('suite', {})
    for kind, tables in (('pack', packs), ('suite', suites)):
        if not isinstance(tables, dict):
            raise ConfigError('[%s] must hold tables' % kind)
    for p, table in packs.items():
        where = '[pack.%s]' % p
        _keys(table, ('level', 'path', 'settings'), where)
        if 'level' in table:
            _level(table['level'], where)
        if table.get('path') == '':
            raise ConfigError('%s: path is empty' % where)
        if not isinstance(table.get('path', ''), str) or not isinstance(table.get('settings', {}), dict):
            raise ConfigError('%s: path must be a string, and settings a table' % where)
    for s, table in suites.items():
        _keys(table, ('all', 'gate', 'first'), '[suite.%s]' % s)
        if len(table) != 1:
            raise ConfigError('[suite.%s] needs exactly one of all, gate, first' % s)
    return Config(root=root, packs=packs, suites=suites)


def _level(value, where):
    try:
        return level_number(value)
    except ValueError as e:
        raise ConfigError('%s: %s' % (where, e)) from e


def _strings(value, where):
    value = [value] if isinstance(value, str) else value
    if not isinstance(value, list) or not value or not all(isinstance(x, str) and x for x in value):
        raise ConfigError('%s must be a string or a list of strings, none of them empty' % where)
    return tuple(value)


def _condition(table, where, events):
    _keys(table, ('event', 'surface', 'path', 'kind', 'profile', 'tool'), where)
    if not table:
        raise ConfigError('%s is empty' % where)
    want = {k: _strings(v, '%s.%s' % (where, k)) for k, v in table.items()}
    for key, known in (('event', events), ('surface', SURFACES), ('kind', KINDS)):
        odd = sorted(set(want.get(key, ())) - set(known))
        if odd:                                         # the guard would never hold, and its item would never run
            raise ConfigError('%s.%s: unknown %s (known: %s)' % (where, key, ', '.join(odd), ', '.join(known)))
    odd = [x for x in want.get('profile', ()) if not any(named(name, (x,)) for name in PROFILES)]
    if odd:
        raise ConfigError('%s.profile: %s matches no kind of tool (known: %s)' % (where, ', '.join(odd), ', '.join(PROFILES)))
    odd = idle(want.get('path', ()))
    if odd:
        raise ConfigError('%s.path: %s matches no file (paths start at the top of the repository, without ./ or /, and what '
                          'is in a folder is folder/**)' % (where, ', '.join(odd)))

    def holds(i):                                       # a file that could not be read is there too, for its check to miss
        if ('event' in want and i.event not in want['event'] or 'surface' in want and i.surface not in want['surface']
                or 'tool' in want and not (i.tool and named(i.tool.name, want['tool']))
                or 'profile' in want and not (i.tool and named(i.tool.kind(), want['profile']))):
            return False
        if 'path' in want and i.surface == 'tool':      # to answer no would skip the item, and nobody would notice
            raise ValueError('a guard by path cannot tell yet which files a tool call is about')
        names = [p.name for p in i.parts if i.surface not in ('change', 'commits') or p.kind in ('file', 'data')]        # a commit and a branch have no path
        return (('path' not in want or any(matches(name, want['path']) for name in (*names, *i.unread)))
                and ('kind' not in want or any(kind in want['kind'] for kind in (*(p.kind for p in i.parts), *('file' for _ in i.unread)))))
    return holds


def _parts(i):
    files = {}                                          # one can be read in more than one way
    for n, p in enumerate(i.parts):
        files.setdefault((p.name, p.commit) if p.kind in ('file', 'data') else n, []).append(p)
    return [replace(i, parts=tuple(same), unread=()) for same in files.values()] + [replace(i, parts=(), unread=(name,)) for name in i.unread]


def pack(config, name):
    """The pack of a name, from the path that the configuration gives for it or as installed."""
    path = config.packs.get(name, {}).get('path')
    try:
        return ext.find(name, os.path.join(config.root, path) if path else None)
    except ext.PackError as e:
        raise ConfigError(str(e)) from e


def _pack(config, name):
    if name not in config.loaded:
        table = config.packs.get(name, {})
        try:
            checks = ext.checks_of(pack(config, name), table.get('settings'))
        except ext.PackError as e:
            raise ConfigError(str(e)) from e
        if not checks:                                  # it would look at nothing, and nobody would notice
            raise ConfigError('pack %s makes no check with these settings' % name)
        if 'level' in table:
            level = level_number(table['level'])
            checks = [compose.at(level, c) for c in checks]
        config.loaded[name] = checks
    return config.loaded[name]


def _named(config, name, where, inside):
    if name.startswith('suite:'):
        return _suite(config, name[6:], where, inside)
    owner, _, rule = name.partition('.')
    checks = _pack(config, owner)
    if not rule:
        return compose.all_(*checks)
    found = [c for c in checks if compose.checks_in(c)[0].name == name]
    if not found:
        raise ConfigError('%s: pack %s has no check %s (it has: %s)' % (
            where, owner, name, ', '.join(compose.checks_in(c)[0].name for c in checks)))
    return found[0]


def _item(config, item, where, inside):
    if isinstance(item, str):
        return _named(config, item, where, inside)
    _keys(item, ('all', 'gate', 'first', 'when', 'each', 'at', 'only', 'run'), where)
    kinds = [k for k in item if k != 'run']
    if len(kinds) != 1:
        raise ConfigError('%s needs exactly one of all, gate, first, when, each, at, only' % where)
    kind = kinds[0]
    if kind in ('all', 'gate', 'first'):
        if 'run' in item:
            raise ConfigError('%s: %s takes no run' % (where, kind))
        if not isinstance(item[kind], list):
            raise ConfigError('%s: %s must be a list' % (where, kind))
        make = {'all': compose.all_, 'gate': compose.gate, 'first': compose.first}[kind]
        return make(*[_item(config, x, '%s.%s[%d]' % (where, kind, n), inside) for n, x in enumerate(item[kind])])
    if 'run' not in item:
        raise ConfigError('%s: %s needs run' % (where, kind))
    inner = _item(config, item['run'], where + '.run', inside)
    if kind == 'when':
        return compose.when(_condition(item['when'], where + '.when', config.suites), inner)
    if kind == 'at':
        return compose.at(_level(item['at'], where), inner)
    if kind == 'only':
        if item['only'] != 'new':
            raise ConfigError('%s: only must be "new"' % where)
        return compose.new(inner)
    if item['each'] != 'part':
        raise ConfigError('%s: each must be "part"' % where)
    return compose.each(_parts, inner)


def _suite(config, name, where, inside=()):
    if name in inside:
        raise ConfigError('the suites %s name one another in a circle' % ' -> '.join(inside + (name,)))
    if name not in config.suites:
        raise ConfigError('%s: there is no suite %s' % (where, name))
    return _item(config, config.suites[name], '[suite.%s]' % name, inside + (name,))


def suite(config, name):
    """The suite of an event, its packs loaded, or None when the configuration has none for it. Only the packs that the
    suite names are imported."""
    return _suite(config, name, NAME) if name in config.suites else None
