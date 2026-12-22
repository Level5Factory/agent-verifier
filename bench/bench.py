"""The benchmarks, and the gate that holds them to the architecture's bounds.

    python3 bench/bench.py            measure, print a table, and exit 1 when a bound is broken

A time is the 99th percentile over many runs in one process on one core, after the suite is compiled. Two costs of
flexibility are held too: a nested suite against the same checks written flat, and the start of the command with every
pack here installed and none configured against the start with none installed."""
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import replace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from agent_verifier import Input, Part, all_, compile_plan, ext, when  # noqa: E402

PACKS = sorted(x for x in os.listdir(os.path.join(ROOT, 'packs')) if os.path.isfile(os.path.join(ROOT, 'packs', x, 'pyproject.toml')))
MESSAGE_MS, CALL_MS = 50, 10                    # the architecture's bounds, at the 99th percentile
NESTED, START = 1.25, 1.25                      # how much slower than the plain case, measuring error included

SENTENCE = 'The order of table %d ships on Monday, and [the notes](docs/notes-%d.md) say who packs it. '


def text(size):
    """Plain prose of `size` bytes, in paragraphs of six sentences."""
    return ''.join(SENTENCE % (n, n) + '\n\n' * (n % 6 == 5) for n in range(size // 80))[:size]


def folder(name):
    return os.path.join(ROOT, 'packs', name, 'agent_verifier_' + name.replace('-', '_'))


def checks(name, **settings):
    return ext.checks_of(ext.find(name, folder(name)), settings)


TERMS = {'required': False, 'terms': ['blue heron %d' % n for n in range(180)] + [r're:\bproject[- ]%d\b' % n for n in range(20)]}


def workloads():
    """name -> (suite, input, bound in milliseconds)"""
    message = all_(*checks('disclosure', **TERMS), *checks('records'))
    change = all_(*checks('disclosure', **TERMS), *checks('records'), *checks('guidance'), *checks('licences'))
    small = text(2_000)
    push = all_(*checks('git-safety', roots=['a1' * 20]))
    refs = (*(Part('refs/heads/table-%d' % n, 'updated', 'ref') for n in range(20)), Part('root', 'a1' * 20, 'root'))
    plan = all_(*checks('plans', files=['plan.json'], documents=['notes.md']))
    packages = [{'id': 'P%d' % n, 'needs': ['P%d' % (n - 1)] * (n > 1), 'goals': ['G%d' % n]} for n in range(1, 31)]
    goals = {'G%d' % n: 'Table %d' % n for n in range(1, 31)}
    rows = '\n'.join('| %s | %s |' % x for x in goals.items())
    cycle = next(f.input for f in ext.find('lifecycle-definition', folder('lifecycle-definition')).fixtures if len(f.input.parts) == 2)
    return {
        'a message of 20 KB': (message, Input('message', (Part('reply', text(20_000), 'message'),)), MESSAGE_MS),
        'a message of 2 KB': (message, Input('message', (Part('reply', small, 'message'),)), CALL_MS),
        'a message of 20 KB of numbers': (message, Input('message', (Part('reply', '1,234,' * 3_400, 'message'),)), MESSAGE_MS),
        'one file of 2 KB written': (change, Input('change', (Part('AGENTS.md', small),), tree=frozenset(['AGENTS.md'])),
                                     CALL_MS),
        'one module of 2 KB written': (change, Input('change', (Part('src/a.py', 'import json\n\nX = """%s"""\n' % small),),
                                                     tree=frozenset(['src/a.py', 'AGENTS.md'])), CALL_MS),
        'one plan of 2 KB written': (plan, Input('change', (Part('plan.json', json.dumps({'packages': packages, 'goals': goals})),
                                                            Part('notes.md', rows)), tree=frozenset(['plan.json', 'notes.md'])), CALL_MS),
        'one life cycle of 4 KB written': (all_(*checks('lifecycle-definition', adoption=['lifecycle-adoption.yaml'])), cycle, CALL_MS),
        'a push of 20 branches': (push, Input('push', refs), CALL_MS),
        'a push of 100 commits that two have read': (all_(*checks('readings', by=['one', 'two'])), Input(
            'commits', tuple(Part('commit %d' % n, 'x', 'commit', commit=str(n)) for n in range(100)),
            notes={str(n): (('one', 'nothing found'), ('two', 'nothing found')) for n in range(100)}), CALL_MS),
        'a report of 1,000 tests': (all_(*checks('test-reports')), Input('message', (Part(
            'report.xml', '<testsuite>%s</testsuite>' % ('<testcase classname="kitchen" name="soup"/>' * 1_000), 'message'),)), CALL_MS),
    }


def times(suite, i, runs=400):
    """The time of each run in milliseconds, after a few that warm up."""
    plan, out = compile_plan(suite), []
    for n in range(runs + 20):          # each time with a new text, so that nothing remembered from the last run helps
        i = replace(i, parts=tuple(replace(p, text=p.text + ' ') if p.kind in ('file', 'message') else p for p in i.parts))
        start = time.perf_counter()
        report = plan(i)
        out.append((time.perf_counter() - start) * 1000)
        assert report.ran and not report.errors, report
    return sorted(out[20:])


def p99(values):
    return values[max(0, -(-len(values) * 99 // 100) - 1)]


def nested(suite):
    """The same checks as deep as they go: each in its own guard and its own `all_`."""
    out = all_()
    for c in suite.items:
        out = all_(when(lambda i: True, all_(all_(), c)), out)
    return out


def flat(suite):
    return all_(*(when(lambda i: True, c) for c in suite.items))


# The peak is read from /proc where there is one: getrusage starts from the peak of the process that made this one.
PROBE = '''import json, os, resource, sys, time
start = time.perf_counter()
from agent_verifier import cli
code = cli.main(["--root", sys.argv[1], "run", "any"])
took = (time.perf_counter() - start) * 1000
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform == "darwin" else 1)
if os.path.exists("/proc/self/status"):
    with open("/proc/self/status") as f:
        peak = next(int(line.split()[1]) for line in f if line.startswith("VmHWM:"))
loaded = sorted(m for m in sys.modules if m.startswith("agent_verifier_"))
from agent_verifier import ext
assert code == 4, code
print(json.dumps([took, peak / 1024, loaded, ext.installed()]))'''


def install(folder, packs):
    """A folder that holds these packs as pip would leave them."""
    for name in packs:
        module = 'agent_verifier_' + name.replace('-', '_')
        info = os.path.join(folder, module + '-0.dist-info')
        os.makedirs(info)
        os.symlink(os.path.join(ROOT, 'packs', name, module), os.path.join(folder, module))
        for file, line in (('METADATA', 'Metadata-Version: 2.1\nName: agent-verifier-%s\nVersion: 0\n' % name),
                           ('entry_points.txt', '[agent_verifier.packs]\n%s = %s:pack\n' % (name, module))):
            with open(os.path.join(info, file), 'w') as f:
                f.write(line)
    return folder


def start(site, root, probe=PROBE):
    """One start of the command in a process of its own: its time in ms, its memory in MB, the packs' modules loaded,
    and the packs that the command finds when it looks for them. What is installed beside this Python stays out (-S)."""
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([os.path.join(ROOT, 'src'), site])}
    r = subprocess.run([sys.executable, '-S', '-c', probe, root], env=env, stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(r.stdout.splitlines()[-1])


def starts(folder, runs=40):
    """The least time and memory of a start with no pack installed and with every pack, by turns, and the modules loaded
    with every pack. What else the machine does only adds to a time, so the least is the nearest to the true cost."""
    with open(os.path.join(folder, 'verifier.toml'), 'w'):
        pass
    sites = [install(os.path.join(folder, 'none'), []), install(os.path.join(folder, 'every'), PACKS)]
    got = [[start(site, folder) for site in sites] for _ in range(runs)]
    assert [x[3] for x in got[0]] == [[], PACKS], got[0]                # or the two starts would be the same
    return *[[min(turn[k][x] for turn in got) for x in (0, 1)] for k in (0, 1)], got[0][1][2]


def broken(name, got, bound):
    """The line that says a bound is broken, or None."""
    return '%s: %.2f, over the bound of %.2f' % (name, got, bound) if got > bound else None


def early(modules):
    """The line that names packs imported at the start, or None."""
    return 'packs imported though no suite names them: %s' % ', '.join(modules) if modules else None


def main():
    os.environ.pop('AGENT_VERIFIER_DISCLOSURE', None)           # the terms of whoever measures would be looked for too
    failures = []
    print('%-44s %9s %9s %9s' % ('', 'median', 'p99', 'bound'))
    for name, (suite, i, bound) in workloads().items():
        got = times(suite, i)
        print('%-44s %6.2f ms %6.2f ms %6.0f ms' % (name, statistics.median(got), p99(got), bound))
        failures.append(broken(name, p99(got), bound))
    suite, i, _ = workloads()['one file of 2 KB written']
    turns = [(times(nested(suite), i, 80), times(flat(suite), i, 80)) for _ in range(5)]      # by turns, so that drift hits both
    slow, plain = (min(t for turn in turns for t in turn[k]) for k in (0, 1))
    print('%-44s %9.2f %9s %9.2f' % ('a nested suite against a flat one', slow / plain, '', NESTED))
    failures.append(broken('a nested suite against a flat one', slow / plain, NESTED))
    with tempfile.TemporaryDirectory() as folder:
        bare, full, modules = starts(folder)
    for k, what in enumerate(('the start with %d packs against none' % len(PACKS), 'the memory of the same')):
        print('%-44s %9.2f %9s %9.2f' % (what, full[k] / bare[k], '', START))
        failures.append(broken(what, full[k] / bare[k], START))
    failures.append(early(modules))
    failures = [f for f in failures if f]
    print('\n'.join(['FAILED ' + f for f in failures]) or 'every bound holds')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
