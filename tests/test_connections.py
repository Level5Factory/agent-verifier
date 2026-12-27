"""The loop in docs/CONNECTIONS.md is run as it stands there, because people will copy it."""
import importlib.util
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = '''
from agent_verifier import ASK, ENFORCE, WARN, Check, Finding, Pack
def look(i):
    for p in i.parts:
        for word, level in {'secret': ENFORCE, 'doubt': ASK, 'odd': WARN}.items():
            if word in p.text: yield Finding('p.look', p.name, 'it says ' + word, 'leave it out', level=level)
def crash(i):
    if any('crash' in p.text for p in i.parts): raise ValueError('no')
    yield from ()
pack = Pack('p', (1, 0), lambda s: [Check('p.look', look, frozenset({'tool'})), Check('p.crash', crash, frozenset({'tool'}))])
'''


@pytest.fixture
def loop(tmp_path, monkeypatch):
    (tmp_path / 'p.py').write_text(PACK)
    (tmp_path / 'verifier.toml').write_text(''.join(
        '%s\n' % x for x in ('[pack.p]', 'path = "p.py"', '[suite.before-tool]', 'all = [{ when = { profile = "shell" }, run = "p" }]', '[suite.after-tool]', 'all = ["p"]')))
    (tmp_path / 'verify').write_text('#!%s\nimport sys\nfrom agent_verifier.cli import main\nif __name__ == "__main__":\n    sys.exit(main())\n' % sys.executable)
    (tmp_path / 'verify').chmod(0o755)
    monkeypatch.setenv('PATH', '%s%s%s' % (tmp_path, os.pathsep, os.environ['PATH']))
    monkeypatch.setenv('PYTHONPATH', os.path.join(ROOT, 'src'))
    monkeypatch.chdir(tmp_path)
    with open(os.path.join(ROOT, 'docs', 'CONNECTIONS.md'), encoding='utf-8') as f:
        code, = re.findall(r'```python\n(.*?)```', f.read(), re.S)
    (tmp_path / 'guide.py').write_text(code, encoding='utf-8')
    spec = importlib.util.spec_from_file_location('guide', tmp_path / 'guide.py')
    assert spec and spec.loader
    guide = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guide)
    ran, asked = [], []

    def use(line, agrees=False, output='done', **more):
        ran.clear()
        given = guide.use(lambda line: ran.append(line) or output, lambda text: asked.append(text) or agrees, name='terminal', input={'line': line},
                             **more or {'profile': {'name': 'shell', 'input': {'command': line}}})
        return bool(ran), given
    use.verifier, use.asked = guide.verifier, asked
    yield use
    guide.verifier.stdin.close()
    guide.verifier.wait(20)


def test_the_loop_in_the_guide(loop):
    assert loop('ls') == (True, 'done') and loop('ls', output='Wärme') == (True, 'Wärme')
    ran, text = loop('echo secret')
    assert not ran and text.startswith('this did not run: tool/input/line') and 'fix: leave it out' in text
    assert not loop('doubt')[0] and loop('doubt', agrees=True)[0]
    ran, text = loop('odd', output='secret')            # what it gave has a finding too, and the model reads both
    assert ran and text.startswith('secret\ntool/input/line') and 'tool/output' in text
    ran, text = loop('crash')
    assert not ran and 'ValueError' in text and not loop('ls', profile=None)[0]                     # nobody could check these
    ran, text = loop('ls', output='crash')
    assert ran and text.startswith('crash\nnot checked: p.crash could not finish: ValueError')
    assert loop('doubt, crash', agrees=True)[0] and 'it says doubt' in loop.asked[-1] and 'not checked: p.crash' in loop.asked[-1]
    loop.verifier.kill()
    loop.verifier.wait(20)
    assert loop('ls') == (False, 'this did not run: not checked: the verifier has ended')
