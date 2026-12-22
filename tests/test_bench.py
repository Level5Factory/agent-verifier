"""The benchmarks' gate fails on what it is there to catch. The measuring itself is `python3 bench/bench.py`."""
import importlib.util
import os
import time

import pytest

from agent_verifier import Check, all_, compile_plan
from agent_verifier.compose import checks_in, normal

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bench', 'bench.py')
spec = importlib.util.spec_from_file_location('bench', FILE)
assert spec and spec.loader
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


@pytest.fixture(autouse=True)
def no_terms(monkeypatch):
    monkeypatch.delenv('AGENT_VERIFIER_DISCLOSURE', raising=False)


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


def test_no_pack_costs_a_start_that_names_none(tmp_path):
    bare, full, modules = bench.starts(str(tmp_path), runs=2)            # its time is left to the benchmark: a busy machine
    assert bench.broken('x', full[1] / bare[1], bench.START) is None     # would fail the tests by chance
    assert bench.early(modules) is None and len(bench.PACKS) > 5


@pytest.mark.parametrize('one,nested,full,modules,says', [
    (10, 1.25, [1.25, 1.25], [], None),
    (11, 1, [1, 1], [], 'a planted run: 11.00'),
    (1, 1.3, [1, 1], [], 'a nested suite against a flat one: 1.30'),
    (1, 1, [1.3, 1], [], 'packs against none: 1.30'),
    (1, 1, [1, 1.3], [], 'the memory of the same: 1.30'),
    (1, 1, [1, 1], ['agent_verifier_x'], 'no suite names them: agent_verifier_x'),
])
def test_each_broken_bound_fails_the_gate(monkeypatch, capsys, one, nested, full, modules, says):
    monkeypatch.setattr(bench, 'workloads', lambda: {'a planted run': (None, None, 10), 'one file of 2 KB written': (None, None, 10)})
    monkeypatch.setattr(bench, 'nested', lambda suite: nested)
    monkeypatch.setattr(bench, 'flat', lambda suite: 1)
    monkeypatch.setattr(bench, 'times', lambda suite, i, runs=0: [suite or one])
    monkeypatch.setattr(bench, 'starts', lambda folder: ([1, 1], full, modules))
    assert bench.main() == (1 if says else 0)
    out = capsys.readouterr().out
    assert out.count('FAILED') == (0 if not says else 2 if one > 10 else 1) and (says or 'every bound holds') in out


def test_every_pack_is_measured():
    """Each of its checks looks at a workload, and finishes."""
    names = set()
    for suite, i, _ in bench.workloads().values():
        report, checks = compile_plan(suite)(i), checks_in(suite)
        assert not report.errors and report.ran == len(checks), report
        names |= {c.name.partition('.')[0] for c in checks}
    assert names == set(bench.PACKS)


def test_p99():
    assert bench.p99(list(range(1, 101))) == 99 and bench.p99([5]) == 5


def test_nested_and_flat_hold_the_same_checks():
    suite, i, _ = bench.workloads()['one file of 2 KB written']
    assert len(normal(bench.nested(suite)).items) == len(normal(bench.flat(suite)).items) == len(suite.items)
