"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import json
import os
import random
import time
import tomllib

import pytest

from agent_verifier import ENFORCE, WARN, Input, Part, all_, cli, compile_plan, config, ext, fixtures, output

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def folder(name):
    return os.path.join(ROOT, 'packs', name, 'agent_verifier_' + name.replace('-', '_'))


# git leaves a folder behind that still holds __pycache__, so only one with a module counts
PACKS = sorted(x for x in os.listdir(os.path.join(ROOT, 'packs')) if os.path.isfile(os.path.join(folder(x), '__init__.py')))


@pytest.fixture(autouse=True)
def no_terms(monkeypatch):
    """The terms of whoever runs the tests would be looked for in the fixtures too."""
    monkeypatch.delenv('AGENT_VERIFIER_DISCLOSURE', raising=False)


@pytest.mark.parametrize('name', PACKS)
def test_fixtures(name):
    pack = ext.find(name, folder(name))
    assert fixtures.problems(pack) == []
    for f in pack.fixtures:                             # an agent pays for each word, and the text cuts what is longer
        check = next(c for c in ext.checks_of(pack, f.settings) if c.name == f.check)
        assert [x for x in compile_plan(check)(f.input).findings if max(len(x.why), len(x.fix)) > output.LONGEST] == []


@pytest.mark.parametrize('name', PACKS)
def test_metadata(name):
    with open(os.path.join(ROOT, 'packs', name, 'pyproject.toml'), 'rb') as f:
        project = tomllib.load(f)['project']
    assert project['entry-points'][ext.GROUP] == {name: os.path.basename(folder(name)) + ':pack'}
    assert project['name'] == 'agent-verifier-' + name and project['license'] == 'MIT OR Apache-2.0'
    for x in ('LICENSE-MIT', 'LICENSE-APACHE'):         # links, which end up in the wheel as files
        assert os.path.samefile(os.path.join(ROOT, x), os.path.join(ROOT, 'packs', name, x))
    with open(os.path.join(ROOT, 'docs', 'PACKS.md'), encoding='utf-8') as f:
        text = f.read()
    pack = ext.find(name, folder(name))
    known = {f.check for f in pack.fixtures} | set(pack.settings)      # test_fixtures holds every check to its fixtures
    assert {x for x in known if '`%s`' % x not in text} == set()


def test_this_repository_passes_its_own_suite(capsys):
    code = cli.main(['--root', ROOT, 'run', 'pre-merge', '--all'])
    assert code == 0, capsys.readouterr().out


def test_a_plan_that_nobody_looked_at_does_not_pass():
    pack = ext.find('plans', folder('plans'))
    for given, inside in (('plan/*.json', 'plans/a.json'), ('garden*.md', 'plan.json'), ('plan.json', 'plan.json')):
        settings = {'files': [given]} if given.endswith('/*.json') else {'files': ['plan.json'], 'documents': [given]}
        text = '{"packages": [{"id": "P1", "goals": ["G1"]}], "goals": {"G1": ""}}'
        report = compile_plan(all_(*ext.checks_of(pack, settings)))(Input('change', (Part(inside, text),)))
        assert report.outcome() == 'unchecked' and given in str(report.errors)
    one = Input('change', (Part('plan.json', '{"packages": [{"id": "P1"}]}'),))
    for settings, words, checks in (({'files': ['plan.json']}, 'plan.json has no goals', 1), ({}, 'no plan is named', 3)):
        report = compile_plan(all_(*ext.checks_of(pack, settings)))(one)
        assert report.outcome() == 'unchecked' and len(report.errors) == checks and words in str(report.errors)


def test_a_fault_of_a_plan_is_reported_on_its_own_line():
    text = '{"packages": [\n{"id": "P1", "issue": 5},\n{"id": "P2", "needs": ["P1", "P9"], "issue": 5},\n{"id": "P3", "goals": ["G9"]}],\n"goals": {"G1": ""}}'
    checks = ext.checks_of(ext.find('plans', folder('plans')), {'files': ['plan.json']})
    report = compile_plan(all_(*checks))(Input('change', (Part('plan.json', text),)))
    assert sorted((f.rule, f.line) for f in report.findings) == [('plans.goals', 4), ('plans.goals', 5), ('plans.issues', 3), ('plans.needs', 3)]


@pytest.mark.parametrize(('name', 'settings'), [
    ('guidance', {'documents': []}), ('guidance', {'documents': ['./AGENTS.md']}), ('guidance', {'passage': 0}),
    ('guidance', {'past': ['removed', '']}), ('guidance', {'intended': [' ']}),
    ('records', {'documents': []}), ('records', {'documents': ['/docs/*.md']}), ('licences', {'sources': ['./*.py']}),
    ('records', {'totals': ['(\\d+) tests, (\\d+) failed']}), ('records', {'totals': ['(?P<total>\\d+) tests']}),
    ('records', {'series': ['Loaf \\d+']}), *[('records', {'copies': [x]}) for x in ('ab', ['a'], ['a', 1])],
    ('licences', {'packages': {'soup': 5}}), ('licences', {'packages': {'soup': 'MIT AND'}}),
    ('git-safety', {'protected': ['refs/heads/main']}), ('git-safety', {'protected_tags': ['/v*']})])
def test_a_setting_that_cannot_work_is_refused(name, settings):
    with pytest.raises(ext.PackError):
        ext.checks_of(ext.find(name, folder(name)), settings)


def test_a_check_that_is_told_nothing_to_look_for_does_not_exist():
    def names(name, **settings):
        return {c.name for c in ext.checks_of(ext.find(name, folder(name)), settings)}
    assert names('git-safety', protected=[]) == set() and names('git-safety', protected=[], protected_tags=['v*']) == {'git-safety.branches'}
    assert names('records') == {'records.totals'} and 'licences.notices' not in names('licences', sources=[])


@pytest.mark.parametrize('name', ['guidance', 'records'])
def test_a_repository_without_the_named_files_is_not_passed(name):
    plan = compile_plan(all_(*ext.checks_of(ext.find(name, folder(name)))))
    assert plan(Input('change', (Part('soup.py', ''),), tree=frozenset(['soup.py']))).outcome() == 'unchecked'
    assert plan(Input('change', (Part('soup.py', ''),), tree=frozenset(['soup.py', 'AGENTS.md']))).outcome() == 'pass'


TAG = 'SPDX-License-Identifier' + ':'
UNITS = ['1,', '(', '[a', '](<', '](a(', '[a]: ', '9', '[', '](', '](x', '```a\n', '~~~\n', '\n', ' ', '\t\n', '# ', '"', '| ', '- ', 'a. ', '1 tests ', '1 tests: 1 passed, ', '`a/',
         '../', '/* ', 'GNU ', TAG + ' ', TAG + ' (', 'import a, ', 'import \\\n', 'from a ', ':', ';import ']
# Signs that go on for long after a beginning that some check looks for: what is before them, the sign, what is after them.
LONG = [(before, sign, after) for before, after in (
            (TAG + ' MIT', 'x'), (TAG + ' (', ')'), ('from ', ''), ('from a.', 'x'), ('import a', ''), ('print "x"\nimport ', '('),
            ('12 tests: 9 passed', 'x'), ('[a](', 'x'), ('[a](<', 'x'), ('[a]: ', 'x'), ('`', ''), ('```', '`'), ('- ', 'x'), ('-r ', 'x'))
        for sign in (' ', 'a', '1', '(', '*', '-', '`', '\\')]


@pytest.mark.parametrize('name', ['AGENTS.md', 'a.py', 'requirements.txt', 'lifecycle.yaml'])
def test_no_text_takes_long(name):
    given = {'disclosure': {'terms': ['blue heron']}, 'records': {'documents': ['**']}, 'guidance': {}, 'licences': {}, 'lifecycle-definition': {'adoption': ['*']}}
    plan = compile_plan(all_(*(c for pack, s in given.items() for c in ext.checks_of(ext.find(pack, folder(pack)), s))))
    for before, unit, after in [('', x, '') for x in UNITS] + LONG:
        start = time.perf_counter()
        plan(Input('change', (Part(name, before + unit * (40_000 // len(unit)) + after),), tree=frozenset([name])))
        assert time.perf_counter() - start < 1, (before, unit, after)           # most take a few milliseconds


def test_many_findings_take_no_long_time():
    n = 4000
    plan = {'packages': [{'id': 'V%d' % i, 'needs': ['V%d' % (i + 1), 'V%d' % (i + 2), 'W'], 'goals': ['G%d' % i], 'issue': i // 2} for i in range(n)],
            'goals': {'H%d' % i: '' for i in range(n)}}
    text = '\n'.join('%d tests: 1 passed, 1 failed' % i for i in range(3, n))
    before = '\n'.join('- Water the tomatoes in bed %d before the sun is on them.' % i for i in range(n))
    for name, settings, part, found in (
            ('plans', {'files': ['plan.json']}, Part('plan.json', json.dumps(plan, indent=1)), 3 * n + n // 2 + 2),
            ('records', {'documents': ['a.md']}, Part('a.md', text), n - 3),
            ('licences', {}, Part('requirements.txt', '\n'.join('soup-%d' % i for i in range(n))), n),
            ('guidance', {}, Part('AGENTS.md', 'Water them.', before=before), 101)):
        start = time.perf_counter()
        report = compile_plan(all_(*ext.checks_of(ext.find(name, folder(name)), settings)))(
            Input('change', (part,), tree=frozenset([part.name])))
        assert time.perf_counter() - start < 2 and len(report.findings) == found, (name, len(report.findings))


def test_what_a_manifest_names_is_reported_on_its_own_line():
    checks = ext.checks_of(ext.find('licences', folder('licences')))
    for name, text, lines in (
            ('requirements.txt', 'a_b\nA.b.C\ngit+https://git.example/soup\n-r ../more.txt\n', {1, 2, 3, 4}),
            ('package.json', '{"dependencies": {\n"b": "1",\n"@a/b": "1",\n"x": "npm:@c/b@2"}}', {2, 3, 4}),
            ('pyproject.toml', '# work it out\n[project]\ndynamic = ["dependencies"]\n', {0})):
        report = compile_plan(all_(*checks))(Input('change', (Part(name, text),), tree=frozenset([name])))
        assert {f.line for f in report.findings} == lines, report.findings


def test_the_checks_that_only_warn():
    settings = {'records': {'series': ['(\\d+)'], 'copies': [['a', 'b']]}, 'git-safety': {'roots': ['a1']}}
    made = [c for name in PACKS for c in ext.checks_of(ext.find(name, folder(name)), settings.get(name))]
    assert {c.name for c in made if c.level == WARN} == {'guidance.references', 'guidance.losses', 'guidance.prose', 'records.numbering'}
    assert {c.level for c in made} == {WARN, ENFORCE}
    # a record that cannot be read, such as a link, holds nothing up
    report = compile_plan(*(c for c in made if c.name == 'records.totals'))(Input('change', (Part('a.md', ''),), unread=('b.md',)))
    assert [f.level for f in report.findings] == [WARN]


@pytest.mark.parametrize(('expression', 'answer'), [
    ('MIT', True), ('GPL-3.0-only', False), ('GPL-3.0-only OR MIT', True), ('MIT or GPL-3.0-only', True), ('MIT AND GPL-3.0-only', False),
    ('GPL-3.0-only AND MIT', False), ('(MIT OR GPL-3.0-only) AND ISC', True), ('(GPL-3.0-only AND MIT) OR ISC', True), ('(GPL-3.0-only)', False),
    ('GPL-2.0-only WITH Classpath-exception-2.0', True), ('GPL-3.0-only WITH Classpath-exception-2.0', False), ('MIT WITH LLVM-exception', True),
    *[(x, None) for x in ('', 'MIT AND', 'OR MIT', '(MIT', '(MIT ISC)', 'MIT)', 'MIT ISC', 'MIT, ISC', 'MIT WITH', 'MIT WITH GPL-3.0-only', 'MIT WITH AdditionRef-No-Sale', 'WITH')]])
def test_an_expression_of_licences(expression, answer):
    allows, allowed = ext.find('licences', folder('licences')).checks.__globals__['allows'], {'MIT', 'ISC', 'GPL-2.0-only WITH Classpath-exception-2.0'}
    if answer is None:
        with pytest.raises(ValueError, match='expression|bracket|exception'):
            allows(expression, allowed)
    else:
        assert allows(expression, allowed) is answer


@pytest.mark.parametrize(('name', 'text', 'names'), [
    ('package.json', '{"dependencies": {"a": "npm:@b/c@1", "d": "e/f#v1", "g": "git+ssh://h/i", "j": "1", "k": "file:k", "l": "file:l.tgz", "m": "../m", "n": "./n.tgz"}}',
     ['npm:@b/c', 'github:e/f', 'git+ssh://h/i', 'npm:j', 'npm:k', 'file:l.tgz', 'npm:m', 'file:./n.tgz']),
    ('package.json', '{"overrides": {"a": "1", "b": {"c": "npm:d@1", "e": "$e"}}, "resolutions": {"f": "g/h"}, "pnpm": {"overrides": {"i": "git://j"}}}',
     ['git://j', 'github:g/h', 'npm:d']),
    ('Cargo.toml', '[dependencies]\na = "1"\nb = {package = "c"}\nd = {git = "https://e/f"}\n[patch.crates-io]\na = {git = "https://g"}\n'
     'h = {path = "h"}\n[replace]\n"i:1" = {git = "https://j"}\n', ['cargo:a', 'cargo:c', 'https://e/f', 'https://g', 'https://j']),
    ('requirements.txt', 'A_b[c]>=1\nd@https://e/f#sha256=1\ngit@g:h/i\n-e git+https://j/k@v1#egg=l\nfile:///m\n/n\n../o\n-i https://p\nq\\\nr\\\n  >=1\n',
     ['a-b', 'https://e/f', 'git@g:h/i', 'git+https://j/k@v1', 'file:///m', 'file:/n', 'qr']),
    ('pyproject.toml', '[tool.uv]\noverride-dependencies = ["a @ https://b/c"]\nconstraint-dependencies = ["x"]\n[tool.uv.sources]\n'
     'd = [{git = "https://e"}, {path = "f"}, {git = "https://f"}]\ng = {workspace = true}\n', ['https://b/c', 'https://e', 'https://f']),
    ('pyproject.toml', '[tool.poetry.dependencies]\npython = "3"\nh = {url = "https://i"}\nj = [{version = "1"}, {git = "https://k"}, {git = "https://l"}]\n'
     '[tool.poetry.group.x.dependencies]\nm = "1"\n[tool.poetry.dev-dependencies]\nn = "1"\n', ['https://i', 'j', 'https://k', 'https://l', 'm', 'n']),
    ('pyproject.toml', '[build-system]\nrequires = ["a"]\n[project]\ndependencies = ["b"]\noptional-dependencies.x = ["c"]\n[dependency-groups]\n'
     'd = ["d", {include-group = "e"}]\ne = [{include-group = "f"}]\n[tool.pdm.dev-dependencies]\nx = ["g"]\n', ['a', 'b', 'c', 'g', 'd']),
    ('pyproject.toml', '[tool.hatch.envs.x]\nextra-dependencies = ["a"]\noverrides.env.CI.dependencies = [{value = "b", if = ["1"]}]\n[tool.hatch.build]\n'
     'hooks.custom.dependencies = ["c"]\n[[tool.x.y]]\ndependencies = ["d"]\n[tool.hatch.build.targets.wheel]\nrequire-runtime-dependencies = true\n',
     ['a', 'b', 'c', 'd'])])
def test_what_a_dependency_is_judged_as(name, text, names):
    assert ext.find('licences', folder('licences')).checks.__globals__['reader'](name)(text) == names


def test_the_terms_come_from_every_file_that_the_variable_names(tmp_path, monkeypatch):
    for n, term in enumerate(('blue heron', 'egret')):
        (tmp_path / str(n)).write_text('terms = ["%s"]' % term)
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', os.pathsep.join(str(tmp_path / str(n)) for n in (0, 1)))
    report = compile_plan(*ext.checks_of(ext.find('disclosure', folder('disclosure'))))(
        Input('message', (Part('reply', 'An egret\nand a Blue Heron.', 'message'),)))
    assert [(f.line, f.why[-8:]) for f in report.findings] == [(1, 'number 2'), (2, 'number 1')]


@pytest.mark.parametrize(('text', 'why'), [
    (None, 'cannot be read'), ('blue heron', 'is not TOML'), ('terms = "blue heron"', 'one list'), ('terms = ["blue heron", 5]', 'one list'),
    ('blue_heron = []', 'one list'), ('terms = []\nblue_heron = 1', 'one list'), ('terms = ["x", "(blue heron"]', 'term 2 is not .* sign 1 '),
    ('terms = ["(?P=blue_heron)"]', 'term 1 is not .* sign 5 '), ('terms = ["(blue heron)*"]', 'term 1 matches an empty text')])
def test_a_list_of_terms_that_cannot_be_used_is_not_quoted(tmp_path, monkeypatch, text, why):
    path = tmp_path / 'blue-heron.toml'
    if text is not None:
        path.write_text(text)
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(path))
    with pytest.raises(ext.PackError, match=why) as e:
        ext.checks_of(ext.find('disclosure', folder('disclosure')))
    assert 'blue' not in str(e.value)


def test_prose_is_reported_on_its_own_line():
    checks = ext.checks_of(ext.find('guidance', folder('guidance')), {'sentence': 3})
    text = 'A b c.\n\n```\nx\n```\n\n# Heading\n\n| a |\n\nD e f g.\nH i j k.\n'
    report = compile_plan(all_(*checks))(Input('change', (Part('AGENTS.md', text),)))
    assert [f.line for f in report.findings] == [11, 12]


def test_a_passage_that_comes_again_is_named_once():
    repeats = ext.find('guidance', folder('guidance')).checks.__globals__['repeats']
    assert repeats('a b c d a b c d'.split(), 4) == [(0, 4)] and repeats('a b c d e a b c d e'.split(), 3) == [(0, 5)]


def test_a_plain_term_is_found_as_a_regular_expression_is():
    pack, rng = ext.find('disclosure', folder('disclosure')), random.Random(5)
    seen = set()
    for _ in range(3000):
        term, text = (''.join(rng.choice('abKk -\u017f\u212a'[:size]) for _ in range(length)) for size, length in ((6, 2), (8, 9)))
        plain, slow = (compile_plan(*ext.checks_of(pack, {'terms': [t]}))(Input('message', (Part('m', text, 'message'),))).findings
                       for t in (term, '(?:%s)' % term))
        assert plain == slow, (term, text)
        seen.add((bool(plain), text.isascii()))
    assert len(seen) == 4


def test_a_finding_of_disclosure_hides_the_term_unless_it_may_show_it():
    text = Input('change', (Part('soup/blue-heron.md', 'Add\nBLUE HERON soup\n'), Part('menu.md', 'blue heron\n')), unread=('blue heron.png',))
    pack = ext.find('disclosure', folder('disclosure'))
    hidden, shown = (compile_plan(*ext.checks_of(pack, {'terms': ['egret', 'blue[- ]heron'], 'show': show}))(text).findings for show in (False, True))
    assert {(f.where, f.line) for f in shown} == {('soup/blue-heron.md', 0), ('blue heron.png', 0), ('soup/blue-heron.md', 2), ('menu.md', 1)}
    assert {f.line for f in hidden} == {0, 1, 2} and {f.where for f in hidden} == {'menu.md', 'a file whose name holds a listed term'}
    assert 'heron' not in str(hidden).lower() and all('number 2' in f.why for f in hidden)
    assert all('heron"' in f.why.lower() for f in shown)


def test_disclosure_without_terms_could_not_check():
    pack, text = ext.find('disclosure', folder('disclosure')), Input('message', (Part('reply', 'Soup.', 'message'),))
    report = compile_plan(*ext.checks_of(pack))(text)
    assert report.outcome() == 'unchecked' and 'AGENT_VERIFIER_DISCLOSURE' in str(report.errors)
    assert compile_plan(*ext.checks_of(pack, {'required': False}))(text).outcome() == 'pass'


def test_the_template_is_a_pack_that_works(tmp_path):
    name = 'my-pack'
    pack = ext.find(name, os.path.join(ROOT, 'templates', 'pack', 'agent_verifier_my_pack'))
    assert fixtures.problems(pack) == []
    conf = config.Config(root=ROOT, packs={name: {'path': 'templates/pack/agent_verifier_my_pack'}}, suites={'x': {'all': [name]}})
    assert config.suite(conf, 'x') is not None
