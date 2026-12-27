"""Answering events, once or for as long as a harness sends them.

`Judge` answers one event after another by the `verifier.toml` of a folder. `verify decide` asks it once. `verify serve`
keeps it in a worker process, which the packs share with nobody: whatever a check does there, be it a crash, a loop or a
print, it costs at most the answer to its own event. That one then says that there is no decision."""
import atexit
import contextlib
import gc
import io
import json
import os
import signal
import sys
import threading
import time
import traceback
from importlib.util import source_from_cache

from agent_verifier import compose, config, ext, output, protocol
from agent_verifier.check import told

LIMIT = 10.0                                            # seconds for one event, the loading of the packs included
MOST = 86_400                                           # seconds that somebody can choose, a day: systems cannot wait for ever
SAFE_PATH = 'PYTHONSAFEPATH'
AGAIN = b''                                             # what a worker says when another one has to answer


def _state(path):
    """What tells one version of a file from another, or None where there is none."""
    try:
        s = os.stat(path)
    except (OSError, ValueError):
        return None
    return s.st_mtime_ns, s.st_size, s.st_ino, s.st_dev


class Watch:
    """The files read while the packs load, each as it was just before. A process can have one, and has it to its end."""

    def __init__(self):
        self.files, self.on, self.modules = {}, False, len(sys.modules)
        sys.addaudithook(self._heard)

    def _heard(self, what, args):
        if what != 'open' or not isinstance(args[0], str) or args[2] & (os.O_WRONLY | os.O_RDWR):
            return
        file = os.path.abspath(args[0]) if self.on else None
        if args[0].endswith('.pyc'):                    # Python looks there first for each module, also while a check runs
            with contextlib.suppress(ValueError):       # it is no such file, but one like any other
                file = source_from_cache(args[0])
        if file:
            self.files.setdefault(file, _state(file))

    @contextlib.contextmanager
    def loading(self):
        self.on = True
        try:
            yield
        finally:
            self.on = False
            self.note()

    def note(self):
        """Take in the modules that are new. Python may read one from its cache, so that nobody opens the source."""
        if len(sys.modules) != self.modules:
            for m in list(sys.modules.values()):
                file = getattr(m, '__file__', None)
                if isinstance(file, str) and file not in self.files:
                    self.files[file] = _state(file)
            self.modules = len(sys.modules)

    def changed(self):
        return any(_state(path) != state for path, state in list(self.files.items()))        # a thread of a check may add one


class Judge:
    """Answers events by the configuration in one folder. `named` says that somebody chose the folder."""

    def __init__(self, home, named=False, watch=None):
        self.home, self.named, self.watch = home, named, watch
        self.conf, self.plans = None, {}

    def _load(self, event):
        self.conf = self.conf or config.load(self.home)
        if self.conf is None and (self.named or not os.path.isdir(self.home)):      # it is a slip and no choice
            raise config.ConfigError('there is no %s in %s' % (config.NAME, self.home))
        suite = self.conf and config.suite(self.conf, event)
        return suite and compose.compile_plan(suite)

    def _plan(self, event):
        if event not in self.plans:
            with self.watch.loading() if self.watch else contextlib.nullcontext():
                self.plans[event] = self._load(event)
        return self.plans[event]

    def decide(self, data):
        """The answer to an event, as a record."""
        i, ignored = protocol.read(data, time.time_ns())
        plan = self._plan(i.event)
        if plan is None:
            why = '%s has no [suite.%s]' % (config.NAME, i.event) if self.conf else 'there is no %s in %s' % (config.NAME, self.home)
            return protocol.no_answer('nothing', why, ignored)
        if i.surface == 'message' and not i.parts[0].text.strip():
            return protocol.no_answer('nothing', 'the text is empty', ignored)
        return protocol.answer(output.without_hidden(plan(i))[0], ignored)

    def answer(self, data):
        """The answer as JSON in ASCII and on one line, so that any reader can take it, the exit code that goes with it, and
        why there is no decision. Whatever goes wrong, there is an answer."""
        me = os.getpid()
        try:
            record = self.decide(data)
            line = json.dumps(record)
            result = line, output.PASSED if record['decision'] is not None else output.CODES.get(record['outcome'], output.NOTHING), record['why']
        except BaseException as e:
            result = failed(e) if os.getpid() == me else None
        if os.getpid() != me:                           # a check has split the process in two, and only one may answer
            os._exit(output.UNCHECKED)
        return result


def failed(e):
    """The same for an event that this error kept from an answer."""
    used = isinstance(e, (protocol.EventError, config.ConfigError, ext.PackError, OSError))
    if not used:                                        # a fault of the verifier's own
        traceback.print_exc()
    why = str(e) if used else 'the verifier failed: ' + told(e)
    return json.dumps(protocol.no_answer('unchecked', why)), output.MISUSED if used else output.UNCHECKED, why


def quiet():
    """Send what anything writes to the standard output, be it a check or a command that it starts, to standard error."""
    os.dup2(2 if sys.stderr else os.open(os.devnull, os.O_WRONLY), 1)


def _bell(seconds):
    """End this process after so many seconds, 0 for never. The one that serves sees to that itself, but it may be gone."""
    if hasattr(signal, 'setitimer'):
        signal.setitimer(signal.ITIMER_REAL, seconds)


@contextlib.contextmanager
def _safe_path():
    """Python processes that start in here take no module from the current folder, where an agent may write."""
    before = os.environ.get(SAFE_PATH)
    os.environ[SAFE_PATH] = '1'
    try:
        yield before
    finally:
        _restore(before)


def _restore(before):
    os.environ.pop(SAFE_PATH, None)
    if before is not None:
        os.environ[SAFE_PATH] = before


def _work(pipe, home, named, limit, before, once=False):
    """The worker. It ends when nobody can ask any more, and when a file that it has loaded is no longer the same."""
    if hasattr(os, 'setsid'):
        os.setsid()                                     # a group of its own, so that what a check starts can be ended with it
        files = {*range(3, 99)}
        with contextlib.suppress(OSError):              # where the system lists there what is open
            files.update(map(int, os.listdir('/dev/fd')))
        for n in files - {0, 1, 2}:                     # nor may that keep the way to the server open
            with contextlib.suppress(OSError):
                os.set_inheritable(n, False)
    signal.signal(signal.SIGINT, signal.SIG_IGN)        # an interruption is for the process that serves
    _restore(before)
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)        # the events are not for a command that a check starts
    if once:                                            # whoever asks only once may wait until nobody can write there any more
        os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
    quiet()
    if sys.stdout:                                      # what a check says must not be lost when the process is ended
        sys.stdout.reconfigure(line_buffering=True)
    judge, here = Judge(home, named, Watch()), os.getcwd()
    with contextlib.suppress(EOFError, OSError):
        while True:
            _bell(once and limit + 1)
            data = pipe.recv_bytes()
            _bell(limit + 1)
            if judge.watch.changed():
                pipe.send_bytes(AGAIN)
                return
            line = None
            try:
                os.chdir(here)                          # a check may have gone elsewhere
            except OSError as e:                        # that folder is gone, and `home` may be found from there
                line = None if os.path.isabs(home) else failed(e)[0]
            line = line or judge.answer(data)[0]
            judge.watch.note()
            pipe.send_bytes(line.encode('ascii'))
            if once:
                _end_well()
                return


def _end_well():
    """What Python does as it ends, and leaves out in a process that was split off from another: call what the packs have registered
    for the end, and write out what open files still hold in memory."""
    atexit._run_exitfuncs()
    for x in gc.get_objects():
        if issubclass(type(x), io.IOBase):
            with contextlib.suppress(Exception):
                x.flush()


def _hang_up(pipe):
    """Let go who waits at this pipe. What a check left behind in a group of its own can still hold the other end."""
    import socket
    if hasattr(socket, 'AF_UNIX') and hasattr(os, 'killpg'):
        with contextlib.suppress(OSError), socket.fromfd(pipe.fileno(), socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.shutdown(socket.SHUT_RDWR)


class Worker:
    def __init__(self, home, named, limit, once=False):
        import multiprocessing                          # here, because `verify decide` would pay for it at each start
        context = multiprocessing.get_context('fork' if once and hasattr(os, 'fork') else 'spawn')      # which is quicker, and safe without threads
        self.pipe, there = context.Pipe()
        with there, _safe_path() as before:
            self.process = context.Process(target=_work, args=(there, home, named, limit, before, once))
            self.process.start()
        self.talk = None

    def ended(self, patience=0.0):
        """Whether it has ended, or does within so many seconds. It keeps its number until `end` has asked for its exit code."""
        from multiprocessing.connection import wait
        return bool(wait([self.process.sentinel], patience))

    def ask(self, data, until):
        """The answer to an event. EOFError: the worker has ended."""
        answers, faults = [], []

        def talk():
            try:
                self.pipe.send_bytes(data)
                answers.append(self.pipe.recv_bytes())
            except (EOFError, OSError):
                faults.append(EOFError())
            except BaseException as e:                  # such as too little memory for the answer
                faults.append(e)
        thread = threading.Thread(target=talk, daemon=True)         # because a worker may stop in the middle of either
        thread.start()
        self.talk = thread
        thread.join(max(0, until - time.monotonic()))
        if thread.is_alive():
            raise TimeoutError
        for fault in faults:
            raise fault
        return answers[0]

    def end(self, patience=0.0):
        """End it and what its checks have started, and give its exit code. With patience, it may end by itself."""
        if not (self.talk and self.talk.is_alive()):
            self.pipe.close()
        self.ended(patience)
        if hasattr(os, 'killpg'):
            with contextlib.suppress(OSError):          # it may not have made its group yet
                os.killpg(self.process.pid, signal.SIGKILL)
        self.process.kill()
        self.process.join()
        if self.talk and self.talk.is_alive():
            _hang_up(self.pipe)
            self.talk.join(1)
        if not (self.talk and self.talk.is_alive()):    # or its rest could go to whatever gets the number of the pipe next
            self.pipe.close()
        return self.process.exitcode


class Server:
    """Keeps one worker, and another one when that has ended. Say `once` to ask only once, which starts faster."""

    def __init__(self, home, named=False, limit=LIMIT, once=False):
        self.home, self.named, self.limit, self.once, self.worker = home, named, limit, once, None

    def start(self):
        if self.worker is None:
            try:
                os.getcwd()
            except OSError:                             # the folder that this was started in is gone, and no process starts there
                if not os.path.isabs(self.home):        # it was found from there
                    raise
                os.chdir(self.home)
            self.worker = Worker(self.home, self.named, self.limit, self.once)

    def end(self, patience=0.0):
        worker, self.worker = self.worker, None
        return worker.end(patience) if worker else 0

    def _ask(self, data):
        until = time.monotonic() + self.limit
        if self.worker and self.worker.ended():         # while nobody asked it, so not by this event
            self.end()
        try:
            self.start()
            while (line := self.worker.ask(data, until)) == AGAIN:
                left = until - time.monotonic()
                self.end(patience=max(0, min(1, left / 2)))         # it writes out what its checks have not yet written
                self.start()                            # one that loads what has changed
            return line
        except EOFError:
            raise ChildProcessError('the process of the checks ended before it answered (exit code %s)' % self.end(patience=1)) from None
        except TimeoutError:
            self.end()
            raise TimeoutError('no answer within %g seconds' % self.limit) from None
        except BaseException:                           # or its answer would be taken for that to the next event
            self.end()
            raise

    def answer(self, data):
        """The answer to an event, as a line. There always is one."""
        try:
            return self._ask(data)
        except Exception as e:
            why = str(e) if isinstance(e, (TimeoutError, ChildProcessError)) else 'the verifier failed: ' + told(e)
            with contextlib.suppress(OSError, ValueError):
                print('verify: no decision: %s' % output.plain(why), file=sys.stderr)
            return json.dumps(protocol.no_answer('unchecked', why)).encode('ascii')


def serve(server, events, out):
    """Answer each line of `events` with a line, in order, until there are no more."""
    try:
        with contextlib.suppress(OSError):
            server.start()
        for data in events:
            out.write(server.answer(data) + b'\n')
            out.flush()
            with contextlib.suppress(OSError):          # one that ended has a successor before the next event comes
                server.start()
    finally:
        server.end(patience=1)


def seconds(text):
    """A time limit as somebody writes it."""
    value = float(text)
    if not 0 < value <= MOST:
        raise ValueError(text)
    return value
