"""The laws of the combinators, on suites and inputs made at random from fixed seeds."""
import random
import time
from dataclasses import replace

import pytest

from agent_verifier import ASK, ENFORCE, SHADOW, WARN, Check, Finding, Input, Part, Report, all_, at, compile_plan, each, empty, first, gate, new, when
from agent_verifier.compose import All, as_written, normal, over

CHANGE = frozenset({'change'})


def word(name, level):
    def run(i):
        return [Finding('t.' + name, p.name, 'has ' + name, level=level) for p in i.parts if name in p.text]
    return Check('t.' + name, run, CHANGE, alone=True)


def broken(i):
    raise RuntimeError('broken')


LEAVES = [word('a', SHADOW), word('b', WARN), word('c', ASK), word('d', ENFORCE), word('e', ENFORCE),
          Check('t.broken', broken, CHANGE, alone=True), Check('t.other', lambda i: [], frozenset({'message'}))]


def has(letter):
    return lambda i: any(letter in p.text for p in i.parts)


GUARDS = [has('a'), has('d'), has('e'), lambda i: None]                  # a guard may answer as re.search does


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
    """What a suite does as it is written. compile_plan would use the laws that are tested here."""
    report = as_written(c)(i)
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
    'first is associative': (lambda a, b, c: first(a, first(b, c)), lambda a, b, c: first(first(a, b), c)),
    'a lone item is itself': (lambda a, b, c: all_(first(a), gate(b)), lambda a, b, c: all_(a, b)),
    'a guard distributes over all': (lambda a, b, c: when(P, all_(a, b)), lambda a, b, c: all_(when(P, a), when(P, b))),
    'guards fuse': (lambda a, b, c: when(P, when(Q, a)), lambda a, b, c: when(lambda i: P(i) and Q(i), a)),
    'each distributes over all': (lambda a, b, c: each(parts, all_(a, b)), lambda a, b, c: all_(each(parts, a), each(parts, b))),
    'the outer level wins': (lambda a, b, c: at(ENFORCE, at(WARN, a)), lambda a, b, c: at(ENFORCE, a)),
    'the normal form changes nothing': (lambda a, b, c: all_(a, b), lambda a, b, c: normal(all_(a, b))),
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
    assert normal(first(first(a, b), first(c, d))) == first(a, b, c, d)
    assert normal(when(P, when(Q, all_(a)))) == normal(when(P, when(Q, a)))


def nested(make, items, r):
    """The items in their order, grouped at random, and each group in groups again."""
    items = list(items)
    while len(items) > 2:
        at_, size = r.randrange(len(items) - 1), r.randrange(2, 4)
        items[at_:at_ + size] = [make(empty, *items[at_:at_ + size])]
    return make(*items)


@pytest.mark.parametrize('make', [all_, gate, first])
def test_any_nesting_has_the_plan_of_the_flat_suite(make):
    r = random.Random(7)
    for _ in range(100):
        items = [when(r.choice(GUARDS), r.choice(LEAVES)) for _ in range(9)]
        assert normal(nested(make, items, r)) == normal(make(*items))


def test_a_nested_suite_costs_what_the_flat_one_costs():
    items = [when(has('x'), LEAVES[n % 5]) for n in range(30)]
    plans = compile_plan(nested(all_, items, random.Random(7))), compile_plan(all_(*items))
    i, least = Input('change', (Part('f', 'x' * 2000),)), [float('inf')] * 2
    for _ in range(300):                                # by turns, and the least time, which other work can only add to
        for k, plan in enumerate(plans):
            start = time.perf_counter()
            plan(i)
            least[k] = min(least[k], time.perf_counter() - start)
    assert least[0] < 1.25 * least[1]


def test_gate_stops_at_what_blocks_and_only_there():
    i = Input('change', (Part('f', 'bd'),))
    b, d, e = LEAVES[1], LEAVES[3], word('d', WARN)
    assert [f.rule for f in compile_plan(gate(b, d))(i).findings] == ['t.b', 't.d']
    assert compile_plan(gate(d, b))(i).ran == 1
    assert compile_plan(gate(e, b))(i).ran == 2
    assert compile_plan(gate(LEAVES[5], b))(i).ran == 1     # what could not be checked does not open the gate


def test_first_takes_the_first_in_which_a_check_runs():
    i = Input('change', (Part('f', 'bd'),))
    out = compile_plan(first(when(has('z'), LEAVES[1]), LEAVES[3], LEAVES[5]))(i)
    assert [f.rule for f in out.findings] == ['t.d'] and (out.ran, out.errors) == (1, [])
    assert compile_plan(first(when(broken, LEAVES[1]), LEAVES[3]))(i).ran == 0      # nobody knows whether it was the one
    assert [f.rule for f in compile_plan(first(LEAVES[6], LEAVES[1], LEAVES[3]))(i).findings] == ['t.b']


@pytest.mark.parametrize('c, outcome', [
    (LEAVES[1], 'pass'), (LEAVES[3], 'fail'), (LEAVES[5], 'unchecked'), (LEAVES[6], 'unchecked'), (empty, 'unchecked'),
    (when(has('z'), LEAVES[3]), 'pass'), (all_(LEAVES[3], LEAVES[5]), 'fail'), (all_(LEAVES[1], LEAVES[5]), 'unchecked'),
    (when(broken, LEAVES[1]), 'unchecked'), (each(broken, LEAVES[1]), 'unchecked'), (first(when(broken, LEAVES[1])), 'unchecked'),
    (first(when(broken, LEAVES[1]), LEAVES[1]), 'unchecked'), (first(LEAVES[6], LEAVES[6]), 'unchecked'),
    (first(when(has('y'), LEAVES[3]), when(has('z'), LEAVES[3])), 'pass'), (when(lambda i: None, LEAVES[3]), 'pass'),
    (when(has('z'), LEAVES[6]), 'unchecked'), (first(when(has('z'), LEAVES[6]), LEAVES[6]), 'unchecked'),
    (each(lambda i: [], LEAVES[1]), 'pass'), (each(lambda i: [], LEAVES[6]), 'unchecked'),
    (when(has('z'), empty), 'unchecked'), (each(parts, empty), 'unchecked'),
])
def test_outcome(c, outcome):
    assert compile_plan(c)(Input('change', (Part('f', 'bd'),))).outcome() == outcome


def test_every_check_is_counted_once():
    i = Input('change', (Part('f', 'bd'),))
    b, d, other = LEAVES[1], LEAVES[3], LEAVES[6]
    for c, counts in ((all_(b, other, when(has('z'), all_(b, d, other))), (1, 2, 2)), (gate(b, d, b, other), (2, 1, 1)),
                      (gate(when(broken, b), d), (0, 1, 0)), (each(lambda i: [], all_(b, other)), (0, 1, 1))):
        out = compile_plan(c)(i)
        assert (out.ran, out.skipped, out.other) == counts


def test_what_is_no_check_is_refused():
    with pytest.raises(TypeError):
        compile_plan(all_('licences'))
    with pytest.raises(ValueError):
        at(9, LEAVES[0])
    with pytest.raises(ValueError):
        Check('t.x', broken, 'change')
    with pytest.raises(ValueError):
        Check('t.x', broken, frozenset({'change', 'mesage'}))
    with pytest.raises(ValueError):
        Check('t.x', broken, CHANGE, cost='free')
    with pytest.raises(ValueError):
        Check('t.x', broken, CHANGE, needs='AGENTS.md')
    for needs in ('./AGENTS.md', 'docs/', '/AGENTS.md', '.'):
        with pytest.raises(ValueError, match='matches no file'):
            Check('t.x', broken, CHANGE, needs=('AGENTS.md', needs))
    for level in ('enforce', -1, 4):
        with pytest.raises(ValueError, match='is not a level'):
            Check('t.x', broken, CHANGE, level=level)


def names(*wanted):
    return lambda i: any(p.name in wanted for p in i.parts)


def test_a_whole_in_pieces_gets_the_report_of_the_whole(monkeypatch):
    monkeypatch.setitem(globals(), 'GUARDS', [names('f0'), names('f1', 'f3'), lambda i: names('f0')(i) and names('f2')(i), broken])
    r, seen = random.Random(11), set()
    for _ in range(1500):
        a, i, cuts = suite(r), change(r), r.sample(range(1, 4), 2)
        pieces = [replace(i, parts=i.parts[x:y], piece=True) for x, y in zip([0, *sorted(cuts)], [*sorted(cuts), None], strict=True) if i.parts[x:y]]
        got, want = over(a, pieces or [i]), compile_plan(a)(i)
        assert got == want, (a, i, pieces)
        seen.add((len(pieces), want.outcome()))
    assert len(seen) > 6


def test_a_check_that_compares_parts_does_not_pass_a_push_in_pieces():
    def run(i):
        return [Finding('t.both', 'here', 'has both')] if {'a', 'b'} <= {p.text for p in i.parts} else []
    both, whole = Check('t.both', run, CHANGE), Input('change', (Part('f0', 'a'), Part('f1', 'b')))
    pieces = [replace(whole, parts=(p,), piece=True) for p in whole.parts]
    for a in (both, gate(both, LEAVES[0]), first(both, LEAVES[0]), at(ASK, both), each(lambda i: [Input(i.surface, i.parts)], both)):
        assert [f.rule for f in over(a, [whole]).findings if f.rule == 't.both'] and over(a, pieces).outcome() == 'unchecked'
    assert over(when(names('f7'), both), pieces).outcome() == 'pass'


def lines(name, word):
    return Check(name, lambda i: [Finding(name, p.name, 'has ' + word, line=n) for p in i.parts for n, x in enumerate(p.text.split('\n'), 1) if word in x], CHANGE)


def test_only_what_a_change_adds_is_new():
    check = lines('t.salt', 'salt')
    for before, text, found in ((None, 'salt', [1]), ('salt', 'salt', []), ('salt', 'x\nsalt', []), ('salt', 'salt\nsalt', [2]), ('salt x', 'salt y\nsalt x', [1]),
                                ('salt x', 'salt y', []), ('salt\nsalt', 'salt', []), ('x', 'x\nsalt', [2]), ('a salt\nb salt', 'b salt\nc salt\nd salt', [3])):
        change = Input('change', (Part('f', text, before=before),), tree=frozenset({'f'}))
        report = compile_plan(new(check))(change)
        assert [f.line for f in report.findings] == found, (before, text)
        assert report.known == len(compile_plan(check)(change).findings) - len(found) and report.ran == 1


def test_nothing_is_new_where_nothing_changed_and_all_is_where_nothing_was():
    r = random.Random(13)
    for _ in range(300):
        a, i = suite(r), change(r)
        same_as_before = replace(i, parts=tuple(replace(p, before=p.text) for p in i.parts))
        assert compile_plan(new(a))(same_as_before).findings == [] and seen(new(a), i) == seen(a, i) and normal(new(new(a))) == normal(new(a))
        assert seen(new(a), same_as_before)[1] == seen(a, i)[1]                  # what could not check is no pass, now or before


def test_what_was_there_before_is_judged_among_what_was_there_before():
    def alone(i):
        return [Finding('t.alone', p.name, 'has no twin') for p in i.parts if p.text and p.name + '.twin' not in i.tree]
    check = new(Check('t.alone', alone, CHANGE))
    kept, gone, came = Part('a', 'x', before='y'), Part('a.twin', '', before='z'), Part('a.twin', 'x')
    assert [f.where for f in compile_plan(check)(Input('change', (kept, gone), tree=frozenset({'a'}))).findings] == ['a']          # its twin was deleted
    assert compile_plan(check)(Input('change', (kept,), tree=frozenset({'a'}))).findings == []                                     # it never had one
    assert [f.where for f in compile_plan(check)(Input('change', (kept, came), tree=frozenset({'a', 'a.twin'}))).findings] == ['a.twin']


def test_a_check_that_could_not_look_at_the_base_leaves_nothing_out():
    def run(i):
        if any(p.text == 'broken' for p in i.parts):
            raise ValueError('broken')
        return [Finding('t.x', p.name, 'x') for p in i.parts]
    report = compile_plan(new(Check('t.x', run, CHANGE)))(Input('change', (Part('f', 'x', before='broken'),), tree=frozenset({'f'})))
    assert len(report.findings) == 1 and report.errors == [] and report.known == 0


def test_a_check_is_for_another_kind_of_input_only_if_it_reads_none():
    inputs = [Input('change', (Part('f0', 'x'),)), Input('message', (Part('m', 'x'),))]
    assert [over(all_(*LEAVES[:2], LEAVES[6], *more), inputs).other for more in ((), (Check('t.push', broken, frozenset({'push'})),))] == [0, 1]


def test_inputs_that_are_no_pieces_get_a_report_each():
    [one, two] = [Input('change', (Part('f0', x),)) for x in 'bd']
    either = first(when(names('f1'), LEAVES[0]), gate(LEAVES[3], LEAVES[1]))
    assert [(f.rule, f.where) for f in over(either, [one, two]).findings] == [('t.b', 'f0'), ('t.d', 'f0')]
    assert over(either, []) == Report()


def test_a_guard_that_asks_for_the_text_of_a_piece_is_not_a_pass():
    pieces = [Input('change', (Part('f0', 'd'),), piece=True)] * 2
    assert over(when(has('d'), LEAVES[3]), pieces).outcome() == 'unchecked'
