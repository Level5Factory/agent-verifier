"""The template, used as the README says: copied into a repository, and named by its path."""
import os
import shutil

from agent_verifier import cli, ext, fixtures

TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'templates', 'pack', 'agent_verifier_my_pack')


def test_its_fixtures():
    assert fixtures.problems(ext.find('my-pack', TEMPLATE)) == []


def test_it_runs_in_another_repository(tmp_path, capsys):
    shutil.copytree(TEMPLATE, tmp_path / 'my_pack')
    (tmp_path / 'verifier.toml').write_text('[pack.my-pack]\npath = "my_pack"\nlevel = "enforce"\n[suite.reply]\nall = ["my-pack"]\n')
    for text, code in (('Dear Ana,', 0), ('Dear NAME,', 1)):
        (tmp_path / 'draft.md').write_text(text)
        assert cli.main(['--root', str(tmp_path), 'run', 'reply', '--message', str(tmp_path / 'draft.md')]) == code
    assert 'NAME is still here' in capsys.readouterr().out
