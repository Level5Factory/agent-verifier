"""The process that stays running: it answers as `verify decide` does, and no fault of a check costs more than one answer."""
import json
import os
import py_compile
import signal
import statistics
import subprocess
import sys
import threading
import time

import pytest

from agent_verifier import cli, serve

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
PACK = '''
import os, stat, subprocess, sys, threading, time
print('loading')
from agent_verifier import ENFORCE, Check, Finding, Pack
with open(os.path.join(os.path.dirname(__file__), 'words.txt')) as f:
    words = f.read().split()
with open(os.path.join(os.path.dirname(__file__), 'cache.txt'), 'w') as f:
    f.write(str(os.getpid()))
log = open(os.path.join(os.path.dirname(__file__), 'log.txt'), 'a')
def said(i):
    for p in i.parts:
        if p.text == 'die': print('dying'); os._exit(7)
        if p.text == 'leave': os._exit(0)
        if p.text == 'thread': threading.Thread(target=time.sleep, args=(30,)).start()
        if p.text == 'late': time.sleep(1.4)
        if p.text == 'behind': os.system('sleep 30 &')
        if p.text == 'note': log.write('noted')          # which stands in the file only once the process ends
        if p.text == 'apart':
            if not os.fork(): os.setsid(); time.sleep(5); os._exit(0)
            time.sleep(30)
        if p.text in ('fork', 'fork and fail'):
            if child := os.fork(): os.waitpid(child, 0)
            elif p.text == 'fork': sys.exit(0)
            else: raise ValueError('in the child')
        if p.text == 'half':                            # of an answer
            for n in range(3, 99):
                try: stat.S_ISSOCK(os.fstat(n).st_mode) and os.write(n, bytes([0, 0, 0, 99]))
                except OSError: pass
            time.sleep(30)
        if p.text == 'exit': sys.exit(1)
        if p.text == 'print': print('printed', flush=True); os.system('echo printed')
        if p.text == 'command': subprocess.run([sys.executable, '-c', 'import os, time; print(os.getpid(), flush=True); time.sleep(60)'])
        if p.text == 'edit':
            with open(sys.modules['more_words'].__file__, 'w') as f: f.write('words = ["something else"]')
        if p.text == 'import': import later; later.change()
        if p.text == 'folder': os.chdir('/')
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
    ('leave', 'loading\n', 'the process of the checks ended before it answered (exit code 0)'),
    ('loop', 'loading\n', 'no answer within 2 seconds')])
def test_a_check_that_takes_the_process_down_costs_one_answer(ask, capfd, text, said, why):
    assert ask(text) == (None, 'unchecked', why)
    assert capfd.readouterr().err == '%sverify: no decision: %s\n' % (said, why)
    assert ask('a secret')[0] == 'deny'


def alive(pid, patience=5):
    for _ in range(patience * 10):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        time.sleep(0.1)
    return True


@pytest.mark.skipif(not hasattr(os, 'killpg'), reason='only POSIX has process groups')
def test_a_command_of_a_check_ends_with_it(ask, capfd):
    assert ask('command') == (None, 'unchecked', 'no answer within 2 seconds')
    assert not alive(int(capfd.readouterr().err.split()[1]))


@pytest.mark.parametrize('fault', ['os._exit(3)', 'while True: pass'])
def test_a_pack_that_takes_the_process_down_as_it_loads_costs_only_its_own_events(home, ask, fault):
    (home / 'bad.py').write_text('import os\n%s\n' % fault)
    (home / 'verifier.toml').write_text(CONF + '[pack.bad]\npath = "bad.py"\n[suite.message]\nall = ["bad"]\n')
    message = b'{"event": "message", "role": "user", "text": "Hi"}'
    assert [ask(x)[0] for x in (CALL, message, CALL)] == ['deny', None, 'deny']


@pytest.mark.skipif(sys.platform == 'win32', reason='only POSIX has sockets for pipes, and can split a process')
def test_what_a_check_does_to_its_process_reaches_no_other_event(home, ask):
    assert ask('half') == (None, 'unchecked', 'no answer within 2 seconds')
    for text in ('fork', 'fork and fail'):
        assert (ask(text)[0], ask('a secret')[0], ask('Hi')[0]) == ('allow', 'deny', 'allow')
    assert ask('thread')[0] == 'allow'                  # which goes on, so that the process cannot end by itself
    (home / 'words.txt').write_text('Hi there')
    assert (ask('Hi')[0], ask('behind')[0]) == ('deny', 'allow')
    ask.server.worker.process.kill()
    ask.server.worker.process.join()
    assert ask('Hi')[0] == 'deny'


@pytest.mark.skipif(sys.platform == 'win32', reason='only POSIX can split a process')
def test_what_a_check_leaves_behind_holds_nothing_of_the_server(ask):
    ask('Hi')
    threads, start = threading.active_count(), time.monotonic()
    assert ask('apart') == (None, 'unchecked', 'no answer within 2 seconds')
    assert threading.active_count() == threads and time.monotonic() - start < 2.9


@pytest.mark.skipif(sys.platform == 'win32', reason='only POSIX has these files, and a shell for the check')
def test_a_harness_with_many_open_files(home):
    script = 'import os, sys\nfor _ in range(150): os.dup(0)\nfrom agent_verifier import cli\nif __name__ == "__main__": sys.exit(cli.main(["serve"]))'
    (home / 'start.py').write_text(script)
    r = subprocess.run([sys.executable, '-P', 'start.py'], input=said('behind') + b'\n' + said('die'), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=home,
                       env={'PYTHONPATH': SRC})
    assert [json.loads(line)['why'] for line in r.stdout.splitlines()] == ['', 'the process of the checks ended before it answered (exit code 7)']


def test_what_goes_wrong_on_the_way_is_told(ask, monkeypatch):
    ask('Hi')
    first = ask.server.worker

    class Full:
        def __getattr__(self, name):
            return getattr(pipe, name)

        def recv_bytes(self):
            raise MemoryError('too large')
    pipe, first.pipe = first.pipe, Full()
    assert ask('Hi') == (None, 'unchecked', 'the verifier failed: MemoryError: too large')
    assert ask('a secret')[0] == 'deny' and ask.server.worker is not first


def test_a_module_that_loads_while_the_files_are_compared(monkeypatch):
    watch = object.__new__(serve.Watch)                 # without the hook, which would stay in this process
    watch.files = {'a': 1, 'b': 1}
    monkeypatch.setattr(serve, '_state', lambda path: watch.files.setdefault(path + 'x', 1))
    assert not watch.changed()


def test_no_event_at_all(home):
    r = run(home, b'', 'serve')
    assert (r.returncode, r.stdout, r.stderr) == (0, b'', b'')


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
    assert json.loads(ask.server.answer(said('Hi')))['findings'][0]['why'] == 'it has Hi'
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


def test_a_reload_lets_the_checks_end_well(home, ask):
    assert ask('note')[0] == 'allow' and not (home / 'log.txt').read_text()
    (home / 'words.txt').write_text('Hi there')
    assert ask('Hi')[0] == 'deny' and (home / 'log.txt').read_text() == 'noted'


def test_an_event_has_one_limit_also_when_the_packs_load_again(home, ask):
    assert ask('thread')[0] == 'allow'                  # which goes on, so that the process takes a second to end
    (home / 'words.txt').write_text('Hi there')
    start = time.monotonic()
    assert ask('late')[1:] == ('unchecked', 'no answer within 2 seconds')
    assert time.monotonic() - start < 3


def test_a_file_that_is_named_like_a_cache(home, ask):
    (home / 'words.py').write_text(PACK.replace('words.txt', 'words.pyc'))
    (home / 'words.pyc').write_text('secret')
    assert ask('a secret')[0] == 'deny'
    (home / 'words.pyc').write_text('Hi there')
    assert ask('a secret')[0] == 'allow'


def test_a_module_from_the_cache_of_python_counts_too(home, ask):
    (home / 'words.py').write_text(PACK.replace('import os, stat, subprocess, sys, threading, time\n', 'import os, stat, subprocess, sys, threading, time\nsys.path.insert(0, os.path.dirname(__file__))\nimport more_words\n')
                                   .replace('f.read().split()', 'more_words.words'))
    (home / 'more_words.py').write_text('words = ["edit"]\n')
    py_compile.compile(str(home / 'more_words.py'))     # so that the source is not opened
    assert ask('edit')[0] == 'deny'                     # the check changes the file, which has been loaded by then
    assert ask('edit')[0] == 'allow'


@pytest.mark.parametrize('cached', [False, True])
def test_a_module_that_a_check_changes_after_it_loads_it_counts_too(home, ask, monkeypatch, cached):
    monkeypatch.syspath_prepend(home)                   # the worker gets the same path
    source = 'def change():\n    with open(__file__, "w") as f: f.write("def change(): raise ValueError(\'changed\')")\n'
    (home / 'later.py').write_text(source)
    if cached:
        py_compile.compile(str(home / 'later.py'))
    assert ask('import')[0] == 'allow'
    assert ask('import')[2] == 'words.said could not finish: ValueError: changed'


def test_a_check_that_goes_to_another_folder(home, monkeypatch):
    (home / 'verifier.toml').write_text(CONF.replace('"words.py"', json.dumps(str(home / 'words.py'))) + '[pack.other]\npath = "other.py"\n[suite.message]\nall = ["other"]\n')
    (home / 'other.py').write_text(PACK.replace("Pack('words'", "Pack('other'").replace('words.said', 'other.said'))
    server = serve.Server(os.curdir, limit=5)
    monkeypatch.chdir(home)
    try:
        assert json.loads(server.answer(said('folder')))['decision'] == 'allow'
        assert json.loads(server.answer(b'{"event": "message", "role": "user", "text": "a secret"}'))['decision'] == 'deny'
    finally:
        server.end()


@pytest.mark.skipif(sys.platform == 'win32', reason='a folder in use stays there')
def test_the_folder_it_was_started_in_may_go(home, tmp_path_factory, monkeypatch):
    here = tmp_path_factory.mktemp('here')
    monkeypatch.chdir(here)
    server = serve.Server(str(home), limit=5)
    try:
        for _ in range(2):
            assert json.loads(server.answer(CALL))['decision'] == 'deny'
            if here.exists():
                here.rmdir()
        server.end()                                    # as after a check that takes too long
        assert json.loads(server.answer(CALL))['decision'] == 'deny'
    finally:
        server.end()


@pytest.mark.skipif(sys.platform == 'win32', reason='a folder in use stays there')
def test_a_configuration_that_was_found_from_a_folder_that_is_gone(home, monkeypatch):
    here = home / 'here'
    here.mkdir()
    monkeypatch.chdir(here)
    server = serve.Server(os.pardir, limit=5)
    try:
        assert json.loads(server.answer(CALL))['decision'] == 'deny'
        here.rmdir()
        for _ in range(2):                              # in the process that is there, and in one that would have to start
            answer = json.loads(server.answer(CALL))
            assert answer['decision'] is None and 'No such file or directory' in answer['why']
            server.end()
    finally:
        server.end()


@pytest.mark.skipif(not hasattr(signal, 'SIGSTOP'), reason='only POSIX can stop a process')
def test_a_worker_that_reads_nothing(ask):
    assert ask('Hi')[0] == 'allow'
    os.kill(ask.server.worker.process.pid, signal.SIGSTOP)
    assert ask('x' * 5_000_000) == (None, 'unchecked', 'no answer within 2 seconds')
    assert ask('a secret')[0] == 'deny'


def test_a_fault_of_the_server_leaves_no_answer_behind(ask, monkeypatch):
    first = ask('Hi') and ask.server.worker
    monkeypatch.setattr(serve.Worker, 'ask', lambda *_: 1 / 0)
    assert ask('Hi')[2] == 'the verifier failed: ZeroDivisionError: division by zero' and ask.server.worker is None
    monkeypatch.undo()
    assert ask('a secret')[0] == 'deny' and ask.server.worker is not first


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


@pytest.mark.skipif(sys.platform == 'win32', reason='a process can only be asked for so on POSIX')
@pytest.mark.parametrize('text', ['Hi', 'loop'])
def test_the_worker_does_not_outlive_who_asks(home, text):
    p = subprocess.Popen([sys.executable, '-m', 'agent_verifier', 'serve', '--limit', '1'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd=home, env={'PYTHONPATH': SRC})
    p.stdin.write(said('Hi') + b'\n')
    p.stdin.flush()
    p.stdout.readline()
    p.stdin.write(said(text) + b'\n')
    p.stdin.flush()
    time.sleep(0.3)
    p.kill()
    p.wait()
    assert not alive(int((home / 'cache.txt').read_text()))


def test_a_tool_call_takes_a_few_milliseconds(ask):
    ask(CALL)
    times = []
    for _ in range(200):
        start = time.perf_counter()
        ask(CALL)
        times.append(time.perf_counter() - start)
    assert statistics.median(times) < 0.01


def test_a_module_without_its_source(home, ask, monkeypatch):
    monkeypatch.syspath_prepend(home)                   # the worker gets the same path
    (home / 'later.py').write_text('def change(): pass\n')
    py_compile.compile(str(home / 'later.py'), str(home / 'later.pyc'))
    (home / 'later.py').unlink()
    assert (ask('import')[0], ask('a secret')[0]) == ('allow', 'deny')


@pytest.mark.parametrize('limit', ['0', '-1', 'nan', 'inf', '86401', 'soon', ''])
def test_a_limit_that_is_none(limit, capsys):
    with pytest.raises(SystemExit):
        cli.main(['serve', '--limit', limit])
    assert '--limit' in capsys.readouterr().err
