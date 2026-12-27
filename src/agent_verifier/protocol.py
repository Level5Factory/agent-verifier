"""The harness protocol: an event in, a decision out, both as JSON. docs/PROTOCOL.md describes it for whoever writes a harness.

An event is one step of an agent's work: a message, a tool call before it runs and after it, the end of a turn. `read` turns
it into an input for the suite of its name, and `answer` turns that suite's report into a decision. The names of the fields
belong to no harness: whoever connects one translates its own."""
import json
import ntpath
import posixpath
import re
from collections import Counter
from dataclasses import replace
from types import MappingProxyType

from agent_verifier.model import ASK, PROFILES, SHADOW, Input, Part, Profile, Prompt, ToolCall
from agent_verifier.output import finding, for_agent

VERSION = 1
EVENTS = ('message', 'before-tool', 'after-tool', 'turn-end')
ROLES = ('user', 'agent')
DECISIONS = ('allow', 'warn', 'ask', 'deny')            # by the level of the gravest finding
OPERATIONS = {'edit': ('path',), 'write': ('path',), 'delete': ('path',), 'move': ('from', 'to')}
NAMES = {str: 'a string', int: 'a whole number', bool: 'true or false', list: 'a list', dict: 'an object'}
REQUIRED = object()


class EventError(ValueError):
    """An event that does not have the form of the protocol. The message says where and why."""


def _typed(value, kind, where):
    if not isinstance(value, kind) or kind is int and isinstance(value, bool):
        raise EventError('%s must be %s' % (where, NAMES[kind]))
    return value


class _Fields:
    """The fields of one object in an event. What nobody takes is noted in `ignored`, so that a slip in a name is seen."""

    def __init__(self, value, where, ignored):
        self.left, self.where, self.ignored = dict(_typed(value, dict, where or 'the event')), where, ignored

    def take(self, key, kind=None, default=REQUIRED):
        name = self.where + key
        value = self.left.pop(key, None if default is not REQUIRED else REQUIRED)
        if value is REQUIRED:
            raise EventError('%s is missing' % name)
        if value is None and default is not REQUIRED:
            return default
        return value if kind is None else _typed(value, kind, name)

    def end(self):
        self.ignored |= {self.where + key for key in self.left}


def _context(table, where):
    """Names with their values, such as {"stage": ["review"]}. No check can change them for the next one."""
    return MappingProxyType({
        name: tuple(_typed(v, str, '%s.%s: each value' % (where, name)) for v in _typed(values, list, '%s.%s' % (where, name)))
        for name, values in table.items()})


def _prompt(value, ignored):
    fields = _Fields(_typed(value, dict, 'each of prompts'), 'prompts.', ignored)
    lines = fields.take('lines', list, [])
    if len(lines) not in (0, 2):
        raise EventError('prompts.lines must be the first line and the last')
    prompt = Prompt(fields.take('id', str), lines=tuple(_typed(n, int, 'prompts.lines: each') for n in lines),
                    context=_context(fields.take('for', dict, {}), 'prompts.for'),
                    **{key: fields.take(key, str, '') for key in ('text', 'title', 'source', 'digest', 'kind', 'rule')})
    fields.end()
    return prompt


def _frozen(value):
    """The same value, which no check can change for the next one."""
    if isinstance(value, dict):
        return MappingProxyType({key: _frozen(x) for key, x in value.items()})
    return tuple(map(_frozen, value)) if isinstance(value, list) else value


def _whole_path(path, where):
    """Refuse a path that does not say where the file is. A rule would pass over it, or say something else for each agent."""
    if not (posixpath.isabs(path) or ntpath.isabs(path)) or '..' in re.split(r'[/\\]', path):
        raise EventError('%s must be the whole path, without ..' % where)


def _profile(value, ignored):
    """What kind of tool it is. A kind that is not known is refused: a guard would pass over it, and nobody would notice."""
    if value is None:
        return None
    where = 'tool.profile.input.'
    fields = _Fields(_typed(value, dict, 'tool.profile'), 'tool.profile.', ignored)
    name = fields.take('name', str)
    if name not in PROFILES:
        raise EventError('tool.profile.name: unknown %s (known: %s)' % (name, ', '.join(PROFILES)))
    given = fields.take('input', dict, {} if name == 'other' else None)
    if given is None:                                   # the harness knows the kind alone, so a check of this kind cannot answer
        fields.end()
        return Profile(name, None)
    given = _Fields(given, where, ignored)
    out = {key: given.take(key, kind) for key, kind in PROFILES[name].items()}
    for query in out.get('queries', ()):
        _typed(query, str, where + 'queries: each')
    for step in out.get('operations', ()):
        does = _Fields(_typed(step, dict, where + 'operations: each'), where + 'operations.', ignored)
        kind = does.take('kind', str)
        if kind not in OPERATIONS:
            raise EventError('%soperations.kind: unknown %s (known: %s)' % (where, kind, ', '.join(OPERATIONS)))
        for key in OPERATIONS[kind]:
            _whole_path(does.take(key, str), where + 'operations.' + key)
        does.end()
    if 'path' in out:
        _whole_path(out['path'], where + 'path')
    given.end()
    fields.end()
    return Profile(name, _frozen(out))


def _leaves(value, where, kind):
    """One part per value inside a tool's input or output, named by its place in the event as a JSON Pointer (RFC 6901)
    names it, without the first slash. What is not text is written as JSON."""
    if value and isinstance(value, dict):
        return [p for key, x in value.items() for p in _leaves(x, '%s/%s' % (where, key.replace('~', '~0').replace('/', '~1')), kind)]
    if value and isinstance(value, list):
        return [p for n, x in enumerate(value) for p in _leaves(x, '%s/%d' % (where, n), kind)]
    return [Part(where, value if isinstance(value, str) else json.dumps(value), kind)]


def _step(event, fields, ignored):
    """The input of an event, without what every event may have."""
    if event in ('message', 'turn-end'):
        role = fields.take('role', str, 'agent' if event == 'turn-end' else REQUIRED)
        if role not in ROLES:
            raise EventError('role: unknown %s (known: %s)' % (role, ', '.join(ROLES)))
        return Input('message', (Part('text', fields.take('text', str), 'message'),), role=role)
    tool = _Fields(fields.take('tool', dict), 'tool.', ignored)
    name, parts, failed = tool.take('name', str), _leaves(tool.take('input'), 'tool/input', 'input'), None
    if not name:
        raise EventError('tool.name is empty')
    profile = _profile(tool.take('profile', default=None), ignored)
    if event == 'after-tool':
        parts += _leaves(tool.take('output'), 'tool/output', 'output')
        failed = tool.take('failed', bool, None)
    tool.end()
    return Input('tool', tuple(parts), tool=ToolCall(name, failed, profile))


def as_input(value, now=0):
    """The input that an event stands for, and the names of its fields that this version does not know."""
    ignored = set()
    fields = _Fields(value, '', ignored)
    version = fields.take('version', int, 1)          # what an event without one has always meant
    if version != VERSION:
        raise EventError('the event has version %d of the protocol, and this is version %d' % (version, VERSION))
    event = fields.take('event', str)
    if event not in EVENTS:
        raise EventError('event: unknown %s (known: %s)' % (event, ', '.join(EVENTS)))
    i = replace(_step(event, fields, ignored), event=event, session=fields.take('session', str, ''),
                time_ns=fields.take('time_ns', int, now), context=_context(fields.take('context', dict, {}), 'context'),
                prompts=tuple(_prompt(p, ignored) for p in fields.take('prompts', list, [])))
    fields.end()
    return i, tuple(sorted(ignored))


def _once(pairs):
    """An object of the event. Of a name that comes twice, the harness may use the value that no check would see."""
    out = dict(pairs)
    if len(out) < len(pairs):
        times = Counter(name for name, _ in pairs)
        raise EventError('one object has a name twice: %s' % ', '.join(name for name in out if times[name] > 1))
    return out


def read(text, now=0):
    """The same, for an event as a harness writes it. `now` is the time of one that gives none."""
    try:
        return as_input(json.loads(text, object_pairs_hook=_once), now)
    except EventError:
        raise
    except (ValueError, RecursionError) as e:
        raise EventError('the event is not JSON that can be read: %s' % e) from e


def _record(decision, outcome, why='', **more):
    return {'version': VERSION, 'decision': decision, 'outcome': outcome, 'why': why, 'text': '',
            'findings': [], 'shadow': [], 'errors': [], 'ran': 0, 'skipped': 0, 'other': 0, 'ignored': [], **more}


def no_answer(outcome, why, ignored=()):
    """The answer when no suite ran. `outcome` is `nothing` when none is set up for the event, and else `unchecked`."""
    return _record(None, outcome, why, ignored=list(ignored))


def answer(report, ignored=()):
    """The decision on an event. It is None when a check could not finish, unless a finding holds the step back anyway:
    then nobody knows that the step is right, and no reader may take that for leave to go on."""
    outcome, why = report.outcome(ASK), ''
    if outcome == 'unchecked':
        why = '; '.join('%s could not finish: %s' % e for e in report.errors) or 'no check of the suite reads this kind of input'
    gravest = max((f.level for f in report.findings), default=SHADOW)
    return _record(None if outcome == 'unchecked' else DECISIONS[gravest], outcome, why, text=for_agent(report),
                   findings=[finding(f) for f in report.findings if f.level > SHADOW],
                   shadow=[finding(f) for f in report.findings if f.level == SHADOW],
                   errors=[{'check': c, 'error': e} for c, e in report.errors],
                   ran=report.ran, skipped=report.skipped, other=report.other, ignored=list(ignored))
