"""The laws of the combinators, on suites and inputs made at random from fixed seeds."""
import random
import time
from dataclasses import replace

import pytest

from agent_verifier import ASK, ENFORCE, SHADOW, WARN, Check, Finding, Input, Part, Report, all_, at, compile_plan, each, empty, first, gate, new, when
from agent_verifier.compose import All, as_written, normal, over
from agent_verifier.model import Before

CHANGE = frozenset({'change'})


def word(name, level, about=True):
    def run(i):
        return [Finding('t.' + name, p.name, 'has ' + name, level=level, line=1, about=name * about) for p in i.parts if name in p.text]
    return Check('t.' + name, run, CHANGE, alone=True)


def broken(i):
    raise RuntimeError('broken')


LEAVES = [word('a', SHADOW), word('b', WARN), word('c', ASK, about=False), word('d', ENFORCE), word('e', ENFORCE, about=False),
          Check('t.broken', broken, CHANGE, alone=True), Check('t.other', lambda i: [], frozenset({'message'}))]


def has(letter):
    return lambda i: any(letter in p.text for p in i.parts)


GUARDS = [has('a'), has('d'), has('e'), lambda i: None]                  # a guard may answer as re.search does


def parts(i):
    return [replace(i, parts=(p,)) for p in i.parts]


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
    assert normal(when(P, all_())) == normal(at(WARN, each(parts, empty))) == empty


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
        a = new(a) if r.random() < 0.5 else a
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


STILL: frozenset[str] = frozenset()


def before(i, touched=None, **more):
    """The input with how it was: the same, but for these parts and this tree, and for the files that the change touched."""
    was = replace(i, **more)
    parts = {p.name: replace(p, before=p.text) for p in was.parts if p.kind == 'file'}
    changed = frozenset(p.name for p in i.parts if p.kind == 'file') if touched is None else touched
    return replace(i, was=Before(replace(was, parts=()), parts, frozenset(parts), changed))


def test_new_stands_at_each_check_and_changes_nothing_else():
    r = random.Random(13)
    for _ in range(300):
        a, i = suite(r), change(r)
        i = replace(i, tree=frozenset(p.name for p in i.parts))
        assert seen(new(a), i) == seen(a, i) == seen(new(a), before(i, parts=())) == seen(new(a), before(i, frozenset(), parts=())) and new(new(a)) == new(a)
        assert normal(new(a)) == normal(new(normal(a))) and seen(normal(new(a)), before(i, STILL)) == seen(new(a), before(i, STILL))
        assert {f.rule for f in as_written(new(a))(before(i, STILL)).findings} <= {'t.c', 't.e'}        # which do not say what they are about
        for other in (all_, gate, first):
            b = suite(r)
            assert new(other(a, b)) == other(new(a), new(b))


def test_a_check_that_could_not_look_at_the_base_leaves_nothing_out():
    def run(i):
        yield from (Finding('t.x', p.name, 'x', line=1, about='x') for p in i.parts)
        if any(p.text == 'broken' for p in i.parts):
            raise ValueError('broken')
    now = Input('change', (Part('f', 'x'), Part('g', 'x')), tree=frozenset({'f', 'g'}))
    report = compile_plan(new(Check('t.x', run, CHANGE)))(before(now, STILL, parts=(Part('f', 'x'), Part('g', 'broken'))))
    assert report.errors == [('t.x', 'on the files before the change: ValueError: broken')] and report.outcome() == 'unchecked'
    assert [f.where for f in report.findings] == ['f', 'g'] and not report.known
    still = before(replace(now, parts=(Part('f', 'broken'),)), STILL)
    assert compile_plan(new(Check('t.x', run, CHANGE)))(still).errors == [('t.x', 'ValueError: broken')]


def test_where_all_is_new_nobody_looks_at_the_base():
    """A check can refuse a repository that lacks the file which a change adds."""
    def run(i):
        return [Finding('t.x', i.parts[0].name, 'x', line=1, about='x')]
    now = Input('change', (Part('f', 'x'),), tree=frozenset({'f'}))
    for parts in ((), (Part('f', 'x'),)):
        report = compile_plan(new(Check('t.x', run, CHANGE)))(before(now, STILL, parts=parts))
        assert not report.errors and [f.where for f in report.findings] == ([] if parts else ['f'])


def test_the_same_fault_in_other_words_is_new():
    def run(level, why, fix, about):
        return lambda i: [Finding('t.x', 'f', why if i.was else 'why', fix if i.was else 'fix', 1, level if i.was else WARN, about=about if i.was else 'x')]
    now = before(Input('change', (Part('f', 'x'),), tree=frozenset({'f'})), STILL)
    for *said, count in ((WARN, 'why', 'fix', 'x', 0), (ENFORCE, 'why', 'fix', 'x', 1), (WARN, 'other', 'fix', 'x', 1), (WARN, 'why', 'other', 'x', 1), (WARN, 'why', 'fix', 'xx', 1)):
        assert len(compile_plan(new(Check('t.x', run(*said), CHANGE)))(now).findings) == count


def test_a_finding_counts_unless_it_was_there_as_often():
    """Equal ones are counted before they are made one. One that names no line, or a line that is not there, always counts."""
    def words(i):
        return [Finding('t.x', p.name, 'has salt', line=n * p.name.startswith('line'), about=x) for p in i.parts for n, x in enumerate(p.text.split('\n'), 1) if x == 'salt'] + [
            Finding('t.x', p.name, 'has no text', line=1, about='x') for p in i.parts if not p.text]
    for name, old, now, touched, counts in (('line', 'salt', 'pepper\nsalt', {'line'}, 0), ('line', 'salt', 'salt\nsalt', {'line'}, 1), ('line', 'salt', 'salt', STILL, 0), ('f', 'salt', 'salt', STILL, 1), ('f', 'salt', 'salt', {'f'}, 1),
                                            ('none', '', '', {'none'}, 1), ('none', '', '', STILL, 1)):
        i = before(Input('change', (Part(name, now),)), touched, parts=(Part(name, old),))
        report = compile_plan(new(Check('t.x', words, CHANGE)))(i)
        assert (len(report.findings), len(report.known)) == (counts, name == 'line'), (name, old, now)


def test_a_finding_about_no_text_is_a_fault_of_its_check():
    report = compile_plan(new(Check('t.x', lambda i: [Finding('t.x', 'f', 'x', line=1, about=1)], CHANGE)))(before(Input('change', (Part('f', 'x'),)), STILL))
    assert not report.findings and 'TypeError' in report.errors[0][1]


def test_a_finding_that_hides_another_word_is_new():
    """What it says and the line that it names can be the same for each secret."""
    def secret(i):
        return [Finding('t.key', p.name, 'holds a key', line=n, words=(p.text.split('\n')[n],), about=x) for p in i.parts for n, x in enumerate(p.text.split('\n'), 1) if x == 'KEY']
    for old, now, lines in (('KEY\none', 'KEY\none\nmore', []), ('KEY\none', 'KEY\ntwo', [1]), ('KEY\none\nKEY\ntwo', 'KEY\ntwo\nKEY\nsix', [3]), ('KEY\none\nKEY\ntwo', 'KEY\ntwo', []),
                            ('KEY\none\nKEY\ntwo', 'KEY\ntwo\nKEY\none', [])):
        report = compile_plan(new(Check('t.key', secret, CHANGE)))(before(Input('change', (Part('f', now),)), {'f'}, parts=(Part('f', old),)))
        assert [f.line for f in report.findings] == lines and len(report.known) == now.count('KEY') - len(lines), (old, now)


def test_what_a_finding_was_about_is_a_file_and_no_other_part():
    now = Input('change', (Part('branch', 'x', 'branch'), Part('f', 'x')), tree=frozenset({'branch', 'commits', 'f'}))
    now = before(now, STILL, parts=(Part('branch', 'x'), Part('f', 'x')))
    for where, counts in (('branch', 1), ('commits', 1), ('f', 0)):
        assert len(compile_plan(new(Check('t.x', lambda i, where=where: [Finding('t.x', where, 'x', line=1, about='x')], CHANGE)))(now).findings) == counts


def test_many_files_one_by_one_take_no_long_time():
    """Four times as many take four times as long, and not sixteen times."""
    salty = Check('t.salt', lambda i: [Finding('t.salt', p.name, 'has salt', '', n, about=x) for p in i.parts for n, x in enumerate(p.text.split('\n'), 1) if x == 'salt'], CHANGE)

    def seconds(many):
        names = ['f%d' % n for n in range(many)]
        now = before(Input('change', tuple(Part(x, 'x\nsalt' + '\ny' * 50) for x in names), tree=frozenset(names)), parts=tuple(Part(x, 'salt' + '\ny' * 50) for x in names))
        start = time.perf_counter()
        report = compile_plan(new(each(parts, salty)))(now)
        assert not report.findings and len(report.known) == many
        return time.perf_counter() - start
    few = min(seconds(1000) for _ in range(5))
    assert min(seconds(4000) for _ in range(3)) < 9 * few


def test_only_a_finding_that_says_what_it_is_about_can_be_an_old_one():
    """And none can about a file that nobody could read, that the check did not get, or that the change takes away."""
    def run(about, line, where):
        return lambda i: [Finding('t.x', where, 'x', line=line, about=about)]
    now = Input('change', (Part('f', 'x'),), tree=frozenset({'f', 'g', 'h', 'i'}), unread=('g',))
    now = before(replace(now, still_unread=('h',)), STILL, parts=tuple(Part(x, 'x') for x in 'fghj'))
    now = replace(now, was=replace(now.was, files=frozenset('fghij'), changed=frozenset('j')))
    for about, line, where, counts in (('x', 1, 'f', 0), ('', 1, 'f', 1), ('x', 0, 'f', 1), ('x', 2, 'f', 1), ('x', 1, 'g', 1), ('x', 1, 'h', 1), ('x', 1, 'i', 1), ('x', 1, 'j', 1)):
        for needs in ((), ('h',)):
            assert len(compile_plan(new(Check('t.x', run(about, line, where), CHANGE, needs=needs)))(now).findings) == counts, (about, line, where)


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


@pytest.mark.parametrize('still, unread', [(('a.md', 'b.md'), ('a.png', 'b.png')), (('a.md',), ()), ((), ('a.png',)), ((), ())])
def test_a_check_gets_the_files_that_it_needs_and_no_others(still, unread):
    """A file that nobody could read must reach the check too, or it would pass as if the file were not there."""
    i = Input('change', (Part('c.md', 'x'),), unread=('c.png',), still=tuple(Part(n, 'x') for n in still), still_unread=unread)
    got = []
    checks = [Check('t.' + str(n), lambda i: got.append(i) or [], CHANGE, needs=needs) for n, needs in enumerate([('a.*',), ()])]
    assert compile_plan(all_(*checks))(i).errors == []
    assert [[p.name for p in x.parts] for x in got] == [['c.md', *(n for n in still if n == 'a.md')], ['c.md']]
    assert [x.unread for x in got] == [('c.png', *(n for n in unread if n == 'a.png')), ('c.png',)]
    assert not any(x.still or x.still_unread for x in got)


def test_a_guard_sees_all_the_pieces_of_a_whole():
    pieces = [Input('change', (Part('f%d' % n, 'd'),), tree=frozenset({'f%d' % n}), unread=('u%d' % n,), piece=True) for n in range(3)]
    asked = []
    assert over(when(lambda i: asked.append(i) or True, LEAVES[3]), pieces).outcome() == 'fail'
    [whole] = asked
    assert (whole.tree, whole.unread, whole.piece) == ({'f0', 'f1', 'f2'}, ('u0', 'u1', 'u2'), False)


@pytest.mark.parametrize('wrong', [{'why': 1}, {'line': '3'}, {'level': '2'}, {'level': 4}, {'level': -1}])
def test_a_finding_that_is_not_made_as_it_should_be_is_an_error(wrong):
    made = Check('t.x', lambda i: [Finding(**{'rule': 't.x', 'where': 'f', 'why': 'w', **wrong})], CHANGE)
    out = compile_plan(made)(Input('change', (Part('f', 'x'),)))
    assert (len(out.errors), out.findings, out.outcome()) == (1, [], 'unchecked')


def test_a_person_can_always_interrupt():
    def stop(i):
        raise KeyboardInterrupt
    for c in (Check('t.x', stop, CHANGE), when(stop, LEAVES[0]), each(stop, LEAVES[0])):
        with pytest.raises(KeyboardInterrupt):
            compile_plan(c)(Input('change', (Part('f', 'x'),)))
