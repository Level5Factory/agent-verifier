"""The laws of the combinators, on suites and inputs made at random from fixed seeds."""
import random

import pytest

from agent_verifier import ASK, ENFORCE, SHADOW, WARN, Check, Finding, Input, Part, all_, at, compile_plan, each, empty, first, gate, when
from agent_verifier.compose import All, normal

CHANGE = frozenset({'change'})


def word(name, level):
    def run(i):
        return [Finding('t.' + name, p.name, 'has ' + name, level=level) for p in i.parts if name in p.text]
    return Check('t.' + name, run, CHANGE)


def broken(i):
    raise RuntimeError('broken')


LEAVES = [word('a', SHADOW), word('b', WARN), word('c', ASK), word('d', ENFORCE), word('e', ENFORCE),
          Check('t.broken', broken, CHANGE), Check('t.other', lambda i: [], frozenset({'message'}))]


def has(letter):
    return lambda i: any(letter in p.text for p in i.parts)


GUARDS = [has('a'), has('d'), has('e')]


def parts(i):
    return [Input(i.surface, (p,)) for p in i.parts]


def suite(r, depth=3):
    kind = r.choice(['leaf'] * 3 + ['all', 'gate', 'when', 'each', 'first', 'at', 'empty']) if depth else 'leaf'
    if kind == 'leaf':
        return r.choice(LEAVES)
    if kind == 'empty':
        return empty
    if kind == 'when':
        return when(r.choice(GUARDS), suite(r, depth - 1))
    if kind == 'each':
        return each(parts, suite(r, depth - 1))
    if kind == 'at':
        return at(r.randrange(4), suite(r, depth - 1))
    make = {'all': all_, 'gate': gate, 'first': first}[kind]
    return make(*[suite(r, depth - 1) for _ in range(r.randrange(1, 4))])


def change(r):
    return Input('change', tuple(Part('f%d' % n, ''.join(r.sample('abcdexyz', r.randrange(0, 4)))) for n in range(r.randrange(0, 4))))


def seen(c, i):
    report = compile_plan(c)(i)
    return report.findings, report.errors, report.outcome()


def same(left, right, trials=400):
    """The first input and suites on which two ways to build a suite differ, or None."""
    r = random.Random(7)
    for _ in range(trials):
        a, b, c = (suite(r) for _ in range(3))
        i = change(r)
        if seen(left(a, b, c), i) != seen(right(a, b, c), i):
            return a, b, c, i
    return None


P, Q = GUARDS[:2]
LAWS = {
    'all is associative': (lambda a, b, c: all_(a, all_(b, c)), lambda a, b, c: all_(all_(a, b), c)),
    'all is commutative': (lambda a, b, c: all_(a, b, c), lambda a, b, c: all_(c, a, b)),
    'the empty check is the unit of all': (lambda a, b, c: all_(a, empty), lambda a, b, c: all_(a)),
    'the empty check is the unit of gate': (lambda a, b, c: gate(empty, a, empty), lambda a, b, c: gate(a)),
    'gate is associative': (lambda a, b, c: gate(a, gate(b, c)), lambda a, b, c: gate(gate(a, b), c)),
    'guards fuse': (lambda a, b, c: when(P, when(Q, a)), lambda a, b, c: when(lambda i: P(i) and Q(i), a)),
    'each distributes over all': (lambda a, b, c: each(parts, all_(a, b)), lambda a, b, c: all_(each(parts, a), each(parts, b))),
    'the outer level wins': (lambda a, b, c: at(ENFORCE, at(WARN, a)), lambda a, b, c: at(ENFORCE, a)),
    'the normal form changes nothing': (lambda a, b, c: a, lambda a, b, c: normal(a)),
}


@pytest.mark.parametrize('law', LAWS)
def test_law(law):
    assert same(*LAWS[law]) is None


def test_a_combinator_that_breaks_associativity_is_caught():
    def follow(a, b):                               # planted: b runs only when a found something
        plan = compile_plan(a)
        return all_(a, when(lambda i: bool(plan(i).findings), b))
    assert same(lambda a, b, c: follow(a, follow(b, c)), lambda a, b, c: follow(follow(a, b), c)) is not None


def test_a_nested_suite_compiles_to_the_flat_one():
    a, b, c, d = LEAVES[:4]
    assert normal(all_(all_(a, empty), all_(b, all_(c, d)))) == All((a, b, c, d))
    assert normal(gate(gate(a, b), gate(c, d))) == gate(a, b, c, d)
    assert normal(when(P, when(Q, all_(a)))) == normal(when(P, when(Q, a)))


def test_gate_stops_at_what_blocks_and_only_there():
    i = Input('change', (Part('f', 'bd'),))
    b, d, e = LEAVES[1], LEAVES[3], word('d', WARN)
    assert [f.rule for f in compile_plan(gate(b, d))(i).findings] == ['t.b', 't.d']
    assert compile_plan(gate(d, b))(i).ran == 1
    assert compile_plan(gate(e, b))(i).ran == 2
    assert compile_plan(gate(LEAVES[5], b))(i).ran == 1     # what could not be checked does not open the gate


def test_first_takes_the_first_that_applies():
    i = Input('change', (Part('f', 'bd'),))
    assert [f.rule for f in compile_plan(first(LEAVES[6], LEAVES[1], LEAVES[3]))(i).findings] == ['t.b']


@pytest.mark.parametrize('c, outcome', [
    (LEAVES[1], 'pass'), (LEAVES[3], 'fail'), (LEAVES[5], 'unchecked'), (LEAVES[6], 'unchecked'), (empty, 'unchecked'),
    (when(has('z'), LEAVES[3]), 'pass'), (all_(LEAVES[3], LEAVES[5]), 'fail'), (all_(LEAVES[1], LEAVES[5]), 'unchecked'),
    (when(broken, LEAVES[1]), 'unchecked'), (each(broken, LEAVES[1]), 'unchecked'), (first(when(broken, LEAVES[1])), 'unchecked'),
    (first(when(broken, LEAVES[1]), LEAVES[1]), 'unchecked'),
])
def test_outcome(c, outcome):
    assert compile_plan(c)(Input('change', (Part('f', 'bd'),))).outcome() == outcome


def test_what_is_no_check_is_refused():
    with pytest.raises(TypeError):
        compile_plan(all_('licences'))
    with pytest.raises(ValueError):
        at(9, LEAVES[0])
    with pytest.raises(ValueError):
        Check('t.x', broken, 'change')
    with pytest.raises(ValueError):
        Check('t.x', broken, CHANGE, cost='free')
