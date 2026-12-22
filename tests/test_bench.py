"""The benchmarks' gate fails on what it is there to catch. The measuring itself is `python3 bench/bench.py`."""
import importlib.util
import os
import time

from agent_verifier import Check, all_
from agent_verifier.compose import normal

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bench', 'bench.py')
spec = importlib.util.spec_from_file_location('bench', FILE)
assert spec and spec.loader
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def slow(i):
    time.sleep(bench.CALL_MS / 1000 * 1.5)
    return []


def test_a_planted_slow_check_breaks_the_bound():
    suite, i, bound = bench.workloads()['a message of 2 KB']
    planted = all_(suite, Check('x.slow', slow, frozenset({'message'})))
    assert bench.broken('x', bench.p99(bench.times(planted, i, 5)), bound)
    assert bench.broken('x', bound, bound) is None


def test_a_planted_import_at_the_start_breaks_the_gate(tmp_path):
    (tmp_path / 'verifier.toml').write_text('')
    site = bench.install(str(tmp_path / 'site'), ['records'])
    assert bench.early(bench.start(site, str(tmp_path))[2]) is None
    planted = bench.PROBE.replace('import cli', 'import cli\nimport agent_verifier_records')
    assert 'agent_verifier_records' in bench.early(bench.start(site, str(tmp_path), planted)[2])


def test_planted_memory_at_the_start_breaks_the_bound(tmp_path):
    (tmp_path / 'verifier.toml').write_text('')
    site = bench.install(str(tmp_path / 'site'), ['records'])
    hoard = b'x' * 200_000_000                      # the memory of the process that measures is not the start's
    plain, planted = (bench.start(site, str(tmp_path), bench.PROBE.replace('import cli', 'import cli' + more))[1]
                      for more in ('', '\nhoard = b"x" * 30_000_000'))
    assert plain < len(hoard) / 2**20 and bench.broken('x', planted / plain, bench.START)


def test_p99():
    assert bench.p99(list(range(1, 101))) == 99 and bench.p99([5]) == 5


def test_nested_and_flat_hold_the_same_checks():
    suite, i, _ = bench.workloads()['one file of 2 KB written']
    assert len(normal(bench.nested(suite)).items) == len(normal(bench.flat(suite)).items) == len(suite.items)
