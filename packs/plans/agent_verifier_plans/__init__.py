"""The pack `plans`: a plan of work packages holds together.

  plans.needs    every package has its own id, and needs only packages that exist, in no circle
  plans.goals    every goal is covered by a package or stands for all of them, and no package covers an unknown goal
  plans.issues   no two packages share an issue

A plan is a JSON or TOML file. `packages` lists tables with an `id` and, where they apply, `needs` and `goals` (lists of
ids) and an `issue`. `goals` is a table from an id to what it means. `standing`, also a table, names the goals that
every package serves. Goals may also be the rows of the tables in Markdown documents: rows whose first cell is an id.

A plan that cannot be read, or that has no package, is a finding. Where a pattern of `files` or `documents` matches nothing,
or no goal is written anywhere, a check says that it could not look. For a plan without goals, name `plans.needs` and
`plans.issues` in the suite, and not `plans`.

Each plan stands alone, and `needs`, `goals` and issues are not looked for in another one. So keep a plan in one file: two that
divide the goals of one document between them would each be told of the goals that the other covers."""
import collections
import json
import re
import tomllib

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import matches


FENCE = re.compile(r'(`{3,}+(?!.*`)|~{3,})(.*)')


def read(part):
    """The plan in a file. ValueError when it has not the shape of one."""
    try:
        d = tomllib.loads(part.text) if part.name.endswith('.toml') else json.loads(part.text)
    except ValueError as e:
        raise ValueError('it cannot be read: %s' % e) from e
    packages = d.get('packages') if isinstance(d, dict) else None
    if not isinstance(packages, list) or not all(isinstance(p, dict) and isinstance(p.get('id'), str) for p in packages):
        raise ValueError('it has no list `packages` of tables with an `id`')
    if not packages:
        raise ValueError('its list `packages` is empty')
    for p in packages:
        for key in ('needs', 'goals'):
            if not isinstance(p.get(key, []), list) or not all(isinstance(x, str) for x in p.get(key, [])):
                raise ValueError('%s: `%s` is not a list of ids' % (p['id'], key))
    for key in ('goals', 'standing'):
        if not isinstance(d.get(key, {}), dict):
            raise ValueError('`%s` is not a table' % key)
    return d


def rows(text, goal):
    """The ids that open the rows of a document's tables, outside its code blocks, with their lines."""
    out, fence = {}, ''
    for n, line in enumerate(text.split('\n'), 1):
        line = line.strip()
        m = FENCE.match(line)
        if fence:
            fence = '' if m and m.group(1).startswith(fence) and not m.group(2).strip() else fence
        elif m:
            fence = m.group(1)
        elif line.startswith('|'):
            first = line.strip('|').split('|')[0].strip().strip('*`')
            if goal.fullmatch(first):
                out.setdefault(first, n)
    return out


def circle(needs):
    """One circle of needs, as the ids along it, or None."""
    done = set()
    for start in needs:
        path, stack = {start: 0}, [iter(needs[start])]          # a dict keeps the order, and knows at once what is in it
        while stack:
            following = next((x for x in stack[-1] if x in needs and x not in done), None)
            if following is None:
                done.add(path.popitem()[0])
                stack.pop()
            elif following in path:
                return list(path)[path[following]:] + [following]
            else:
                path[following] = len(path)
                stack.append(iter(needs[following]))
    return None


def _lines_of(text):
    """A function from an id to the first line that writes it between quotes, or 0."""
    first = {}
    for n, line in enumerate(text.split('\n'), 1):
        for x in re.findall(r'"([^"]*)"', line):
            first.setdefault(x, n)
    return lambda word: first.get(word, 0)


def checks(s):
    goal = re.compile(s['goal'])

    def plans(i, rule, *documents):
        """(the file, its plan, None) for each plan, and (the file, None, a finding) for each file that gives none."""
        if not s['files']:
            raise LookupError('no plan is named (set [pack.plans] settings.files)')
        given = [*s['files'], *documents]
        have = {p.name for p in i.parts if p.kind == 'file' and p.text.strip()}
        dead = {p.name for p in i.parts if p.kind == 'file' and p.name in i.tree and p.name not in have} | set(i.unread)
        for x in given:
            if re.search('[*?]', x) and not any(matches(name, [x]) for name in have | dead):
                raise LookupError('no file matches %s' % x)
        named = {x for x in given if not re.search('[*?]', x)}
        for name in sorted({x for x in dead if matches(x, given)} | named - have):
            yield Part(name, ''), None, Finding(rule, name, 'this file of the plan is missing, empty or unreadable')
        for p in i.parts:
            if p.kind == 'file' and p.name in have and matches(p.name, s['files']):
                try:
                    yield p, read(p), None
                except ValueError as e:
                    yield p, None, Finding(rule, p.name, 'the plan does not have its shape: %s' % e)

    def needs(i):
        rule = 'plans.needs'
        for p, d, broken in plans(i, rule):
            if broken:
                yield broken
                continue
            ids, line = collections.Counter(x['id'] for x in d['packages']), _lines_of(p.text)
            for x in sorted(x for x, n in ids.items() if n > 1):
                yield Finding(rule, p.name, '%d packages have the id %s' % (ids[x], x), line=line(x), state=True)
            outside = set(s['outside'])
            for x in d['packages']:
                for n in x.get('needs', []):
                    if n not in ids and n not in outside:
                        yield Finding(rule, p.name, '%s needs %s, which is no package' % (x['id'], n), line=line(x['id']), state=True)
            found = circle({x['id']: x.get('needs', []) for x in d['packages']})
            if found:                                       # the others are not named, so this one always counts
                yield Finding(rule, p.name, 'the needs go round in a circle: %s' % ' -> '.join(found),
                              'none of these packages can start: take one need out', line(found[0]))

    def goals(i):
        rule, written = 'plans.goals', {}
        for doc in i.parts:
            if doc.kind == 'file' and matches(doc.name, s['documents']):
                for g, line in rows(doc.text, goal).items():
                    written.setdefault(g, (doc.name, line))
        found = list(plans(i, rule, *s['documents']))
        if s['documents'] and not written and not any(broken for _, _, broken in found):
            raise LookupError('no table in %s has a row whose first cell is like %s' % (' or '.join(s['documents']), s['goal']))
        for p, d, broken in found:
            if broken:
                yield broken
                continue
            line = _lines_of(p.text)
            known = {**written, **{g: (p.name, line(g)) for g in d.get('goals', {})}}
            covered = set(d.get('standing', {}))
            if not known and not covered and not any(x.get('goals') for x in d['packages']):
                raise LookupError('%s has no goals, and settings.documents names no document with any' % p.name)
            for x in d['packages']:
                covered |= set(x.get('goals', []))
                for g in sorted(set(x.get('goals', [])) - set(known)):
                    yield Finding(rule, p.name, '%s covers %s, which is no goal' % (x['id'], g), line=line(x['id']), state=True)
            for g in sorted(set(d.get('standing', {})) - set(known)):
                yield Finding(rule, p.name, '%s stands for every package, and is no goal' % g, line=line(g), state=True)
            for g in sorted(set(known) - covered):
                where, at = known[g]
                yield Finding(rule, where, 'no package covers the goal %s' % g,
                              'give it to a package, or take the goal out', at, state=True)

    def issues(i):
        rule = 'plans.issues'
        for p, d, broken in plans(i, rule):
            if broken:
                yield broken
                continue
            seen, line = {}, _lines_of(p.text)
            for x in d['packages']:
                key = json.dumps(x['issue'], sort_keys=True, default=str) if x.get('issue') else None
                if key and seen.setdefault(key, x['id']) != x['id']:
                    yield Finding(rule, p.name, '%s and %s have the same issue, %s' % (seen[key], x['id'], x['issue']),
                                  'give each package its own', line(x['id']), state=True)

    reads, files = frozenset({'change'}), tuple(s['files'])
    return [Check('plans.needs', needs, reads, ENFORCE, 'structural', files),
            Check('plans.goals', goals, reads, ENFORCE, 'structural', files + tuple(s['documents'])),
            Check('plans.issues', issues, reads, ENFORCE, 'structural', files)]


def _plan(packages, *more, **tables):
    parts = (Part('plan.json', json.dumps({'packages': packages, **tables})), *more)
    return Input('change', parts, tree=frozenset(p.name for p in parts), unread=('photo.png',))


BED, SEED, TABLE = {'id': 'P1'}, {'id': 'P2', 'needs': ['P1']}, Part('garden.md', '| Goal | What |\n| --- | --- |\n| G1 | Tomatoes by June |\n')
HERE, WITH = {'files': ['plan.json']}, {'files': ['plan.json'], 'documents': ['garden*.md']}
GOAL = _plan([{**BED, 'goals': ['G1']}], goals={'G1': 'Tomatoes'})
FIXTURES = [
    Fixture('plans.goals', False, _plan([{**BED, 'goals': ['G1']}], TABLE), WITH),
    Fixture('plans.goals', True, _plan([BED], TABLE), WITH),
    *[Fixture('plans.goals', finds, _plan([{**BED, 'goals': ['G1']}], Part('garden.md', TABLE.text + x + '| G2 | No peat |\n')), WITH)
      for x, finds in (('```sow```\n', True), ('```\ncode\n```\n', True), ('````\n```\n', False), ('~~~\n', False), ('```\n```sow\n', False), ('```\n```\nG3\n', True))],
    Fixture('plans.goals', False, _plan([{**BED, 'goals': ['G1']}], TABLE, Part('menu.md', 'G2\n\n| G2 | Soup |\n')), WITH),
    Fixture('plans.goals', False, _plan([{**BED, 'goals': ['G1']}], Part('garden.md', TABLE.text + 'G2\n')), WITH),
    Fixture('plans.needs', False, _plan([{**BED, 'needs': ['X1']}]), {**HERE, 'outside': ['X1']}),
    *[Fixture(check, True, Input('change', (Part('plan.json', x),)), HERE) for check in ('plans.needs', 'plans.goals', 'plans.issues') for x in (
        '{', '[]', '{}', '{"packages": 1}', '{"packages": [1]}', '{"packages": [{"id": 1}]}', '{"packages": [{"id": "P1", "needs": "P1"}]}',
        '{"packages": [{"id": "P1", "goals": [1]}]}', '{"packages": [{"id": "P1"}], "goals": ["G1"]}')],
    *[Fixture('plans.needs', finds, Input('change', (Part('plan.toml', '[[packages]]\nid = "P1"\nneeds = ["%s"]\n' % x),)), {
        'files': ['plan.toml'], 'outside': ['X1']}) for x, finds in (('X1', False), ('X2', True))],
    Fixture('plans.goals', True, GOAL, {**HERE, 'documents': ['garden.md']}),
    Fixture('plans.goals', True, Input('change', GOAL.parts, unread=('garden.md',)), WITH),
    Fixture('plans.goals', True, Input('change', (*GOAL.parts, Part('garden.md', '')), tree=frozenset(['garden.md'])), WITH),
    Fixture('plans.needs', False, GOAL, {**HERE, 'documents': ['garden.md']}),
    Fixture('plans.needs', True, Input('change', GOAL.parts, unread=('plan-2.json',)), {'files': ['plan*.json']}),
    Fixture('plans.needs', True, Input('change', (*GOAL.parts, Part('plan-2.json', '')), tree=frozenset(['plan-2.json'])), {'files': ['plan*.json']}),
    Fixture('plans.needs', False, Input('change', (*GOAL.parts, Part('plan-2.json', '', before='{}'))), {'files': ['plan*.json']}),
    *[Fixture(check, finds, i, HERE) for check, finds, i in (
    ('plans.needs', False, _plan([BED, SEED])),
    ('plans.needs', True, _plan([SEED])),
    ('plans.needs', True, _plan([])),
    ('plans.needs', True, _plan([BED, BED])),
    ('plans.needs', True, _plan([{**BED, 'needs': ['P1']}])),
    ('plans.needs', True, _plan([{**BED, 'needs': ['P3']}, SEED, {'id': 'P3', 'needs': ['P2']}])),
    ('plans.needs', True, Input('change', (Part('plan.json', '{"packages": {}}'),))),
    ('plans.needs', True, Input('change', (Part('plan.json', '', before='{"packages": []}'),))),
    ('plans.needs', True, Input('change', (Part('soup.json', '{}'),))),
    ('plans.goals', False, _plan([{**BED, 'goals': ['G1']}], goals={'G1': 'Tomatoes', 'G2': 'No peat'}, standing={'G2': 'all'})),
    ('plans.goals', True, _plan([BED], goals={'G1': 'Tomatoes'})),
    ('plans.goals', True, _plan([{**BED, 'goals': ['G9']}])),
    ('plans.goals', True, _plan([BED], standing={'G9': 'all'})),
    ('plans.issues', False, _plan([{**BED, 'issue': 4}, {**SEED, 'issue': 5}])),
    ('plans.issues', False, _plan([BED, SEED])),
    ('plans.issues', True, _plan([{**BED, 'issue': 4}, {**SEED, 'issue': 4}])),
)]]

pack = Pack('plans', (1, 4), checks, {
    'files': [],                        # the plans
    'documents': [],                    # Markdown documents whose tables hold goals
    'goal': r'[A-Z]\d+',                # what a goal's id looks like in a document
    'outside': [],                      # needs that are met outside the plan
}, FIXTURES)
