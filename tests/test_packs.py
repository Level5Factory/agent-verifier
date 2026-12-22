"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import json
import os
import random
import time
import tomllib

import pytest

from agent_verifier import Input, Part, all_, cli, compile_plan, config, ext, fixtures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def folder(name):
    return os.path.join(ROOT, 'packs', name, 'agent_verifier_' + name.replace('-', '_'))


# git leaves a folder behind that still holds __pycache__, so only one with a module counts
PACKS = sorted(x for x in os.listdir(os.path.join(ROOT, 'packs')) if os.path.isfile(os.path.join(folder(x), '__init__.py')))


@pytest.mark.parametrize('name', PACKS)
def test_fixtures(name):
    assert fixtures.problems(ext.find(name, folder(name))) == []


@pytest.mark.parametrize('name', PACKS)
def test_metadata(name):
    with open(os.path.join(ROOT, 'packs', name, 'pyproject.toml'), 'rb') as f:
        project = tomllib.load(f)['project']
    assert project['entry-points'][ext.GROUP] == {name: os.path.basename(folder(name)) + ':pack'}
    assert project['name'] == 'agent-verifier-' + name and project['license'] == 'MIT OR Apache-2.0'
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
        report = compile_plan(all_(*ext.checks_of(pack, settings)))(Input('change', (Part(inside, '{"packages": []}'),)))
        assert report.outcome() == 'unchecked' and given in str(report.errors)


@pytest.mark.parametrize(('name', 'settings'), [
    ('guidance', {'documents': []}), ('guidance', {'documents': ['./AGENTS.md']}), ('guidance', {'passage': 0}),
    ('records', {'documents': []}), ('records', {'documents': ['/docs/*.md']}), ('licences', {'sources': ['./*.py']}),
    ('git-safety', {'protected': ['refs/heads/main']}), ('git-safety', {'protected_tags': ['/v*']})])
def test_a_setting_that_can_match_nothing_is_refused(name, settings):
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


@pytest.mark.parametrize('name', ['AGENTS.md', 'a.py', 'requirements.txt'])
def test_no_text_takes_long(name):
    given = {'disclosure': {'terms': ['blue heron']}, 'records': {'documents': ['**']}, 'guidance': {}, 'licences': {}}
    plan = compile_plan(all_(*(c for pack, s in given.items() for c in ext.checks_of(ext.find(pack, folder(pack)), s))))
    for before, unit, after in [('', x, '') for x in UNITS] + LONG:
        start = time.perf_counter()
        plan(Input('change', (Part(name, before + unit * (40_000 // len(unit)) + after),), tree=frozenset([name])))
        assert time.perf_counter() - start < 1, (before, unit, after)           # most take a few milliseconds


def test_many_findings_take_no_long_time():
    n = 4000
    plan = {'packages': [{'id': 'V%d' % i, 'needs': ['V%d' % (i + 1), 'W'], 'goals': ['G%d' % i], 'issue': i // 2} for i in range(n)],
            'goals': {'H%d' % i: '' for i in range(n)}}
    text = '\n'.join('%d tests: 1 passed, 1 failed' % i for i in range(3, n))
    before = '\n'.join('- Water the tomatoes in bed %d before the sun is on them.' % i for i in range(n))
    for name, settings, part, found in (
            ('plans', {'files': ['plan.json']}, Part('plan.json', json.dumps(plan, indent=1)), 3 * n + n // 2),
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


@pytest.mark.parametrize('text', [None, 'blue heron', 'terms = ["(blue heron"]', 'terms = ["(?P=blue_heron)"]', 'blue_heron = []'])
def test_a_list_of_terms_that_cannot_be_used_is_not_quoted(tmp_path, monkeypatch, text):
    path = tmp_path / 'blue-heron.toml'
    if text is not None:
        path.write_text(text)
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(path))
    with pytest.raises(ext.PackError) as e:
        ext.checks_of(ext.find('disclosure', folder('disclosure')))
    assert 'blue' not in str(e.value)


def test_prose_is_reported_on_its_own_line():
    checks = ext.checks_of(ext.find('guidance', folder('guidance')), {'sentence': 3})
    text = 'A b c.\n\n```\nx\n```\n\n# Heading\n\n| a |\n\nD e f g.\nH i j k.\n'
    report = compile_plan(all_(*checks))(Input('change', (Part('AGENTS.md', text),)))
    assert [f.line for f in report.findings] == [11, 12]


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


def test_the_template_is_a_pack_that_works(tmp_path):
    name = 'my-pack'
    pack = ext.find(name, os.path.join(ROOT, 'templates', 'pack', 'agent_verifier_my_pack'))
    assert fixtures.problems(pack) == []
    conf = config.Config(root=ROOT, packs={name: {'path': 'templates/pack/agent_verifier_my_pack'}}, suites={'x': {'all': [name]}})
    assert config.suite(conf, 'x') is not None
