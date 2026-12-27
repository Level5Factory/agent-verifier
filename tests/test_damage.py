"""The fixtures tried damaged: each question finds a check that is made wrong on purpose, and leaves the right one alone."""
import functools
import gc
import os
import re
import signal
import threading
import time
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import pytest

from agent_verifier import Check, Finding, Fixture, Input, Pack, Part, cli, damage, ext, output
from agent_verifier.match import matches

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKS = sorted(x for x in os.listdir(os.path.join(ROOT, 'packs')) if os.path.isfile(os.path.join(ROOT, 'packs', x, 'pyproject.toml')))
CHANGE = frozenset({'change'})
NOT_THERE, FOLDER, DELETED = (what for what, _, _ in (damage.ASTRAY[0], *damage.ASTRAY[2:]))


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.delenv('AGENT_VERIFIER_DISCLOSURE', raising=False)
    monkeypatch.setattr(damage, 'LIMIT', 0.25)          # a second for each text that stalls is long for a test


def change(*parts, tree=(), **more):
    parts = [Part(*p) if isinstance(p, tuple) else p for p in parts]
    return Input('change', tuple(parts), tree=frozenset([*(p.name for p in parts), *tree]), **more)


MENU, FINE = change(('menu.md', 'soup, cold'), ('list.md', 'leeks')), change(('menu.md', 'soup, hot'))


def kitchen(look, settings, *fixtures, reads=CHANGE, needs=lambda s: ()):
    """A pack with one check, `look`, that gets the settings and the input."""
    def checks(s):
        return [Check('kitchen.dish', lambda i: look(s, i), reads, needs=needs(s))]
    return Pack('kitchen', (1, 0), checks, settings, [Fixture('kitchen.dish', *f) for f in fixtures or [(True, MENU), (False, FINE)]])


def cold(names, i):
    """What is cold in the files that these patterns name. Nothing is said when there is none."""
    return [Finding('kitchen.dish', p.name, 'it is cold') for p in i.parts if matches(p.name, names) and 'cold' in p.text]


def files(i):
    """The files that are there. No folder, and none that the change deletes."""
    return [*i.unread, *(p.name for p in i.parts if p.text), *(x for x in i.tree if not any(y.startswith(x + '/') for y in i.tree))]


def loud(names, i):
    if not any(matches(x, names) for x in files(i)):
        raise LookupError('no file is named so')
    return [*cold(names, i), *(Finding('kitchen.dish', x, 'nobody can read it') for x in i.unread if matches(x, names))]


def asked(question, pack):
    out = damage.Outcome()
    question(pack, out)
    return out


def leaves(x):
    """The names in a setting, however deep they lie."""
    return [x] if isinstance(x, str) else [z for y in (x.values() if isinstance(x, dict) else x) for z in leaves(y)]


@pytest.mark.parametrize('files', [['menu.md'], ['*.md'], 'menu.md', {'dinner': 'menu.md'}, {'dinner': ['stew.md', 'menu.md']}, [['stew.md', 'menu.md']]])
@pytest.mark.parametrize('look, problems', [(cold, 1), (loud, 0)])
def test_a_setting_that_names_no_file(files, look, problems):
    """The setting `words` names no file, so nobody is asked about it."""
    out = asked(damage.misnamed, kitchen(lambda s, i: look(leaves(s['files']), i), {'files': files, 'words': ['soup']}))
    assert out.problems == ['kitchen.dish says nothing when the setting files names %s, or %s, or %s' % (NOT_THERE, FOLDER, DELETED)] * problems
    assert (out.hints, out.skipped) == ([], []) and out.tried == 4


def test_the_names_of_a_table_are_names_too():
    def look(s, i):
        return cold(list(s['files']), i)
    assert len(asked(damage.misnamed, kitchen(look, {'files': {'menu.md': 'soup'}})).problems) == 1


@pytest.mark.parametrize('seen, words', [
    (lambda i: [*i.unread, *i.tree, *(p.name for p in i.parts)], '%s, or %s' % (FOLDER, DELETED)),
    (lambda i: [x for x in files(i)] + [p.name for p in i.parts], DELETED), (lambda i: [*i.unread, *i.tree], FOLDER)])
def test_a_folder_and_a_deleted_file_are_no_files(seen, words):
    def look(s, i):
        if not any(matches(x, s['files']) for x in seen(i)):
            raise LookupError('no file is named so')
        return cold(s['files'], i)
    assert asked(damage.misnamed, kitchen(look, {'files': ['menu.md']})).problems == ['kitchen.dish says nothing when the setting files names ' + words]


@pytest.mark.parametrize('ask, files', [(lambda x: '*' not in x, ['menu.md']), (lambda x: '*' in x, ['*.md']), (lambda x: '*' not in x, ['*.md'])])
def test_a_name_in_full_and_a_pattern_are_both_tried(ask, files):
    """A check that says something of only one of the two is silent about the other."""
    def look(s, i):
        return [*(Finding('kitchen.dish', x, 'it is missing') for x in s['files'] if ask(x) and not any(matches(y, [x]) for y in i.tree)), *cold(s['files'], i)]
    assert NOT_THERE in ''.join(asked(damage.misnamed, kitchen(look, {'files': files})).problems)


def test_a_setting_for_files_that_should_not_be_there_is_only_to_look_at():
    def look(s, i):
        return [Finding('kitchen.dish', p.name, 'keep it out') for p in i.parts if matches(p.name, s['banned'])]
    out = asked(damage.misnamed, kitchen(look, {'banned': ['*.key']}, (True, change(('door.key', '1234'))), (False, FINE)))
    assert out.problems == [] and len(out.hints) == 1 and 'right only if such a file should not be there' in out.hints[0]


@pytest.mark.parametrize('fine', [change(Part('door.key', '', before='1234')), change(('tests/door.key', '1234')), change(tree=['door.key'])])
def test_a_file_that_is_deleted_or_exempt_does_not_have_to_be_there(fine):
    def look(s, i):
        return [Finding('kitchen.dish', p.name, 'keep it out') for p in i.parts if p.text and matches(p.name, s['banned']) and not matches(p.name, s['allowed'])]
    pack = kitchen(look, {'banned': ['**/*.key'], 'allowed': ['tests/**']}, (True, change(('door.key', '1234'))), (False, fine))
    out = asked(damage.misnamed, pack)
    assert out.problems == [] and len(out.hints) == 1


@pytest.mark.parametrize('fine, problems', [
    (change(('list.md', 'leeks')), ['lists']),                  # no menu in it
    (change(('menu.md', 'hot')), ['menus']),                    # no list
    (change(('list.md', 'leeks'), ('menu.md', 'hot'), ('plan.txt', '')), ['menus', 'lists'])])
def test_a_setting_is_judged_by_a_fixture_that_has_such_a_file(fine, problems):
    def look(s, i):
        return cold(s['menus'], i) + cold(s['lists'], i)
    out = asked(damage.misnamed, kitchen(look, {'menus': ['menu.md'], 'lists': ['list.md']}, (True, change(('menu.md', 'cold'), ('list.md', 'cold'))), (False, fine)))
    assert [x.split()[6] for x in out.problems] == problems and len(out.problems + out.hints) == 2


def test_a_file_is_judged_among_all_the_others():
    """This check needs three files, whichever of them has a new text."""
    def look(s, i):
        return cold(s['files'], i) if len({p.name for p in i.parts}) == 3 else []
    three = [change(('a.md', 'leeks'), ('menu.md', x), ('z.md', 'rye')) for x in ('cold', 'hot')]
    assert len(asked(damage.misnamed, kitchen(look, {'files': ['menu.md']}, (True, three[0]), (False, three[1]))).problems) == 1


def test_a_fixture_of_another_check_says_nothing_of_this_one():
    def checks(s):
        return [Check('kitchen.' + x, lambda i: [Finding('kitchen.dish', p.name, 'keep it out') for p in i.parts if matches(p.name, s['banned'])], CHANGE) for x in ('dish', 'table')]
    key = change(('door.key', '1234'))
    out = asked(damage.misnamed, Pack('kitchen', (1, 0), checks, {'banned': ['*.key']}, [Fixture('kitchen.dish', True, key), Fixture('kitchen.table', False, key)]))
    assert out.problems == [] and len(out.hints) == 1 and out.skipped == ['a setting that names no file: kitchen.table']


def test_only_of_a_change_every_file_is_known():
    """Commits name the files that they change. A check that finds none of its own among them can't tell why."""
    menus = [replace(x, surface='commits') for x in (MENU, FINE)]
    pack = kitchen(lambda s, i: cold(s['files'], i), {'files': ['menu.md']}, (True, menus[0]), (False, menus[1]), reads=frozenset({'commits'}))
    out = asked(damage.misnamed, pack)
    assert (out.problems, out.hints, out.skipped) == ([], [], ['a setting that names no file: kitchen.dish'])


@pytest.mark.parametrize('files', [['menu.md'], ['*.md'], ['*'], ['**'], ['cards/**'], ['cards/*']])
def test_a_deleted_file_fits_what_the_setting_names_instead(files):
    """A check that takes a deleted file for one that is there is found out, whether the setting names an ending or a folder."""
    def look(s, i):
        if not any(matches(p.name, s['files']) for p in i.parts):
            raise LookupError('no file is named so')
        return cold(s['files'], i)
    where = 'cards/menu.md' if 'cards' in files[0] else 'menu.md'
    pack = kitchen(look, {'files': files}, (True, change((where, 'cold'))), (False, change((where, 'hot'))))
    assert asked(damage.misnamed, pack).problems == ['kitchen.dish says nothing when the setting files names ' + DELETED]


def test_a_file_that_only_the_tree_names_is_a_file_too():
    def look(s, i):
        return [Finding('kitchen.dish', x, 'it has no price') for x in sorted(i.tree) if matches(x, s['menus']) and x + '.price' not in i.tree]
    out = asked(damage.misnamed, kitchen(look, {'menus': ['*.md', 'cards']}, (True, change(tree=['menu.md', 'cards', 'cards/a'])), (False, change(tree=['menu.md', 'menu.md.price']))))
    assert len(out.hints) == 1 and out.skipped == []


@pytest.mark.parametrize('name, end', [('menu.md', '.md'), ('**/*.md', '.md'), ('old.menus/list', ''), ('menu', ''), ('menu.*', '')])
def test_the_name_that_is_not_there_ends_like_the_one_that_is(name, end):
    assert damage._ending(name) == end


@pytest.mark.parametrize('text', ['leeks', 'leeks, cold'])
def test_each_setting_is_asked_about_whatever_another_one_finds(text):
    def look(s, i):
        return cold(s['menus'], i) + cold(s['lists'], i)
    both = change(('menu.md', 'soup, cold'), ('list.md', text)), change(('menu.md', 'soup'), ('list.md', 'leeks'))
    out = asked(damage.misnamed, kitchen(look, {'menus': ['menu.md'], 'lists': ['list.md']}, (True, both[0]), (False, both[1])))
    assert [x.split()[6] for x in out.problems] == (['menus', 'lists'] if 'cold' in text else ['menus'])


def test_a_setting_that_has_nothing_to_do_with_what_is_found_counts_for_nothing():
    out = asked(damage.misnamed, kitchen(lambda s, i: cold(['menu.md'], i), {'files': ['menu.md']}))
    assert (out.problems, out.hints, out.tried) == ([], [], 0) and out.skipped == ['a setting that names no file: kitchen.dish with the setting files']


def test_a_name_that_the_pack_refuses_is_no_fault():
    def checks(s):
        if s['files'] != ['menu.md']:
            raise ValueError('there is no such file')
        return [Check('kitchen.dish', lambda i: cold(s['files'], i), CHANGE)]
    out = asked(damage.misnamed, Pack('kitchen', (1, 0), checks, {'files': ['menu.md']}, [Fixture('kitchen.dish', True, MENU)]))
    assert (out.problems, out.tried) == ([], 0) and out.skipped == ['a setting that names no file: kitchen.dish with the setting files']


@pytest.mark.parametrize('question', [damage.misnamed, damage.unread, damage.slow])
def test_a_file_that_a_check_needs_is_a_file_too(question):
    """A change leaves it alone, so a fixture gives it apart from the parts."""
    def look(s, i):
        return [x for x in cold(s['files'], i) if not doubling(i.parts[-1].text)]
    still = Input('change', (Part('list.md', 'leeks'),), still=(Part('menu.md', 'cold'),)), Input('change', still=(Part('menu.md', 'hot'),))
    pack = kitchen(look, {'files': ['menu.md']}, (True, still[0]), (False, still[1]), needs=lambda s: tuple(s['files']))
    out = asked(functools.partial(question, seconds=60) if question is damage.slow else question, pack)
    assert len(out.problems + out.hints) == 1


def refusing(names, i):
    if i.unread:
        raise ValueError('nobody can read it')
    return cold(names, i)


def of_another(names, i):
    return cold(names, i) or [Finding('kitchen.dish', 'list.md', 'the menu is gone')]


@pytest.mark.parametrize('look, hints', [(cold, 1), (of_another, 1), (loud, 0), (refusing, 0)])
def test_a_file_that_cannot_be_read(look, hints):
    out = asked(damage.unread, kitchen(lambda s, i: look(s['files'], i), {'files': ['menu.md']}))
    assert (len(out.hints), out.problems, out.skipped, out.tried) == (hints, [], [], 1)
    assert all('menu.md' in x for x in out.hints)


def test_what_is_not_about_a_file_is_not_asked_about_one():
    out = asked(damage.unread, kitchen(lambda s, i: [Finding('kitchen.dish', 'reply', 'cold')], {}, (True, change(('reply', 'cold', 'message')))))
    assert (out.tried, out.skipped) == (0, ['a file that cannot be read: kitchen.dish'])


def doubling(text, after=''):
    """The work doubles with each x of a run, as some patterns make it."""
    for _ in range(2 ** max(map(len, re.findall(after + '(x+)', text)), default=0)):
        pass


SLOW = {'exponential': doubling, 'quadratic': re.compile(r'\d+ leeks').search, 'linear': re.compile(r'(?<!\d)\d+ leeks').search}


def slow(look, *fixtures, seconds=60, settings=None):
    out = damage.Outcome()
    damage.slow(kitchen(look, settings or {}, *fixtures), out, seconds)
    return out


def patterned(kind, names=('**',), field='text'):
    def look(s, i):
        return [Finding('kitchen.dish', p.name, 'found') for p in i.parts if matches(p.name, names) and SLOW[kind](getattr(p, field) or '')]
    return look


@pytest.mark.parametrize('kind, words', [('exponential', "is slow: a text with 48 times 'x'"), ('quadratic', "is slow: a text with 12000 times '0'"), ('linear', None)])
def test_a_text_that_stalls_a_check(kind, words):
    before, out = signal.getsignal(signal.SIGALRM), slow(patterned(kind))
    assert len(out.problems) == (words is not None) and all(words in x for x in out.problems) and (out.left == 0) == (words is None) and (out.cut, out.skipped) == ('', [])
    assert signal.getsignal(signal.SIGALRM) is before and signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    assert all(re.search(r" after '(?:|soup|soup,|soup, |soup, cold|leeks|soup, hot)' (?:takes more than 0\.25|adds 0\.\d\d) s", x) for x in out.problems)


OTHER = change(('menu.txt', 'soup'))


@pytest.mark.parametrize('look, fixtures', [
    (patterned('exponential', ['*.md']), [(False, OTHER), (True, change(('menu.md', 'soup')))]),         # the same text, first in a file that is not read
    (patterned('exponential', ['b.md']), [(True, change(('a.md', 'soup'), ('b.md', 'soup')))]),          # the second part
    (lambda s, i: i.parts[-1].name == 'b.md' and patterned('exponential', ['a.md'])(s, i), [(True, change(('a.md', 'soup'), ('b.md', 'leeks')))]),     # with the parts after it
    (patterned('exponential', field='before'), [(True, change(Part('a.md', '', before='soup')))]),       # what the change takes away
    (patterned('exponential'), [(False, change(('a.md', '')))]),                                         # a file with nothing in it
    (lambda s, i: doubling(i.parts[0].text, 'served ') or [], [(True, OTHER), (False, change(('a.md', 'the soup is served warm')))]),    # in the middle
    (lambda s, i: i.parts[0].text.endswith('warm.') and patterned('exponential')(s, i), [(True, change(('a.md', 'soup, warm.')))]),     # with what follows
])
def test_every_text_is_tried_at_every_place(look, fixtures):
    assert ' 48 times ' in ''.join(slow(look, *fixtures).problems)


def test_the_settings_of_a_fixture_hold_for_its_text():
    def look(s, i):
        return patterned('exponential' if s['words'] else 'linear')(s, i)
    assert slow(look, (True, MENU), (False, MENU, {'words': ['x']}), settings={'words': []}).problems


def test_a_long_text_is_tried_too():
    long = change(('menu.md', 'soup, ' * 800))
    out = slow(patterned('exponential'), (True, long), seconds=5)
    assert out.problems and out.texts > 25_000


def working(seconds):
    """A check that computes for so long, whatever the computer does beside it."""
    def look(s, i):
        until = time.process_time() + seconds(len(i.parts[0].text))
        while time.process_time() < until:
            pass
        return []
    return look


ONE = (True, change(('menu.md', '')))


@pytest.mark.parametrize('seconds, problems', [
    (lambda n: n * 2e-6, 0),                                    # as long as the text: 24 ms for 12,000 signs
    (lambda n: 0.06 * (n > 2_000), 0),                          # a single step
    (lambda n: min(n, 12_000) ** 2 * 1e-10, 0),                 # growth that ends before it matters
    (lambda n: 0.02, 0),                                        # the same for each text
    (lambda n: 0.02 + n * n * 1e-9, 1),                         # the square, hidden under what each text needs
])
def test_growth_is_told_from_length(seconds, problems):
    out = slow(working(seconds), ONE, seconds=2)
    assert len(out.problems) == problems and all(' 12000 times ' in x and ' adds 0.1' in x for x in out.problems)


def test_a_long_run_can_stall_a_check_that_a_short_one_does_not():
    assert ' 3000 times ' in ''.join(x for x in slow(working(lambda n: 9 * (n > 2_000)), ONE).problems if x.endswith('takes more than 0.25 s'))


def test_what_happens_only_once_is_no_fault():
    first = iter([9])
    assert slow(lambda s, i: working(lambda n: next(first, 0))(s, i), ONE).problems == []


def test_a_check_that_waits_for_its_turn_is_not_slow():
    out = slow(lambda s, i: time.sleep(0.3) or [], ONE, seconds=0.1)
    assert (out.problems, out.tried) == ([], 1)


def test_no_rubbish_is_collected_while_a_check_is_timed():
    seen = set()
    slow(lambda s, i: seen.add(gc.isenabled()) or [], ONE)
    assert seen == {False} and gc.isenabled()


def test_every_place_is_another_one():
    text = 'ab 12, x'
    assert damage._places(text) == [0, 2, 3, 5, 6, 7, 8] and damage._places('') == [0]
    pack = kitchen(patterned('linear'), {}, (True, change(('a.md', text), Part('b.md', 'x', before='y'))), (False, FINE))
    (total, give), = damage._texts(pack).values()
    assert total == len(damage.SIGNS) * (7 + 2 + 2 + 5) + 7 + 5 == len({(id(i), *rest) for _, i, *rest in map(give, range(total))})


@pytest.mark.parametrize('pattern, text', [(r'[A-Z]+-\d+', 'MENU-12'), (r'\{\{.*?\}\}', 'Dear {{name}}'), (r'\.\.\.+$', 'soup... cold'), (r'[а-я]+!', 'щи!')])
def test_the_signs_of_the_text_itself_are_tried(pattern, text):
    pattern = re.compile(pattern, re.S)
    assert slow(lambda s, i: pattern.findall(i.parts[0].text) and [], (True, change(('menu.md', text)))).problems


def test_the_signs_of_a_text_are_those_that_are_no_usual_ones():
    usual = len(damage.SIGNS)
    assert damage._signs('soup')[:usual] == damage.SIGNS and [damage._signs(x)[usual:] for x in ('Soup 1', '{a}, {b}', 'щи, борщ')] == [(), ('{', '}', ','), (',', 'щ')]


def test_a_fixture_that_the_pack_refuses_is_no_text():
    def checks(s):
        raise ValueError('closed')
    out = damage.Outcome()
    damage.slow(Pack('kitchen', (1, 0), checks, {}, [Fixture('kitchen.dish', True, MENU)]), out, 1)
    assert (out.texts, out.skipped) == (0, ['a slow text: kitchen.dish'])


@pytest.mark.parametrize('kind, problems', [('quadratic', 1), ('linear', 0)])
def test_a_check_that_remembers_a_text_is_timed_all_the_same(kind, problems):
    remembered = functools.lru_cache(maxsize=64)(lambda text: SLOW[kind](text) and None)
    assert len(slow(lambda s, i: remembered(i.parts[0].text) or [], ONE).problems) == problems


@pytest.mark.parametrize('error', [Exception, BaseException])
def test_a_check_that_goes_on_whatever_it_catches_is_stopped(error):
    def look(s, i):
        for _ in range(4 * (len(i.parts[0].text) > 40)):
            try:
                working(lambda n: 9)(s, i)
            except error:
                pass
        return []
    start = time.monotonic()
    assert 'takes more than 0.25 s' in ''.join(slow(look, ONE).problems) and time.monotonic() - start < 8


def test_a_check_that_only_waits_is_stopped_too(monkeypatch):
    monkeypatch.setattr(damage, 'WAIT', 0.5)
    assert 'takes more than 0.25 s' in ''.join(slow(lambda s, i: time.sleep(60 * (len(i.parts[0].text) > 40)) or [], ONE).problems)


def test_what_the_time_does_not_suffice_for_is_counted():
    none, all_ = slow(patterned('linear'), seconds=1e-9), slow(patterned('linear'))
    assert (none.tried, none.left, none.cut, none.skipped) == (0, none.texts, 'the time was too short', [])
    assert (all_.tried, all_.left, all_.cut) == (all_.texts, 0, '') and all_.texts > 50


def test_each_check_gets_its_share_of_the_time(monkeypatch):
    """By a clock that only the checks move, so that a busy computer changes nothing."""
    needs, spent = {'slow': 0.02, 'quick': 0.001}, Counter()
    monkeypatch.setattr(damage, 'time', SimpleNamespace(**dict.fromkeys(('monotonic', 'process_time'), spent.total)))

    def checks(s):
        return [Check('kitchen.' + x, lambda i, x=x: spent.update({x: needs[x]}) or [], CHANGE) for x in needs]
    out = damage.Outcome()
    damage.slow(Pack('kitchen', (1, 0), checks, {}, [Fixture('kitchen.' + x, True, MENU) for x in needs]), out, 0.4)
    assert out.left == out.texts - out.tried > 0 and not out.cut and spent == {x: pytest.approx(0.2, abs=0.05) for x in needs}


@pytest.mark.parametrize('total', [1, 2, 18, 36, 1000, 4711])
def test_the_order_takes_each_text_once_and_is_always_the_same(total):
    order = list(damage._spread(total))
    assert sorted(order) == list(range(total)) and order == list(damage._spread(total))
    assert total < 1000 or len({k * 10 // total for k in order[:20]}) == 10


def test_without_a_way_to_stop_a_check_no_slow_text_is_tried():
    out = damage.Outcome()
    thread = threading.Thread(target=damage.slow, args=(kitchen(patterned('linear'), {}), out, 60))
    thread.start()
    thread.join()
    assert (out.cut, out.tried) == ('nothing here can stop a check that hangs', 0)


# A run names the files that nobody could read. These checks sweep over all files and leave it at that.
SWEEPS = {'disclosure': ['disclosure.terms'], 'licences': ['licences.imports', 'licences.notices']}


@pytest.mark.parametrize('name', PACKS)
def test_the_packs_here(name):
    """The slow texts take too long for a test. `verify test --damaged` tries them."""
    pack, out = ext.find(name, os.path.join(ROOT, 'packs', name, 'agent_verifier_' + name.replace('-', '_'))), damage.Outcome()
    damage.misnamed(pack, out)
    damage.unread(pack, out)
    assert out.problems == [] and [x.split()[0] for x in out.hints] == SWEEPS.get(name, [])
    assert out.tried or name in ('git-safety', 'readings', 'test-reports')      # which look at no file


COOK = """
from agent_verifier import Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import matches


def checks(s):
    def dish(i):
        if LOUD and not any(matches(p.name, s['files']) for p in i.parts if p.text):
            raise LookupError('no file is named so')
        return [Finding('NAME.dish', p.name, 'cold') for p in i.parts if matches(p.name, s['files']) and 'cold' in p.text]
    return [Check('NAME.dish', dish, frozenset({'change'}))]


def menu(text):
    return Input('change', (Part('menu.md', text),), tree=frozenset({'menu.md'}))


pack = Pack('NAME', (1, 0), checks, {'files': ['menu.md']}, FIXTURES)
"""
GOOD, HOLLOW = "[Fixture('NAME.dish', True, menu('cold')), Fixture('NAME.dish', False, menu('hot'))]", "[Fixture('NAME.dish', False, Input('change'))]"


@pytest.fixture
def run(tmp_path, capsys):
    def go(*args, **packs):
        for name, (is_loud, fixtures) in packs.items():
            (tmp_path / name).mkdir(exist_ok=True)
            (tmp_path / name / '__init__.py').write_text(COOK.replace('FIXTURES', fixtures).replace('LOUD', str(is_loud)).replace('NAME', name))
        (tmp_path / 'verifier.toml').write_text(''.join('[pack.%s]\npath = "%s"\n' % (x, x) for x in packs) + '[suite.dinner]\nall = %s\n' % list(packs))
        code = cli.main(['--root', str(tmp_path), 'test', *args])
        return code, capsys.readouterr().out.splitlines()
    return go


def test_the_command_counts_the_problems_of_all_packs(run):
    packs = {'attic': (False, GOOD), 'cellar': (True, GOOD)}
    code, lines = run(**packs)
    assert (code, len(lines)) == (0, 1)                 # nothing is tried that nobody asked for
    code, lines = run('--damaged', **packs)
    assert code == output.FAILED and lines[0] == 'fixtures: 2 pack(s), 4 fixture(s), 0 problem(s)' and lines[-1].endswith('case(s), 1 problem(s), 1 to look at')
    assert lines[1].startswith('attic.dish says nothing when the setting files names') and lines[2].startswith('to look at: attic.dish says nothing')
    assert run('--damaged', cellar=(True, GOOD))[0] == output.PASSED


def test_the_command_does_not_pass_what_was_not_tried(run, monkeypatch):
    code, lines = run('--damaged', cellar=(True, GOOD), attic=(True, GOOD.replace('cold', 'hot')))
    assert code == output.FAILED                        # a fixture that is wrong, whatever the damaged ones say
    code, lines = run('--damaged', '--seconds', '1e-9', cellar=(True, GOOD))
    assert code == output.UNCHECKED and 'because the time was too short' in lines[-3] and re.search(r'cellar: (\d+) of \1 slow texts were not tried: .* after 1e-09 seconds$', lines[-2])
    monkeypatch.delattr(signal, 'setitimer')
    code, lines = run('--damaged', cellar=(True, GOOD))
    assert code == output.UNCHECKED and 'because nothing here can stop a check that hangs' in lines[-2]


def test_the_command_names_the_checks_that_no_fixture_leads_anywhere(run):
    code, lines = run('--damaged', attic=(True, HOLLOW), cellar=(True, GOOD))
    assert code == output.FAILED and sum(x.startswith('not tried, as no fixture leads there or the pack makes no such check then: ') and x.endswith(': attic.dish') for x in lines) == 3


def test_the_time_for_a_pack_is_twenty_seconds_unless_somebody_says_so():
    assert cli._parser().parse_args(['test', '--damaged']).seconds == 20
