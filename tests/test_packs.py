"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import os
import tomllib

import pytest

from agent_verifier import cli, config, ext, fixtures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKS = sorted(os.listdir(os.path.join(ROOT, 'packs')))


def folder(name):
    return os.path.join(ROOT, 'packs', name, 'agent_verifier_' + name.replace('-', '_'))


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
    missing = [x for x in [c.name for c in ext.checks_of(ext.find(name, folder(name)))] + list(ext.find(name, folder(name)).settings)
               if '`%s`' % x not in text]
    assert missing == []


def test_this_repository_passes_its_own_suite(capsys):
    code = cli.main(['--root', ROOT, 'run', 'pre-merge', '--all'])
    assert code == 0, capsys.readouterr().out


def test_the_template_is_a_pack_that_works(tmp_path):
    name = 'my-pack'
    pack = ext.find(name, os.path.join(ROOT, 'templates', 'pack', 'agent_verifier_my_pack'))
    assert fixtures.problems(pack) == []
    conf = config.Config(root=ROOT, packs={name: {'path': 'templates/pack/agent_verifier_my_pack'}}, suites={'x': {'all': [name]}})
    assert config.suite(conf, 'x') is not None
