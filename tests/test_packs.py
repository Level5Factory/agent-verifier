"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import os
import random
import tomllib

import pytest

from agent_verifier import Input, Part, cli, compile_plan, config, ext, fixtures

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
