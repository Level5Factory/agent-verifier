"""The process that stays running: it answers as `verify decide` does, and no fault of a check costs more than one answer."""
import json
import os
import py_compile
import signal
import statistics
import subprocess
import sys
import time

import pytest

from agent_verifier import cli, serve

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
PACK = '''
import os, subprocess, sys
print('loading')
from agent_verifier import ENFORCE, Check, Finding, Pack
with open(os.path.join(os.path.dirname(__file__), 'words.txt')) as f:
    words = f.read().split()
with open(os.path.join(os.path.dirname(__file__), 'cache.txt'), 'w') as f:
    f.write(str(os.getpid()))
def said(i):
    for p in i.parts:
        if p.text == 'die': print('dying'); os._exit(7)
        if p.text == 'leave': os._exit(0)
        if p.text == 'exit': sys.exit(1)
        if p.text == 'print': print('printed', flush=True); os.system('echo printed')
        if p.text == 'read': subprocess.run([sys.executable, '-c', 'import sys; sys.stdin.read()'])
        if p.text == 'safe' and os.environ.get('PYTHONSAFEPATH'): yield Finding('words.said', p.name, 'another environment', level=ENFORCE)
        while p.text == 'loop': pass
        for w in words:
            if w in p.text: yield Finding('words.said', p.name, 'it says %s' % w, level=ENFORCE)
pack = Pack('words', (1, 1), lambda s: [Check('words.said', said, frozenset({'message', 'tool'}))])
'''
CONF = '[pack.words]\npath = "words.py"\n[suite.turn-end]\nall = ["words"]\n[suite.before-tool]\nall = ["words"]\n'


def said(text):
    return json.dumps({'event': 'turn-end', 'text': text}).encode()


CALL = json.dumps({'event': 'before-tool', 'tool': {'name': 'mail_send', 'input': {'text': 'a secret'}}}).encode()


@pytest.fixture
def home(tmp_path):
    for name, text in (('words.py', PACK), ('words.txt', 'secret'), ('verifier.toml', CONF)):
        (tmp_path / name).write_text(text)
    return tmp_path


@pytest.fixture
def ask(home, monkeypatch):
    monkeypatch.delenv('PYTHONUNBUFFERED', raising=False)
    server = serve.Server(str(home), limit=2)

    def go(text):
        out = json.loads(server.answer(text if isinstance(text, bytes) else said(text)))
        return out['decision'], out['outcome'], out['why']
    go.server = server
    yield go
    server.end()


def run(home, data, *args):
    return subprocess.run([sys.executable, '-m', 'agent_verifier', *args], input=data, capture_output=True, cwd=home, env={'PYTHONPATH': SRC})


def test_it_answers_each_line_as_decide_does(home):
    lines = [said('Hi'), said('a secret'), b'', CALL, b'{"event": 1', b'\xff', b'[]', said(''), said('print'), said('exit'), said('read'), said('safe'),
             b'{"event": "message", "role": "user", "text": "Hi"}', said('x' * 300_000), said('the end')]
    r = run(home, b'\n'.join(lines), 'serve')           # the last one has no end of line
    assert r.returncode == 0 and b'printed' in r.stderr
    answers = [json.loads(line) for line in r.stdout.splitlines()]
    assert [a['decision'] for a in answers] == ['allow', 'deny', None, 'deny', None, None, None, None, 'allow', None, 'allow', 'allow', None, 'allow', 'allow']
    for line, answer in list(zip(lines, answers, strict=True))[:4]:
        assert json.loads(run(home, line + b'\n', 'decide').stdout) == answer


@pytest.mark.parametrize('text, said, why', [
    ('die', 'loading\ndying\n', 'the process of the checks ended before it answered (exit code 7)'),
    ('leave', 'loading\nloading\n', 'the process of the checks ended before it answered (exit code 0)'),
    ('loop', 'loading\n', 'no answer within 2 seconds')])
def test_a_check_that_takes_the_process_down_costs_one_answer(ask, capfd, text, said, why):
    assert ask(text) == (None, 'unchecked', why)
    assert capfd.readouterr().err == '%sverify: no decision: %s\n' % (said, why)
    assert ask('a secret')[0] == 'deny'


def test_a_worker_that_ended_while_nobody_asked_costs_nothing(ask):
    assert ask('Hi')[0] == 'allow'
    ask.server.worker.process.kill()
    ask.server.worker.process.join()
    assert ask('a secret')[0] == 'deny'


def test_what_changes_is_read_again(home, ask):
    assert (ask('a secret')[0], ask('Hi')[0]) == ('deny', 'allow')
    first = ask.server.worker
    assert ask('Hi')[0] == 'allow' and ask.server.worker is first       # and only what changes
    (home / 'words.txt').write_text('Hi there')         # a file that the pack reads
    assert (ask('a secret')[0], ask('Hi')[0]) == ('allow', 'deny')
    (home / 'words.py').write_text(PACK.replace("it says", "it has"))   # the pack
    (home / 'verifier.toml').write_text(CONF.replace('turn-end', 'message'))
    assert ask('Hi') == (None, 'nothing', 'verifier.toml has no [suite.turn-end]')
    (home / 'verifier.toml').write_text(CONF + '[')
    assert ask('Hi')[1] == 'unchecked' and ask('Hi')[2].startswith('verifier.toml: ')
    (home / 'verifier.toml').unlink()
    assert ask('Hi')[:2] == (None, 'nothing')
    (home / 'verifier.toml').write_text(CONF)
    assert ask('Hi')[0] == 'deny'
    (home / 'words.txt').unlink()
    assert ask('Hi')[1] == 'unchecked' and 'words.txt' in ask('Hi')[2]
    (home / 'words.txt').write_text('else')
    assert ask('Hi')[0] == 'allow'


def test_the_packs_are_loaded_before_the_first_event(home, ask, capfd):
    (home / 'words.py').write_text(PACK.replace('import os, subprocess, sys\n', 'import os, subprocess, sys\nsys.path.insert(0, os.path.dirname(__file__))\nimport more_words\n')
                                   .replace('f.read().split()', 'more_words.words'))
    (home / 'more_words.py').write_text('words = ["secret"]\n')
    py_compile.compile(str(home / 'more_words.py'))     # so that the source is not opened
    ask.server.start()
    assert ask.server.worker.pipe.poll(10) and capfd.readouterr().err == 'loading\n'
    (home / 'more_words.py').write_text('words = ["something else"]\n')
    assert ask('a secret')[0] == 'allow'


@pytest.mark.skipif(sys.platform == 'win32', reason='only POSIX sends this signal to one process')
def test_an_interruption_is_not_for_the_worker(ask):
    ask('Hi')
    first = ask.server.worker
    os.kill(first.process.pid, signal.SIGINT)
    time.sleep(0.1)
    assert ask('Hi')[0] == 'allow' and ask.server.worker is first


def test_a_module_of_a_pack_counts_too(home, ask):
    (home / 'words.py').unlink()
    (home / 'words').mkdir()
    (home / 'words' / '__init__.py').write_text(PACK.replace('words.txt', '../words.txt').replace(
        'def said(i):', 'def said(i):\n    from . import late\n    yield from late.more()'))
    (home / 'words' / 'late.py').write_text('def more():\n    return []\n')
    (home / 'verifier.toml').write_text(CONF.replace('words.py', 'words'))
    assert (ask('a secret')[0], ask('Hi')[0]) == ('deny', 'allow')
    (home / 'words' / 'late.py').write_text('def more():\n    raise ValueError("late")\n')
    assert ask('Hi') == (None, 'unchecked', 'words.said could not finish: ValueError: late')


def test_a_worker_that_cannot_start_is_told(ask, monkeypatch, capfd):
    def broken(*args):
        raise BlockingIOError('no process left')
    monkeypatch.setattr(serve, 'Worker', broken)
    assert ask('Hi') == (None, 'unchecked', 'the verifier failed: BlockingIOError: no process left')
    monkeypatch.undo()
    assert ask('Hi')[0] == 'allow'


def test_the_folder_it_starts_in_gives_no_code(home, tmp_path_factory):
    for name in ('multiprocessing', 'pickle', 'signal', 'socket', 'agent_verifier'):        # what an agent could plant there
        (home / (name + '.py')).write_text('print("planted")\nraise SystemExit(5)\n')
    command = tmp_path_factory.mktemp('bin') / 'verify'                                     # started as `verify`, and not with -m
    command.write_text('import sys\nfrom agent_verifier.cli import main\nif __name__ == "__main__":\n    sys.exit(main())\n')
    r = subprocess.run([sys.executable, str(command), 'serve'], input=said('a secret') + b'\n' + said('Hi'), capture_output=True, cwd=home,
                       env={'PYTHONPATH': SRC})
    assert ([json.loads(line)['decision'] for line in r.stdout.splitlines()], r.stderr) == (['deny', 'allow'], b'loading\n')


@pytest.mark.skipif(sys.platform == 'win32', reason='only POSIX can start a command so')
def test_a_harness_without_a_standard_error(home):
    lines = [said(text) for text in ('a secret', 'die', 'print', 'exit', 'Hi')]
    r = subprocess.run([sys.executable, '-m', 'agent_verifier', 'serve'], input=b'\n'.join(lines), stdout=subprocess.PIPE, cwd=home,
                       env={'PYTHONPATH': SRC}, preexec_fn=lambda: os.close(2))
    assert [json.loads(line)['decision'] for line in r.stdout.splitlines()] == ['deny', None, 'allow', None, 'allow']


def test_a_harness_that_stops_reading(home):
    p = subprocess.Popen([sys.executable, '-m', 'agent_verifier', 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, cwd=home, env={'PYTHONPATH': SRC})
    p.stdout.close()
    p.stdin.write(said('Hi') + b'\n')
    p.stdin.close()
    assert p.stderr.read() == b'loading\n'
    assert p.wait(5) == 0


@pytest.mark.skipif(not hasattr(os, 'killpg'), reason='only POSIX has process groups')
@pytest.mark.parametrize('text', ['Hi', 'loop'])
def test_the_worker_does_not_outlive_who_asks(home, text):
    p = subprocess.Popen([sys.executable, '-m', 'agent_verifier', 'serve', '--limit', '1'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=home, env={'PYTHONPATH': SRC}, start_new_session=True)
    p.stdin.write(said('Hi') + b'\n')
    p.stdin.flush()
    p.stdout.readline()
    p.stdin.write(said(text) + b'\n')
    p.stdin.flush()
    time.sleep(0.3)
    p.kill()
    p.wait()
    for _ in range(50):
        try:
            os.killpg(p.pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.killpg(p.pid, 9)
    pytest.fail('a process is left')


def test_a_tool_call_takes_a_few_milliseconds(ask):
    ask(CALL)
    times = []
    for _ in range(200):
        start = time.perf_counter()
        ask(CALL)
        times.append(time.perf_counter() - start)
    assert statistics.median(times) < 0.01


@pytest.mark.parametrize('limit', ['0', '-1', 'nan', 'inf', 'soon', ''])
def test_a_limit_that_is_none(limit, capsys):
    with pytest.raises(SystemExit):
        cli.main(['serve', '--limit', limit])
    assert '--limit' in capsys.readouterr().err
