"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import base64
import gzip
import html
import io
import json
import os
import quopri
import random
import re
import string
import subprocess
import sys
import time
import tomllib
import unicodedata
import urllib.parse
import zlib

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
    report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')))))(HERON)
    assert [(f.rule, f.line, f.why) for f in report.findings] == [
        ('disclosure.terms', 1, 'a listed term is here: list 2, line 2'), ('disclosure.terms', 2, 'a listed term is here: list 1, line 3')]


@pytest.mark.parametrize(('text', 'why'), [
    (None, 'cannot be read'), (b'blue heron\xe9', 'not in UTF-8'), ('# blue heron', 'asks for nothing'), ('re:(blue heron', 'line 1 .* sign 1 '),
    ('x\nre:(?P=blue_heron)', 'line 2 .* sign 5 '), ('x\n\u200b\u2060', 'line 2 has no sign that can be seen'), ('re:(blue heron)*', 'line 1 matches an empty text'), ('blue heron # x', 'line 1 has a comment'), ('blue tit; blue heron', 'line 1 holds more than one'), ('blue tit\theron', 'line 1 holds more than one'),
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
    for text in ('terms = ["blue heron"]', '- blue heron', '["blue heron"]'):
        (tmp_path / ('blue-heron.' + kind)).write_text(text)
        monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / ('blue-heron.' + kind)))
        with pytest.raises(ext.PackError, match='plain text') as e:
            ext.checks_of(ext.find('disclosure', folder('disclosure')))
        assert 'blue' not in str(e.value)


def test_a_pattern_sees_lines_whatever_ends_them():
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['re:^hx-1$'], 'required': False})
    for text, line in (('hx-1', 1), ('\ufeffhx-1\r\n', 1), ('\nhx-1\n', 2), ('one\r\nhx-1\r\n', 2), ('one\rhx-1\rtwo', 2), ('one hx-1', None)):
        report = compile_plan(all_(*checks))(Input('message', (Part('reply', text, 'message'),)))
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
    assert [f.level for f in plan(Input('commits', parts, to=to, unread=('film.mp4',))).findings] == ([3] * 4 if holds else [1] * 2)       # what nobody could read is still named


@pytest.mark.parametrize('coding', ['utf-8', 'utf-8-sig', 'latin-1', 'utf-16', 'utf-16-le'])
@pytest.mark.parametrize('form', ['NFC', 'NFD'])
def test_a_term_is_found_however_a_pushed_file_is_written(coding, form):
    text = unicodedata.normalize(form, 'Two\r\nGr\u00fcne \u00c4pfel\r\n')
    if form == 'NFD' and coding in ('latin-1', 'utf-16-le'):
        return                                          # the first has no signs to write that, and nothing tells the second from other data
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['gr\u00fcne \u00e4pfel'], 'required': False, 'seen': ['a.txt']})
    parts = tuple(Part('a.txt', read, kind, commit='1a2b3c4d5e6f') for kind, read in repository._readings(text.encode(coding)))
    report = compile_plan(all_(*checks))(Input('commits', parts, to='x'))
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
    for n in range(900):
        signs = 'sikK -\u017f\u0131\u0130\u212a\n1\u0441\u200b'[:rng.choice((6, 14))]
        term, text = ''.join(rng.choice(signs) for _ in range(rng.choice((3, 5, 9)))), ''.join(rng.choice(signs[:4] if n % 2 else signs) for _ in range(12))
        if n % 3 == 0:                                  # nearly the same
            text = ' ' + ''.join(rng.choice((x, x.upper(), x + rng.choice(' -\u200b'))) for x in (term if rng.random() < .8 else term[1:]))
        if not term.replace('\u200b', '').strip():
            continue
        for start in ('', 're:'):
            some, read = pack['read']('a list', [start + term]), pack['read_as'](pack['even'](text))
            made = some.terms[0]
            slow = any(made.made.search(t.one) or (made.made if start else made.plain).search(t.text) and (start or not term.isascii()) for t in read)
            assert any(pack['hits'](read, [some])) == bool(slow), (start, term, text)
            seen.add((bool(slow), text.isascii(), len(term), start))
    assert len(seen) == 24


HEX, UPPER, WORD, SAFE = '0123456789abcdef', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567', string.ascii_letters + string.digits, string.ascii_letters + string.digits + '-_'
BEGIN, END = '-----BEGIN %s' + 'PRIVATE KEY-----', '-----END ' + 'PRIVATE KEY-----'
# each kind of key, as fixed signs and (signs, how many of them), because a whole one here would be taken for a real one
SHAPES = [
    ('a private key', BEGIN % '' + '\n', (WORD, 64)), ('a private key', '"' + BEGIN % 'RSA ' + '\\n', (WORD, 64)),
    ('a private key', 'Private-Lines: 1\n', (WORD, 48)), ('an AWS secret', 'aws-secret-access-key: ', (WORD, 40)), ('an AWS secret', 'AWS_SECRET_KEY => "', (WORD, 40)),
    ('a private key', '-----BEGIN PGP ' + 'PRIVATE KEY BLOCK-----\n\n', (WORD, 64)), ('a private key', BEGIN % 'RSA ' + '\nProc-Type: 4,ENCRYPTED\n', (WORD, 64)),
    ('an age key', 'AGE-SECRET-KEY-1', (UPPER, 58)), ('an AWS key', 'AKIA', (UPPER, 16)), ('an AWS key', 'ASIA', (UPPER, 16)), ('an AWS secret', 'aws_secret_access_key = ', (WORD, 40)), ('an AWS secret', 'awsSecretAccessKey: ', (WORD, 40)),
    ('an AWS secret', '"SecretAccessKey": "', (WORD, 40)), ('an Azure key', 'AccountKey=', (WORD, 86), '=='), ('an Azure key', 'SharedAccessKey=', (WORD, 43), '='),
    ('a Google key', 'AIza', (SAFE, 34), 'x'), ('a Google secret', 'GOCSPX-', (SAFE, 27), 'x'), ('a Google token', 'ya29.', (SAFE, 60)), *(('a GitHub token', 'gh%s_' % x, (WORD, 36)) for x in 'pousr'),
    ('a GitHub token', 'github_pat_', (WORD, 22), '_', (WORD, 59)), ('a GitLab token', 'glpat-', (SAFE, 20)), ('a GitLab token', 'glrt-', (SAFE, 20)),
    ('a Slack token', 'xoxb-', ('0123456789', 12), '-', (WORD, 24)), ('a Slack token', 'xoxe.xoxp-1-', (WORD, 60)), ('a Slack token', 'xapp-1-', (UPPER, 11), '-', (HEX, 64)),
    ('a Slack address to post to', 'https://hooks.slack.com/services/', (UPPER, 9), '/', (UPPER, 11), '/', (WORD, 24)),
    ('a Discord address to post to', 'https://discord.com/api/webhooks/', ('0123456789', 18), '/', (SAFE, 68)), ('a Telegram token', '1', ('0123456789', 9), ':AA', (SAFE, 32), 'x'),
    ('an Anthropic key', 'sk-ant-api03-', (SAFE, 95)), ('an OpenAI key', 'sk-', (WORD, 20), 'T3BlbkFJ', (WORD, 20)), ('an OpenAI key', 'sk-proj-', (SAFE, 74), 'T3BlbkFJ', (SAFE, 74)),
    ('an OpenAI key', 'sk-svcacct-', (SAFE, 60)), ('a Hugging Face token', 'hf_', (WORD, 34)), ('a Stripe key', 'sk_live_', (WORD, 24)), ('a Stripe key', 'rk_live_', (WORD, 24)),
    ('a Stripe secret', 'whsec_', (WORD, 32)), ('a Shopify token', 'shpat_', (HEX, 32)), ('an npm token', 'npm_', (WORD, 36)), ('a PyPI token', 'pypi-', (SAFE, 160)),
    ('a RubyGems key', 'rubygems_', (HEX, 48)), ('a Docker token', 'dckr_pat_', (SAFE, 27)), ('a DigitalOcean token', 'dop_v1_', (HEX, 64)),
    ('a SendGrid key', 'SG.', (SAFE, 22), '.', (SAFE, 42), 'x'), ('a Twilio key', 'SK', (HEX, 32)), ('a Databricks token', 'dapi', (HEX, 32)), ('a Vault token', 'hvs.', (SAFE, 24)),
    ('a Terraform token', (WORD, 14), '.atlasv1.', (SAFE, 67)), ('an Atlassian token', 'ATATT3', (SAFE, 180)), ('a Grafana token', 'glsa_', (WORD, 32), '_', (HEX, 8)),
    ('a signed token', 'eyJ', (SAFE, 33), '.eyJ', (SAFE, 60), '.', (SAFE, 43)), ('an address with a password', 'postgres://cook:', (WORD, 16), '@git.example/menu'),
    ('an address with a password', 'https://:', (WORD, 16), '@[::1]/')]


@pytest.mark.parametrize(('text', 'lines'), [
    ('a=\nb\nBlue Heron', (3, 3)), ('<a\nb>\nBlue Heron', (3, 3)), ('\\n%0A&#10;\nBlue Heron', (2, 2)), ('Blue\n\nHeron', (1, 3)), ('a\nBlue %48eron', (2, 2)),
    ('a\nU291cCBhbmQgYnJlYWQgZm9yIEJsdWUg\nSGVyb24=\nb', (2, 3)), ('a\nVTI5MWNDQmhibVFnWW5KbFlXUWdabTl5SUVKc2RX\n\nVWdTR1Z5YjI0PQ==\n', (2, 4)), ('Blue Heron, and Blue Heron', (1, 1)),
    ('U291cCBmb3IgYWxs, \nx\nRm9yIEJsdWUgSGVyb24=, \nx\nU291cCBmb3IgYWxs', (3, 3)), ('bread for all\n\0\nbread for all\nRm9yIEJsdWUgSGVyb24=\n\0', (4, 4))])
def test_a_term_is_named_at_the_lines_where_it_is_written(text, lines):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert [x[:2] for x in pack['hits'](pack['read_as'](text, '\0' in text), [pack['read']('a list', ['Blue Heron'])])] == [lines]


@pytest.mark.parametrize(('term', 'text', 'data'), [
    ('Robin', 'getRobinId', None), ('Wren', None, 'getWrenId'), ('Wren', 'w-r-e-n', None), ('Jay', None, 'j-a-y'), ('Starling', '5tar ling', None),
    ('Sparrow', None, '5parrow, spar row'), ('Starling', 'getStarling2', None)])
def test_a_term_needs_so_many_letters_for_each_other_spelling(term, text, data):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['hits'](pack['read_as'](text or data), [pack['read']('a list', [term])]))) == bool(text)


@pytest.mark.parametrize(('term', 'text', 'found'), [
    ('Robin', '\1Robin\2', True), ('Robin', '\1robin\2', True), ('Robin', 'R-o-b-i-n', False), ('Robin', 'getRobinId', False), ('Osprey', 'O-s-p-r-e-y', True), ('Osprey', 'getOspreyId', True),
    ('Osprey', 'T3NwcmV5IGFuZCBPc3ByZXk=', True), ('Osprey', '\1Ospreys', True), ('Osprey', '\1Os%70rey+soup\2', True), ('Robin', 'Um9iaW4gYW5kIFJvYmlu', True),
    ('Heron Bay', '\1Gr&#252;ne [(Her) 20 (on Ba) -1.5 (y)] TJ', True), ('Heron Bay', 'x\0<4865726f6e20426179> Tj', True)])
def test_in_data_only_a_longer_term_is_looked_for_in_other_spellings(term, text, found):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['hits'](pack['read_as'](text, True), [pack['read']('a list', [term])]))) == found


@pytest.mark.parametrize(('asks', 'who', 'wrong'), [
    ('zone:+0000', 'A Cook <cook@home.example> +0900', 1), ('zone:+0000', 'A Cook <cook@home.example> +0000', 0),
    ('author:.*@kitchen.example>', 'A Cook <cook@home.example> +0000', 1), ('author:.*@kitchen.example>', 'A Cook <cook@kitchen.example> +0900', 0),
    ('author:.*@kitchen.example>', 'A Cook <cook@kitchen.example>', 0), ('heron', 'A Cook <cook@home.example> +0900', None)])
def test_a_list_can_ask_for_the_people_or_the_time_zones_alone(asks, who, wrong):
    checks = {c.name: c for c in ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': [asks], 'required': False})}
    assert ('disclosure.people' in checks) is (wrong is not None)
    assert len(compile_plan(all_(*checks.values()))(Input('commits', (Part('commit 1', who, 'person'),), to='x')).findings) == (wrong or 0)


def _lines(data):
    return base64.encodebytes(data).decode()


ENCODERS = {
    'address': urllib.parse.quote, 'form': urllib.parse.quote_plus, 'page': lambda s: '<img alt="%s">' % html.escape(s), 'numbers': lambda s: ''.join('&#%d;' % ord(x) for x in s),
    'mail': lambda s: quopri.encodestring(s.encode()).decode(), 'base64': lambda s: _lines(s.encode()), 'string': lambda s: json.dumps(_lines(s.encode())), 'json': json.dumps,
    'short lines': lambda s: '"%s"' % '"\n + "'.join(re.findall('.{1,60}', base64.urlsafe_b64encode(s.encode()).decode())), 'gzip': lambda s: _lines(gzip.compress(s.encode())),
    'zlib': lambda s: 'soup/' + base64.b64encode(zlib.compress(s.encode())).decode(), 'UTF-16': lambda s: _lines(s.encode('utf-16-le')), 'hex': lambda s: s.encode().hex(),
    'bytes': lambda s: ', '.join('0x%02x' % x for x in s.encode()), 'tens': lambda s: str([*s.encode()]) if s.isascii() else s, 'code': lambda s: ''.join('\\x%02x' % x for x in s.encode()),
    'units': lambda s: ''.join('\\u%04x' % ord(x) for x in s)}


def test_a_term_is_found_in_whatever_it_is_packed():
    rng, pack = random.Random(4), ext.find('disclosure', folder('disclosure')).checks.__globals__
    ways = {'Blue Heron': ('Blue Heron', 'blue-heron', 'getBlueHeronId', 'Blue <b>Heron</b>'), 'Osprey': ('Osprey', 'OSPREY'), 'Gr\u00fcne \u00c4pfel': ('Gr\u00fcne \u00c4pfel', 'gruene-aepfel')}
    words = ['soup', 'for the', 'x1', 'caf\u00e9', '\u3053\u308c', 'salt,', '(bread)', '"leek"', 'a = 1', "it's"]
    for _ in range(3000):
        term = rng.choice(list(ways))
        text, path = rng.choice(ways[term]), []
        for _ in range(rng.randrange(1, 4)):
            path.append(rng.choice(list(ENCODERS)))
            text = ENCODERS[path[-1]]('%s %s, %s' % (rng.choice(words), text, rng.choice(words)))
        assert list(pack['hits'](pack['read_as'](pack['even']('%s\n%s\n' % (rng.choice(words), text))), [pack['read']('a list', [term])])), (path, text)


# where a key usually stands
AROUND = ['key = "%s"', "KEY='%s'", 'export TOKEN=%s && run', 'token: %s', '{"a": "{\\"token\\":\\"%s\\"}"}', '<Token>%s</Token>', '<!--%s-->', 'https://git.example/x?token=%s&a=1', 'https://cook:%s@git.example/a',
          'curl -H "Authorization: Bearer %s" https://git.example', 'run --token %s', '- `%s`', '**%s**', '_%s_', '| a | %s |', '(%s)', 'The key is %s.', 'Server=x;Key=%s;Db=y', '"a\\n%s\\r\\n"',
          '//git.example/:_authToken=%s', '&quot;%s&quot;', 'token%%3D%s%%26a', '${TOKEN:-%s}', "b'%s'", '\u201c%s\u201d', 'a\xa0%s\xa0b', '\u9375%s\u3067\u3059']


def test_each_kind_of_key_is_found():
    """Also right behind a letter, but not where its start is the end of a word."""
    rng, pack = random.Random(3), ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert {x for x, _, _ in pack['keys'].__globals__['ROWS']} == {x for x, *_ in SHAPES}
    for what, *shape in SHAPES:
        key = ''.join(x if isinstance(x, str) else ''.join(rng.choice(x[0]) for _ in range(x[1])) for x in shape)
        for text, line in ((key, 1), ('a\nit = <%s>\n' % key, 2), ('a\n\n' + base64.b64encode(b'it is ' + key.encode()).decode(), 3), *((x % key, 1) for x in AROUND)):
            assert (line, what) in {(first, x) for first, _, x in pack['keys'](pack['read_as'](text))}, (what, text)
        if what not in ('a private key', 'an address with a password'):
            alone = shape[0] in ('SK', 'eyJ', 'SG.') or key.startswith('sk-') and 'T3BlbkFJ' not in key
            assert bool(list(pack['keys'](pack['read_as']('https://git.example/bot%s,' % key)))) != alone, key


FORTY = 'a1B2/c3D4+e5F6g7' + 'H8i9J0k1L2m3N4o5P6q7R8s9'


@pytest.mark.parametrize(('text', 'found'), [
    ('https://api.telegram.org/bot5820473916:' + 'AAa1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q/sendMessage', True), ('x = 258204739165820:' + 'AAa1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q', False),
    ('https://canary.discord.com/api/v10/webhooks/582047391658204739/' + FORTY.replace('/', '-').replace('+', '_') * 2, True),
    ('<SecretAccessKey>%s</SecretAccessKey>' % FORTY, True), ('secretKey := "%s"' % FORTY, True), ('os.environ["AWS_SECRET_ACCESS_KEY"] = \'%s\'' % FORTY, True), ('Secret access key: ' + FORTY, True),
    ('{\\"SecretAccessKey\\":\\"%s\\"}' % FORTY, True), ('${AWS_SECRET_ACCESS_KEY:-%s}' % FORTY, True), ('["AWS_SECRET_ACCESS_KEY", "%s"]' % FORTY, True), ('secretKey' + FORTY, False),
    ('secret key ' + 'a1B2' * 11, False), ('/'.join(('secret_key', FORTY)), False),
    ('the task-ant-colony-optimization-of-a-kitchen', False), ('a desk-admin-with-3-drawers-and-9-boxes-for-salt-and-leek', False)])
def test_a_key_in_a_form_of_its_own(text, found):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['keys'](pack['read_as'](text)))) == found


@pytest.mark.parametrize(('password', 'found'), [
    ('Soup-secret-49!', True), ('s0upbre4d', True), ('s0up%40bre4dxyz9', True), ('s0up$bre4dxyz9', True), ('heronheron12', True), ('Passw0rd2024!xK', True),
    ('password', False), ('password123', False), ('my-secret-pw', False), ('YOUR_PASSWORD', False), ('$PASSWORD', False), ('${PASSWORD}', False), ('soupandbread', False), ('postgres', False), ('%(password)s', False),
    ('aaaaaaaa1', False), ('********', False), ('xxxx-xxxx-1', False), ('changemechange', False), ('mypassphrase1', True),
    ('x' * 26 + 'Ab1#cd', True), ('change-me-' * 6 + 'Ab1#cd', True), ('passwordpasswd' * 3 + 'Ab1#cd', True)])
def test_what_is_a_password_in_an_address(password, found):
    pack, start = ext.find('disclosure', folder('disclosure')).checks.__globals__, time.perf_counter()
    for before in ('postgres://cook', 'https://', 'redis://' + 'c' * 90):
        assert bool(list(pack['keys'](pack['read_as']('%s:%s@db.git.example/menu' % (before, password))))) == found
    assert time.perf_counter() - start < 1              # a long row of such words can be divided in very many ways


@pytest.mark.parametrize('text', [
    '("%s", "%s")' % (BEGIN % '', END), 'Copy it from %s to the end of the file.' % BEGIN % '', '%s\n%s' % (BEGIN % '', END),
    'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9' + '.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.' + 'SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV' + '_adQssw5c',
    'AccountKey=' + 'Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1' + 'OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=='])
def test_what_only_shows_how_a_key_looks_is_none(text):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert not list(pack['keys'](pack['read_as'](text)))


@pytest.mark.parametrize(('parts', 'names'), [
    ((Part('a.zip', 'Menus', commit='a' * 40), Part('a.zip/blue heron.md', 'Leek', commit='a' * 40)), 1),
    ((Part('a.zip', 'Menus', before='', commit='a' * 40), Part('a.zip/blue heron.md', 'Leek', before='Leek', commit='a' * 40), Part('a.zip/blue heron.md', '', commit='a' * 40)), 1),
    ((Part('a.zip', 'Menus', before='', commit='a' * 40), Part('a.zip/blue heron.md', '', before='Leek', commit='a' * 40)), 0)])
def test_the_name_of_a_file_in_an_archive_is_a_name(parts, names):
    """Where the archive had it before, or has it no more, it is nothing new."""
    report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))(Input('commits', parts))
    assert [(f.rule, f.hides) for f in report.findings] == [('disclosure.terms', 'a.zip/blue heron.md')] * names


def test_what_is_packed_in_a_text_stays_small():
    pack, data = ext.find('disclosure', folder('disclosure')).checks.__globals__, bytes(30_000_000)
    for _ in range(3):
        data = b' '.join([base64.b64encode(zlib.compress(data, 9))] * 13)
    start = time.perf_counter()
    read = pack['read_as'](data.decode())
    assert time.perf_counter() - start < 5 and sum(len(t.text) for t in read) < 30_000_000 and any(t.sealed for t in read)


def test_much_of_one_kind_takes_no_long_time():
    plan = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))
    for unit, count in (('GET https://git.example/blue-heron/ 200\n', 10_000), ('secret_access_key' + ' ' * 200_000, 1), ('ab ' * 100_000, 1), ('<', 300_000), (BEGIN % '', 9000),
                        ('66, 108, ', 60_000), ('/eJw', 250_000), ('/iVBORw0' * 750 + ';', 160), ('/eJxTyklNz', 100_000), ('<' + 'a' * 1_000_000, 1), ('<a:', 300_000), ('<' + 'a-' * 900, 500), (BEGIN % '' + 'Comment: x ' * 90_000, 1)):
        start = time.perf_counter()
        report = plan(Input('message', (Part('reply', unit * count, 'message'),)))
        assert time.perf_counter() - start < 4 and len(report.findings) == count * ('heron' in unit), unit[:40]


def _held(data):
    return base64.b64encode(data).decode()


BIRD = b'Leek soup for Blue Heron.'


@pytest.mark.parametrize('text', [
    ('A/' + _held(gzip.compress(b'Leek', mtime=0)).rstrip('=')) * 20_000 + 'A/' + _held(gzip.compress(BIRD, mtime=0)), _held(gzip.compress(b'Leek') + gzip.compress(BIRD)),
    _held(gzip.compress(b'Leek') * 20_000 + zlib.compress(BIRD)), _held(gzip.compress(b'Leek') + BIRD), _held(zlib.compress(BIRD)[2:-4]), _held(b'x^2 and ' + BIRD),
    'A/' + _held(gzip.compress(b'Leek') * 3 + gzip.compress(BIRD)), _held(b'\xff\xfe\xfd' * 9 + BIRD), _held(gzip.compress(b'\x89PNG' + bytes(range(128, 256)) + BIRD))],
    ids=['many', 'two', 'many in one', 'and a text', 'deflate', 'no zlib', 'four in a folder', 'among others', 'in a picture'])
def test_each_piece_of_what_is_packed_is_read(text):
    start, checks = time.perf_counter(), ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})
    report = compile_plan(all_(*checks))(Input('message', (Part('reply', text, 'message'),)))
    assert [f.rule for f in report.findings] == ['disclosure.terms'] and not report.errors and time.perf_counter() - start < 4


# a piece starts at every 12th byte, and each goes on for long before it breaks
ENDLESS = _held((b'\xff\xff\xffx\x9c\0' + (60_000).to_bytes(2, 'little') + (5535).to_bytes(2, 'little') + b'\1\1') * 50_000)


@pytest.mark.parametrize(('text', 'cut'), [(_held(zlib.compress(bytes(9_000_000))), True), (_held(zlib.compress(bytes(900_000))), False), (ENDLESS, True)])
def test_what_is_too_much_to_read_is_no_pass(text, cut):
    start, checks = time.perf_counter(), ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False, 'seen': ['seen.md']})
    for i in (Input('message', (Part('reply', text, 'message'), Part('b', 'Blue Heron', 'message'))), Input('change', (Part('a.md', text), Part('b', 'Blue Heron')))):
        report = compile_plan(all_(*checks))(i)         # the term counts all the same
        assert [f.where for f in report.findings] == ['b'] and [name for name, _ in report.errors] == ['disclosure.keys', 'disclosure.terms'] * cut
    for name in ('a.md', 'seen.md'):
        report = compile_plan(all_(*checks))(Input('commits', (Part(name, text),), to='x'))
        assert [f.rule for f in report.findings] == ['disclosure.unread'] * (cut and name == 'a.md') and not report.errors
    assert time.perf_counter() - start < 8


def test_a_picture_or_a_broken_file_after_the_name_of_a_folder_is_named():
    pack, junk = ext.find('disclosure', folder('disclosure')).checks.__globals__, bytes(range(128, 256))
    for data, sealed in ((b'\x89PNG' + junk, True), (b'\x1f\x8b\x08' + junk, True), (b'x\x9c' + junk, False), (b'\x89PNG' + junk[:90], False)):
        assert any(t.sealed for t in pack['read_as']('files/' + _held(data))) == sealed


def test_what_was_there_before_costs_little():
    """An archive of many pages, a picture in many lines, and very many keys: none of it is prepared again for each of them."""
    start, checks = time.perf_counter(), ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})
    page, old = '<p>Soup %d</p>\n<footer>Blue Heron</footer>\n' + '<p>salt</p>\n' * 20, base64.encodebytes(b'\x89PNG' + random.Random(1).randbytes(1_500_000)).decode()
    before = ''.join(page % n for n in range(2_000))
    pages = Input('commits', tuple(Part('site.zip/%d.html' % n, page % n, before=before) for n in range(2_000)), to='x')
    icon = Input('commits', (Part('a.svg', '<image href="data:image/png;base64,%s"/>' % old[:700_000], before='<image href="data:image/png;base64,%s"/>' % old),), to='x')
    for i, rules in ((pages, []), (icon, ['disclosure.unread'])):
        report = compile_plan(all_(*checks))(i)
        assert [f.rule for f in report.findings] == rules and not report.errors
    some = 'a1B2c3D4e5F6g7H8i9J0 '
    for text in (('Private-Lines: 8 ' + some) * 9_000, '----BEGIN PRIVATE' + (' KEY----' + some) * 9_000):
        assert compile_plan(all_(*checks))(Input('message', (Part('reply', text, 'message'),))).findings
        assert compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False, 'samples': ['made up']})))(Input('message', (Part('reply', text, 'message'),))).findings
    assert time.perf_counter() - start < 20


@pytest.mark.parametrize('term', ['Blue Heron', 'Osprey', 'Wren', '\u0447\u0430\u0439\u043a\u0430', 'Gr\xfcne \xc4pfel', '\u9752\u9dfa', 're:osp[a-r]ey', 're:\u9752[\u9d00-\u9dff]'])
def test_a_term_among_other_data_is_found_in_utf_16(term):
    """Most of what other data gives in that code is no word, so only a term in a script without capitals is looked for in all of it."""
    pack, rng = ext.find('disclosure', folder('disclosure')).checks.__globals__, random.Random(6)
    word = {'re:osp[a-r]ey': 'Osprey', 're:\u9752[\u9d00-\u9dff]': '\u9752\u9dfa'}.get(term, term)
    for n in range(24):
        junk = [rng.randbytes(rng.choice((40, 3001))) for _ in range(2)]
        for some in (word.encode(('utf-16-le', 'utf-16-be')[n % 2]), b''):
            found = []
            for kind, text in repository._readings(b'\xff\0\xfe' + junk[0] + b'\0\0' + some + b'\0\0' + junk[1]):
                text = pack['even'](text)
                found += [text.split('\n')[first - 1] for first, *_ in pack['hits'](pack['read_as'](text, kind == 'data'), [pack['read']('a list', [term])])]
            assert not some and not found or any(word in line for line in found), n


def test_what_was_found_holds_though_the_rest_breaks(monkeypatch):
    pack = ext.find('disclosure', folder('disclosure'))
    read = pack.checks.__globals__['read_as']
    monkeypatch.setitem(pack.checks.__globals__, 'read_as', lambda text, data=False: read(text, data) if text != 'broken' else 1 / 0)
    text = Input('message', (Part('a', 'Blue Heron, gh' + 'p_a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8', 'message'), Part('b', 'broken', 'message'), Part('c', 'Blue Heron', 'message')))
    for _ in range(2):
        report = compile_plan(all_(*ext.checks_of(pack, {'terms': ['Blue Heron'], 'required': False})))(text)
        assert [(f.rule, f.where) for f in report.findings] == [('disclosure.keys', 'a'), ('disclosure.terms', 'a')]
        assert [name for name, _ in report.errors] == ['disclosure.keys', 'disclosure.terms'] and report.outcome() == 'fail'


@pytest.mark.parametrize(('to', 'terms', 'level'), [('git.example/kitchen/menus', ['Blue Heron', 'private:kitchen/recipes'], 3), ('git.example/kitchen/recipes', ['Blue Heron', 'private:kitchen/recipes'], 1),
                                                    ('git.example/kitchen/recipes', [], 3), ('git.example/kitchen/recipes', ['zone:+0000'], 3)])
def test_what_nobody_could_read_is_named_once(to, terms, level):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': terms, 'required': False})
    parts = (Part('a.bin', 'x\0', 'data'), Part('menu.md', 'data:x/y;base64,' + base64.b64encode(bytes(range(128, 256))).decode()))
    findings = compile_plan(all_(*checks))(Input('commits', parts, to=to, unread=('film.mp4',))).findings
    assert [(f.where, f.rule, f.level) for f in findings] == [(x, 'disclosure.unread', level) for x in ('a.bin', 'film.mp4', 'menu.md')]
    assert all(len(f.why) <= 200 and len(f.fix) <= 200 for f in findings)


def test_a_line_of_a_pattern_is_one_in_what_is_packed_too():
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    some = [pack['read']('a list', ['re:^hx-1$', 're:soup.stew'])]
    for text, found in (('soup\nhx-1\nbread', True), ('soup hx-1\nbread', False), ('soup stew', True), ('soup\nstew', False), ('hx-1', True)):
        packed = 'a\n' + base64.b64encode(text.encode()).decode()
        assert [x[:2] for x in pack['hits'](pack['read_as'](packed), some)] == [(2, 2)] * found, text
        assert bool(list(pack['hits'](pack['read_as'](text), some))) == found


def test_a_finding_of_disclosure_hides_the_term_unless_it_may_show_it():
    text = Input('change', (Part('soup/blue-heron.md', 'Add\nBLUE HERON soup\n'), Part('menu.md', 'blue heron\n')), unread=('blue heron.png',))
    pack = ext.find('disclosure', folder('disclosure'))
    hidden, shown = (compile_plan(all_(*ext.checks_of(pack, {'terms': ['egret', 'blue heron'], 'required': False, 'show': show})))(text).findings for show in (False, True))
    assert {(f.where, f.line) for f in shown} == {('soup/blue-heron.md', 0), ('blue heron.png', 0), ('soup/blue-heron.md', 2), ('menu.md', 1)}
    assert {f.line for f in hidden} == {0, 1, 2} and {f.where for f in hidden} == {'menu.md', 'a place whose name holds a listed term or a key'}
    assert {f.hides for f in hidden} == {'', 'soup/blue-heron.md', 'blue heron.png'} and {f.hides for f in shown} == {''}
    assert 'heron' not in str([(f.where, f.why, f.fix) for f in hidden]).lower() and all('settings.terms, line 2' in f.why for f in hidden)
    assert all('heron"' in f.why.lower() for f in shown)
    assert {(f.where == 'menu.md', f.line, f.fix) for f in hidden} == {
        (False, 0, 'rename the file'), (True, 1, 'say it in words that point at nothing private'), (False, 2, 'say it in words that point at nothing private')}


@pytest.mark.parametrize('show', [False, True])
def test_a_key_is_not_quoted_and_is_to_be_revoked(show):
    key = 'gh' + 'p_' + 'a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8'
    text = Input('commits', (Part(key + '.md', 'x', commit='1a2b3c4d5e'), Part('menu.md', '\n' + key, commit='1a2b3c4d5e'), Part('commit 1a2b3c4d5', key, 'commit', commit='1a2b3c4d5e'),
                             Part('branch', key, 'branch')), to='x')
    findings = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False, 'show': show})))(text).findings
    somewhere = 'a place whose name holds a listed term or a key'
    assert {(f.where, f.line) for f in findings} == {(somewhere + ' in commit 1a2b3c4d5', 0), ('menu.md in commit 1a2b3c4d5', 2), ('commit 1a2b3c4d5', 1), ('branch', 1)}
    assert key not in str([(f.where, f.why, f.fix) for f in findings]) and {f.fix.split(',')[0] for f in findings} == {'take it out'}
    assert {f.hides for f in findings} == {'', key + '.md', key}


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
    assert code == 1 and 'heron' not in said and '(hidden)' in said and 'nobody could look' in said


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
    found = [len(compile_plan(all_(*checks))(Input('commits', (Part('a', new, 'data', before),), to='x')).findings) for before in (None, old)]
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
    assert compile_plan(all_(*checks))(HERON).outcome() == 'unchecked'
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
    report = compile_plan(all_(*checks))(Input('message', (Part('reply', 'Soup.', 'message'),)))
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
