"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import tomllib
import unicodedata

import pytest

from agent_verifier import ENFORCE, WARN, Finding, Input, Part, Report, all_, cli, compile_plan, config, ext, fixtures, output
from agent_verifier.edge import repository
from agent_verifier.match import matches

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
    *(('licences', {'packages': {'soup': x}}) for x in ({'version': '1'}, {'licence': 'MIT', 'version': 1}, {'licence': 'MIT', 'version': [1]}, {'licence': 'MIT', 'at': '1'}, {'licence': 'MIT AND'})),
    ('test-reports', {'skipped': -1}), ('test-reports', {'least': 0}),
    ('lifecycle-definition', {'files': []}), ('lifecycle-definition', {'files': ['./lifecycle.yaml']}), ('lifecycle-definition', {'adoption': ['/a.yaml']}),
    ('git-safety', {'protected': ['refs/heads/main']}), ('disclosure', {'seen': ['./assets/**']}), ('git-safety', {'protected_tags': ['/v*']})])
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
            ('12 tests: 9 passed', 'x'), ('[a](', 'x'), ('[a](<', 'x'), ('[a]: ', 'x'), ('`', ''), ('```', '`'), ('- ', 'x'), ('-r ', 'x'), ('soup', 'x'), ('soup==1', ' x'))
        for sign in (' ', 'a', '1', '(', '*', '-', '`', '\\')]


@pytest.mark.parametrize('name', ['AGENTS.md', 'a.py', 'requirements.txt', 'lifecycle.yaml'])
def test_no_text_takes_long(name):
    given = {'disclosure': {'terms': ['blue heron'], 'required': False}, 'records': {'documents': ['**']}, 'guidance': {}, 'licences': {'versions': True},
             'lifecycle-definition': {'adoption': ['*']}}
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
            ('licences', {'versions': True}, Part('package-lock.json', json.dumps({'packages': {'node_modules/soup-%d' % i: {'version': '1'} for i in range(n)}})), n),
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
     'hooks.custom.dependencies = ["c"]\n[[tool.x.y]]\ndependencies = ["d"]\n[tool.hatch.build.targets.wheel]\nrequire-runtime-dependencies = true\n[tool.z.dependencies]\n"@e/f" = "1"\n',
     ['a', 'b', 'c', 'd', '@e/f'])])
def test_what_a_dependency_is_judged_as(name, text, names):
    assert ext.find('licences', folder('licences')).checks.__globals__['reader'](name)(text) == names


@pytest.mark.parametrize(('name', 'text', 'held'), [
    ('uv.lock', 'version = 1\n[[package]]\nname = "Soup.Hot"\nversion = "2.0"\nsource = { registry = "https://pypi.org/simple" }\n'
     '[[package]]\nname = "a"\nversion = "1"\nsource = { git = "https://b/c?tag=v1#93f5" }\n[[package]]\nname = "d"\nversion = "4"\nsource = { url = "https://e/d.whl" }\n'
     '[[package]]\nname = "f"\nversion = "5"\nsource = { path = "f.whl" }\n' + ''.join('[[package]]\nname = "ours"\nsource = { %s = "." }\n' % x for x in ('editable', 'virtual', 'directory')),
     [('soup-hot', '2.0', 'soup-hot'), ('https://b/c', '93f5', 'a'), ('https://e/d.whl', '4', 'd'), ('f', '5', 'f')]),
    ('poetry.lock', '[[package]]\nname = "a"\nversion = "1"\n[[package]]\nname = "b"\nversion = "2"\n[package.source]\ntype = "legacy"\nurl = "https://index"\n'
     '[[package]]\nname = "c"\nversion = "3"\n[package.source]\ntype = "git"\nurl = "https://c"\nreference = "main"\nresolved_reference = "93f5"\n'
     '[[package]]\nname = "d"\nversion = "4"\n[package.source]\ntype = "url"\nurl = "https://d.whl"\n[[package]]\nname = "e"\nversion = "5"\n[package.source]\ntype = "file"\nurl = "e.whl"\n'
     '[[package]]\nname = "ours"\nversion = "1"\n[package.source]\ntype = "directory"\nurl = "."\n',
     [('a', '1', 'a'), ('b', '2', 'b'), ('https://c', '93f5', 'c'), ('https://d.whl', '4', 'd'), ('e', '5', 'e'), ('ours', '1', '')]),
    ('Cargo.lock', '[[package]]\nname = "ours"\nversion = "1"\n[[package]]\nname = "a"\nversion = "2"\nsource = "registry+https://x"\n'
     '[[package]]\nname = "b"\nversion = "3"\nsource = "git+https://b?branch=x#93f5"\n', [('cargo:ours', '1', ''), ('cargo:a', '2', 'cargo:a'), ('https://b', '93f5', 'cargo:b')]),
    ('package-lock.json', json.dumps({'packages': {
        '': {'name': 'ours', 'version': '1'}, 'node_modules/@a/b': {'version': '2'}, 'node_modules/c/node_modules/@a/b': {'version': '3'}, 'node_modules/d': {'name': 'e', 'version': '4', 'peerDependencies': {'m': '1'}, 'peerDependenciesMeta': {'m': {'optional': True}}},
        'tools/f/node_modules/i': {'resolved': 'git://i#a1'}, 'tools/f': {'version': '5', 'dependencies': {'g': 'github:h/g', 'i': 'h/i', 'j': 'h/j'},
                                                                              'peerDependencies': {'k': '1', 'l': '1'}, 'peerDependenciesMeta': dict.fromkeys('kl', {'optional': True})},
        'node_modules/k': {'resolved': 'k', 'link': True}, 'node_modules/f': {'resolved': 'tools/f', 'link': True}, 'node_modules/g': {'version': '6', 'resolved': 'git+ssh://git@h/g.git#93f5'}}}),
     [('npm:@a/b', '2', 'npm:@a/b'), ('npm:@a/b', '3', 'npm:@a/b'), ('npm:e', '4', 'npm:e'), ('git://i', 'a1', 'git://i'), ('npm:f', '5', ''),
      ('git+ssh://git@h/g.git', '93f5', 'git+ssh://git@h/g.git'), ('', '', 'github:h/g'), ('', '', 'github:h/i'), ('', '', 'npm:l')])])
def test_what_a_lock_file_holds(name, text, held):
    assert list(ext.find('licences', folder('licences')).checks.__globals__['LOCKS'][name](text)) == held


def test_a_new_version_asks_for_its_licence_again():
    def found(record, version, *more):
        settings = {'versions': True, 'packages': {'soup': record}}
        checks = [c for c in ext.checks_of(ext.find('licences', folder('licences')), settings) if c.name == 'licences.versions']
        lock = Part('app/uv.lock', '[[package]]\nname = "soup"\nversion = "%s"\n' % version)     # it comes though the change leaves it alone
        assert all(matches(x, checks[0].needs) for x in (lock.name, 'uv.lock', 'pylock.dev.toml', 'app/soup.py.lock'))
        return [f.why for f in compile_plan(*checks)(Input('change', (Part('app/pyproject.toml', '[project]\ndependencies = ["soup>=1"]'),), still=(lock,) if version else ())).findings]
    read = {'licence': 'MIT', 'version': ['1.2', '1.1']}
    assert found(read, '1.2') == found(read, 'v1.1.0') == found({'licence': 'MIT', 'version': 'v1.2.0'}, '1.2') == []
    assert found({'licence': 'MIT', 'version': '*'}, '7') == found({'licence': 'MIT', 'version': '*'}, None) == []
    assert found(read, '1.3') == ['soup 1.3 is in use, and its licence was read at 1.1, 1.2']
    assert found('MIT', '1.3') == ['soup 1.3 is in use, and its licence was read for no version']
    assert found({'licence': 'MIT', 'version': '1.2+hot'}, '1.2+hot.0') == ['soup 1.2+hot.0 is in use, and its licence was read at 1.2+hot']
    assert found(read, None) == ['no lock file and no pin says which version of soup is in use']
    assert found({'licence': 'MIT'}, '1.3') and found({'licence': 'GPL-3.0-only', 'version': '1.3'}, '1.3') == ['soup is under GPL-3.0-only, which is not allowed']


HERON = Input('message', (Part('reply', 'An egret\nand a Blue Heron.', 'message'),))


def test_the_terms_come_from_every_file_that_the_variable_names(tmp_path, monkeypatch):
    for n, text in enumerate(('\ufeff# birds\r\n\r\nblue heron\r\n', 'zone\regret\r')):         # as another editor writes them
        (tmp_path / str(n)).write_text(text, encoding='utf-8', newline='')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', os.pathsep.join(str(tmp_path / str(n)) for n in (0, 1)))
    report = compile_plan(*ext.checks_of(ext.find('disclosure', folder('disclosure'))))(HERON)
    assert [(f.rule, f.line, f.why) for f in report.findings] == [
        ('disclosure.terms', 1, 'a listed term is here: list 2, line 2'), ('disclosure.terms', 2, 'a listed term is here: list 1, line 3')]


@pytest.mark.parametrize(('text', 'why'), [
    (None, 'cannot be read'), (b'blue heron\xe9', 'not in UTF-8'), ('# blue heron', 'asks for nothing'), ('re:(blue heron', 'line 1 .* sign 1 '),
    ('x\nre:(?P=blue_heron)', 'line 2 .* sign 5 '), ('re:(blue heron)*', 'line 1 matches an empty text'), ('blue heron # x', 'line 1 has a comment'),
    ('blue:\nauthor:(blue', 'line 2 is not a regular'), ('terms = ["blue heron"]', 'line 1 is TOML'), ('zone:', 'line 1 is empty after zone:'), ('private:blue', 'line 1 needs an owner')])
def test_a_list_of_terms_that_cannot_be_used_is_not_quoted(tmp_path, monkeypatch, text, why):
    path = tmp_path / 'blue-heron.txt'
    if text is not None:
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(path))
    with pytest.raises(ext.PackError, match=why) as e:
        ext.checks_of(ext.find('disclosure', folder('disclosure')))
    assert 'blue' not in str(e.value)


@pytest.mark.parametrize('kind', ['toml', 'json', 'yaml', 'YML'])
def test_a_list_in_another_format_is_not_taken_for_terms(tmp_path, monkeypatch, kind):
    (tmp_path / ('blue-heron.' + kind)).write_text('terms = ["blue heron"]')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / ('blue-heron.' + kind)))
    with pytest.raises(ext.PackError, match='plain text') as e:
        ext.checks_of(ext.find('disclosure', folder('disclosure')))
    assert 'blue' not in str(e.value)


def test_a_pattern_sees_lines_whatever_ends_them():
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['re:^hx-1$'], 'required': False})
    for text, line in (('hx-1', 1), ('\ufeffhx-1\r\n', 1), ('\nhx-1\n', 2), ('one\r\nhx-1\r\n', 2), ('one\rhx-1\rtwo', 2), ('one hx-1', None)):
        report = compile_plan(*checks)(Input('message', (Part('reply', text, 'message'),)))
        assert [f.line for f in report.findings] == ([line] if line else []), text


@pytest.mark.parametrize(('to', 'holds'), [
    ('https://git.example/kitchen/recipes.git', False), ('git@git.example:Kitchen/recipes', False), ('https://me:key@git.example/kitchen/recipes/', False),
    ('ssh://git@bakery.example/oven/logs', False), ('https://git.example/oven/logs', True), ('https://git.example/kitchen/menus', True),
    ('https://git.example/other/recipes', True), ('https://git.example/bakery.example/oven/logs', True), ('https://git.example/group/kitchen/recipes', True), ('/srv/git/kitchen/recipes', True), ('', True)])
def test_a_list_does_not_hold_for_its_own_private_repositories(tmp_path, monkeypatch, to, holds):
    (tmp_path / 'a').write_text('blue heron\nzone:+0000\nprivate: kitchen/recipes\nPrivate:bakery.example/oven/logs')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / 'a'))
    plan = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')))))
    parts = (Part('menu.md', 'Blue Heron'), Part('a.bin', '\0', 'data'), Part('commit 1', 'A Cook <cook@kitchen.example> +0900', 'person'))
    assert len(plan(Input('commits', parts, to=to, unread=('film.mp4',))).findings) == (4 if holds else 0)


@pytest.mark.parametrize('coding', ['utf-8', 'utf-8-sig', 'latin-1', 'utf-16', 'utf-16-le'])
@pytest.mark.parametrize('form', ['NFC', 'NFD'])
def test_a_term_is_found_however_a_pushed_file_is_written(coding, form):
    text = unicodedata.normalize(form, 'Two\r\nGr\u00fcne \u00c4pfel\r\n')
    if form == 'NFD' and coding in ('latin-1', 'utf-16-le'):
        return                                          # the first has no signs to write that, and nothing tells the second from other data
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['gr\u00fcne \u00e4pfel'], 'required': False, 'seen': ['a.txt']})
    parts = tuple(Part('a.txt', read, kind, commit='1a2b3c4d5e6f') for kind, read in repository._readings(text.encode(coding)))
    report = compile_plan(*checks)(Input('commits', parts, to='x'))
    assert [(f.where, f.line) for f in report.findings] == [('a.txt in commit 1a2b3c4d5', 2)]


def test_prose_is_reported_on_its_own_line():
    checks = ext.checks_of(ext.find('guidance', folder('guidance')), {'sentence': 3})
    text = 'A b c.\n\n```\nx\n```\n\n# Heading\n\n| a |\n\nD e f g.\nH i j k.\n'
    report = compile_plan(all_(*checks))(Input('change', (Part('AGENTS.md', text),)))
    assert [f.line for f in report.findings] == [11, 12]


def test_a_passage_that_comes_again_is_named_once():
    repeats = ext.find('guidance', folder('guidance')).checks.__globals__['repeats']
    assert repeats('a b c d a b c d'.split(), 4) == [(0, 4)] and repeats('a b c d e a b c d e'.split(), 3) == [(0, 5)]


def test_what_makes_the_search_fast_hides_nothing():
    pack, rng = ext.find('disclosure', folder('disclosure')).checks.__globals__, random.Random(5)
    seen = set()
    for _ in range(3000):
        term, text = (''.join(rng.choice('sikK -\u017f\u0131\u0130\u212a\n'[:size]) for _ in range(length)) for size, length in ((6, 3), (11, 9)))
        if not term.strip():
            continue
        for start in ('', 're:'):
            fast, slow = (pack['read']('a list', [start + term]) for _ in range(2))
            slow.terms = [(which, pattern, ()) for which, pattern, _ in slow.terms]
            found = list(pack['hits'](text, [fast]))
            assert found == list(pack['hits'](text, [slow])), (start, term, text)
            seen.add((bool(found), text.isascii(), start))
    assert len(seen) == 8


def test_a_finding_of_disclosure_hides_the_term_unless_it_may_show_it():
    text = Input('change', (Part('soup/blue-heron.md', 'Add\nBLUE HERON soup\n'), Part('menu.md', 'blue heron\n')), unread=('blue heron.png',))
    pack = ext.find('disclosure', folder('disclosure'))
    hidden, shown = (compile_plan(*ext.checks_of(pack, {'terms': ['egret', 'blue heron'], 'required': False, 'show': show}))(text).findings for show in (False, True))
    assert {(f.where, f.line) for f in shown} == {('soup/blue-heron.md', 0), ('blue heron.png', 0), ('soup/blue-heron.md', 2), ('menu.md', 1)}
    assert {f.line for f in hidden} == {0, 1, 2} and {f.where for f in hidden} == {'menu.md', 'a place whose name holds a listed term'}
    assert {f.hides for f in hidden} == {'', 'soup/blue-heron.md', 'blue heron.png'} and {f.hides for f in shown} == {''}
    assert 'heron' not in str([(f.where, f.why, f.fix) for f in hidden]).lower() and all('settings.terms, line 2' in f.why for f in hidden)
    assert all('heron"' in f.why.lower() for f in shown)


@pytest.fixture
def kitchen(tmp_path, monkeypatch):
    """A repository whose hook is `disclosure`, with a private list, and git in it."""
    def git(*args):
        who = ['-c', 'user.name=A Cook', '-c', 'user.email=cook@kitchen.example', '-c', 'commit.gpgsign=false']
        return subprocess.run(['git', '-C', str(tmp_path / 'shop'), *who, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()

    env = {**os.environ, 'TZ': 'UTC', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(tmp_path / 'shop')], check=True, env=env)
    subprocess.run(['git', 'init', '-q', '--bare', str(tmp_path / 'there')], check=True, env=env)
    (tmp_path / 'verifier.toml').write_text(
        '[pack.disclosure]\npath = "disclosure"\n[suite.pre-push]\nall = ["disclosure"]\n')
    (tmp_path / 'disclosure').symlink_to(folder('disclosure'))
    (tmp_path / 'list.txt').write_text('blue heron\nzone:+0000\nauthor:.* <.*@kitchen\\.example>\n')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / 'list.txt'))
    git.root = tmp_path / 'shop'
    return git


def push(git, capsys, monkeypatch, *more, ref='refs/heads/main'):
    there = str(git.root.parent / 'there')
    monkeypatch.setattr('sys.stdin', io.StringIO('%s %s %s %s\n' % (ref, git('rev-parse', ref), ref, '0' * 40)))
    code = cli.main(['--root', str(git.root), '--config', str(git.root.parent), 'run', 'pre-push', *more, '--push', 'origin', there])
    said = capsys.readouterr()
    return code, said.out + said.err


def test_a_push_is_refused_for_what_only_a_commit_on_its_way_holds(kitchen, capsys, monkeypatch):
    for text in ('Soup.\n', 'Soup.\nFor Blue Heron.\n', 'Soup.\n'):
        (kitchen.root / 'menu.md').write_text(text)
        kitchen('add', '-A')
        kitchen('commit', '-qm', 'Change the menu')
    code, said = push(kitchen, capsys, monkeypatch)
    at = kitchen('rev-parse', 'HEAD~1')[:9]
    assert code == 1 and 'menu.md in commit %s:2' % at in said and 'list 1, line 1' in said and 'heron' not in said.lower()
    kitchen('reset', '-q', '--soft', 'HEAD~2')
    assert push(kitchen, capsys, monkeypatch)[0] == 0


@pytest.mark.parametrize('form', ['text', 'json'])
def test_nothing_that_the_command_says_names_a_hidden_file(kitchen, capsys, monkeypatch, form):
    monkeypatch.setattr(repository, 'SENT', 100)
    (kitchen.root / 'blue heron \u00e9.bin').write_bytes(bytes(200))
    kitchen('add', '-A')
    kitchen('commit', '-qm', 'Add a picture')
    code, said = push(kitchen, capsys, monkeypatch, '--format', form)
    assert code == 1 and 'heron' not in said and '(hidden)' in said and 'nobody looked' in said


def test_no_other_check_names_a_branch_with_a_term(kitchen, capsys, monkeypatch):
    (kitchen.root.parent / 'verifier.toml').write_text('[pack.disclosure]\npath = "disclosure"\n[pack.git-safety]\npath = "git-safety"\n'
                                                       '[pack.git-safety.settings]\nprotected = ["blue-heron"]\n[suite.pre-push]\nall = ["disclosure", "git-safety"]\n')
    (kitchen.root.parent / 'git-safety').symlink_to(folder('git-safety'))
    kitchen('commit', '-q', '--allow-empty', '-m', 'x')
    monkeypatch.setattr('sys.stdin', io.StringIO('x %s refs/heads/blue-heron %s\n' % (kitchen('rev-parse', 'HEAD'), 'ab' * 20)))
    code = cli.main(['--root', str(kitchen.root), '--config', str(kitchen.root.parent), 'run', 'pre-push', '--push', 'x', str(kitchen.root.parent / 'there')])
    said = ''.join(capsys.readouterr())
    assert code == 1 and 'git-safety' in said and 'refs/heads/(hidden)' in said and 'heron' not in said


def test_many_names_are_hidden_fast():
    findings = [Finding('t.x', 'blue-heron/%d.md' % n, 'x', hides='blue-heron/%d.md' % n) for n in range(4000)]
    start = time.perf_counter()
    report, _ = output.without_hidden(Report(findings=findings))
    assert {f.where for f in report.findings} == {'(hidden)'} and time.perf_counter() - start < 2


@pytest.mark.parametrize('zero', ['', '\0'])
def test_a_term_that_was_there_before_is_not_new_in_a_file_with_zeros(zero):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['blue heron'], 'required': False, 'seen': ['a']})
    old, new = (zero.join(x) + zero for x in ('Soup\nBlue Heron\n', 'Bread\nBlue Heron\n'))
    found = [len(compile_plan(*checks)(Input('commits', (Part('a', new, 'data', before),), to='x')).findings) for before in (None, old)]
    assert found == [1, 0]


def test_what_an_agent_posts_is_held_to_the_list_and_not_quoted(kitchen):
    home, src = str(kitchen.root.parent), os.path.join(ROOT, 'src')
    (kitchen.root.parent / 'verifier.toml').write_text(
        '[pack.disclosure]\npath = "disclosure"\n[suite.before-tool]\nall = [{ when = { tool = "post_*" }, run = "disclosure" }]\n')
    given = {'text': 'For Blue Heron', 'files': {'blue heron \u00e9.md': 'BLUE heron'}}
    event = json.dumps({'event': 'before-tool', 'tool': {'name': 'post_note', 'input': given}})
    r = subprocess.run([sys.executable, '-m', 'agent_verifier', '--config', home, 'decide'], input=event, env={**os.environ, 'PYTHONPATH': src},
                       capture_output=True, text=True)
    answer = json.loads(r.stdout)
    assert answer['decision'] == 'deny' and len(answer['findings']) == 3 and 'heron' not in (r.stdout + r.stderr).lower()


@pytest.fixture
def read(kitchen):
    """The same repository, whose hook also asks for the notes of two readers."""
    (kitchen.root.parent / 'readings').symlink_to(folder('readings'))
    (kitchen.root.parent / 'verifier.toml').write_text(
        '[pack.disclosure]\npath = "disclosure"\n[pack.readings]\npath = "readings"\nsettings = { by = ["one", "two/b"] }\n'
        '[suite.pre-push]\ngate = ["disclosure", "readings"]\n')
    for text in ('Soup.\n', 'Soup and bread.\n'):
        (kitchen.root / 'menu.md').write_text(text)
        kitchen('add', '-A')
        kitchen('commit', '-qm', 'Change the menu')

    def note(name, at='HEAD', text='Nothing found, main too'):
        kitchen('notes', '--ref=' + name, 'add', '-f', '-m', text, at)
    kitchen.note = note
    return kitchen


def test_a_push_waits_for_each_reader_of_each_commit(read, capsys, monkeypatch):
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and said.count('is missing') == 4 and said.count('fix') == 1 and 'does not name' not in said
    for name in ('one', 'two/b'):
        for at in ('HEAD', 'HEAD~1'):
            read.note(name, at)
    assert push(read, capsys, monkeypatch)[0] == 0
    read.note('two/b', text='Nothing found')
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'branch main: enforce: the note of two/b on commit %s does not name it' % read('rev-parse', 'HEAD')[:9] in said
    read.note('two/b', text='line 3: the name of a guest')
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'the note of two/b says something other than "nothing found"' in said and 'guest' not in said
    read.note('two/b')
    assert push(read, capsys, monkeypatch)[0] == 0
    read('notes', '--ref=two/b', 'append', '-m', 'line 3: the name of a guest', 'HEAD')             # found later
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'the note of two/b says something other' in said and 'guest' not in said
    read.note('two/b')
    read('commit', '-q', '--amend', '-m', 'Change it')              # another commit, so nobody has read it
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and said.count('is missing') == 2 and read('rev-parse', 'HEAD~1')[:9] not in said


def test_a_tag_with_a_message_is_read_by_itself(read, capsys, monkeypatch):
    read('tag', '-a', 'v1', '-m', 'The first menu')
    for name in ('one', 'two/b'):
        for at in ('HEAD', 'HEAD~1'):
            read.note(name, at, 'nothing found, main, v1 too')
    ref = 'refs/tags/v1'
    code, said = push(read, capsys, monkeypatch, ref=ref)
    assert code == 1 and said.count('commit %s: enforce: the note' % read('rev-parse', ref)[:9]) == 2
    read.note('one', ref, 'nothing found, v1 too')
    read.note('two/b', ref, 'nothing found')
    code, said = push(read, capsys, monkeypatch, ref=ref)
    assert code == 1 and 'tag v1: enforce: the note of two/b on commit %s does not name it' % read('rev-parse', ref)[:9] in said and said.count('enforce') == 1
    read.note('two/b', ref, 'nothing found, v1 too')
    assert push(read, capsys, monkeypatch, ref=ref)[0] == 0


@pytest.mark.parametrize('copied, variable, code', [
    (['refs/notes/two/b'], '', 2), (['refs/notes/one', 'refs/notes/others'], '', 2), (['refs/notes/[^x]*/b'], '', 2), (['refs/notes/others'], '', 1), (['refs/notes/two'], '', 1),
    (['*'], '', 1), ([], '*', 2), ([], 'refs/notes/others:notes/*', 2), ([], 'refs/notes/others', 1)])
def test_no_note_counts_that_git_can_have_copied(read, capsys, monkeypatch, copied, variable, code):
    monkeypatch.setenv('GIT_NOTES_REWRITE_REF', variable)
    for x in copied:
        read('config', '--add', 'notes.rewriteRef', x)
    for name in ('one', 'two/b'):
        for at in ('HEAD', 'HEAD~1'):
            read.note(name, at)
    read('commit', '-q', '--amend', '-m', 'For another guest')
    assert push(read, capsys, monkeypatch)[0] == code


def test_a_gate_does_not_go_on_where_no_reader_is_named(read, capsys, monkeypatch):
    conf = read.root.parent / 'verifier.toml'
    conf.write_text(conf.read_text().replace('settings = { by = ["one", "two/b"] }\n', ''))
    code, said = push(read, capsys, monkeypatch)
    assert code == 3 and 'nobody is named who reads what goes out' in said


def test_nobody_is_asked_to_read_what_is_refused_anyway(read, capsys, monkeypatch):
    read('commit', '-q', '--allow-empty', '-m', 'For Blue Heron')
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'disclosure.terms' in said and 'readings' not in said


def test_the_notes_themselves_are_no_part_of_the_history(read, capsys):
    for at in ('HEAD', 'HEAD~1'):
        for name in ('one', 'two/b'):
            read.note(name, at, 'nothing found')
    run = ['--root', str(read.root), '--config', str(read.root.parent), 'run', 'pre-push']
    assert cli.main([*run, '--history']) == 0
    read.note('others')
    assert cli.main([*run, '--history']) == 1 and capsys.readouterr().out.count('is missing') == 2


def test_a_text_is_known_by_the_id_that_git_gives_it(read, tmp_path, capsys):
    (tmp_path / 'draft.md').write_text('Soup, caf\u00e9.\n', encoding='utf-8')
    run = ['--root', str(read.root), '--config', str(read.root.parent), 'run', 'pre-push', '--message', str(tmp_path / 'draft.md')]
    at = read('hash-object', str(tmp_path / 'draft.md'))
    assert cli.main(run) == 1 and capsys.readouterr().out.count(at) == 2
    for name in ('one', 'two/b'):
        read.note(name, at, 'nothing found')
    assert cli.main(run) == 0
    (tmp_path / 'draft.md').write_bytes(b'Hot soup.\r\n')
    capsys.readouterr()
    assert cli.main(run) == 1
    at = re.search('on ([0-9a-f]{40}) is missing', capsys.readouterr().out)[1]          # not what git gives the file, so the finding says it
    for name in ('one', 'two/b'):
        read.note(name, at, 'nothing found')
    assert cli.main(run) == 0


def test_where_nobody_looks_for_notes_the_answer_is_not_a_pass():
    checks = ext.checks_of(ext.find('readings', folder('readings')), {'by': ['one']})
    assert compile_plan(*checks)(HERON).outcome() == 'unchecked'
    for settings, why in (({'by': ['one'], 'says': ' '}, 'says must not be empty'), ({'by': ['one', '']}, 'by must not hold an empty name')):
        with pytest.raises(ext.PackError, match=why):
            ext.checks_of(ext.find('readings', folder('readings')), settings)


def test_who_made_a_commit_and_in_which_time_zone_is_held_to_the_list(kitchen, capsys, monkeypatch):
    kitchen('commit', '-q', '--allow-empty', '-m', 'x', '--author', 'A Cook <cook@home.example>', '--date', '1700000000 +0900')
    code, said = push(kitchen, capsys, monkeypatch)
    assert code == 1 and said.count('disclosure.people') == 2 and 'home' not in said and '0900' not in said


@pytest.mark.parametrize(('settings', 'private', 'outcome'), [
    ({}, None, 'unchecked'), ({'terms': ['tern']}, None, 'unchecked'), ({}, 'zone:+0000', 'unchecked'), ({}, 'author:.*', 'unchecked'), ({}, 'tern', 'pass'), ({}, 'soup', 'fail'),
    ({'required': False}, None, 'pass'), ({'required': False, 'terms': ['soup']}, None, 'fail')])
def test_disclosure_without_a_private_list_could_not_check(tmp_path, monkeypatch, settings, private, outcome):
    if private:
        (tmp_path / 'a').write_text(private)
        monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / 'a'))
    checks = [c for c in ext.checks_of(ext.find('disclosure', folder('disclosure')), settings) if c.name == 'disclosure.terms']
    report = compile_plan(*checks)(Input('message', (Part('reply', 'Soup.', 'message'),)))
    assert len(checks) == 1 and report.outcome() == outcome and ('AGENT_VERIFIER_DISCLOSURE' in str(report.errors)) is (outcome == 'unchecked')


def test_the_template_is_a_pack_that_works(tmp_path):
    name = 'my-pack'
    pack = ext.find(name, os.path.join(ROOT, 'templates', 'pack', 'agent_verifier_my_pack'))
    assert fixtures.problems(pack) == []
    conf = config.Config(root=ROOT, packs={name: {'path': 'templates/pack/agent_verifier_my_pack'}}, suites={'x': {'all': [name]}})
    assert config.suite(conf, 'x') is not None


def test_what_is_no_test_report_is_never_a_pass(tmp_path, capsys):
    (tmp_path / 'verifier.toml').write_text('[pack.test-reports]\npath = %s\n[suite.tests]\nall = ["test-reports"]\n' % json.dumps(folder('test-reports')))
    good, bad = tmp_path / 'good.xml', tmp_path / 'bad.xml'
    good.write_text('<?xml version="1.0"?><testsuites><testsuite tests="1"><testcase name="soup"/></testsuite></testsuites>')
    run = ['--root', str(tmp_path), 'run', 'tests', '--message', str(good)]
    assert cli.main(run) == 0
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">%s]><testsuite><testcase name="&j;"/></testsuite>' % ''.join(
        '<!ENTITY %s "%s">' % (chr(98 + n), '&%s;' % chr(97 + n) * 10) for n in range(9))
    for text in ('12 passed', '<html><testcase/></html>', '<testsuite><testcase name="soup"/>', '<testsuite tests="many"/>', '<testsuite tests="1" skipped="-3"/>', bomb):
        bad.write_text(text)
        assert cli.main([*run, str(bad)]) == 3, text
        assert 'bad.xml cannot be read as a test report' in capsys.readouterr().out
    bad.write_text('')
    assert cli.main([*run, str(bad)]) == 4                                  # nothing in it, so nothing was checked


def test_skipped_tests_are_named_as_far_as_there_is_room():
    check, = ext.checks_of(ext.find('test-reports', folder('test-reports')), {})
    report = '<testsuite><testcase name="salt"/>%s</testsuite>' % ''.join('<testcase classname="soup" name="test_%d"><skipped/></testcase>' % n for n in range(500))
    found, = compile_plan(check)(Input('message', (Part('report.xml', report, 'message'),))).findings
    assert found.why.startswith('500 of 501 tests were skipped, and at most 0 may be, such as soup.test_0, soup.test_1, ')
    assert len(found.why) <= output.LONGEST
