"""What an answer costs the agent that reads it. A length in characters needs no model and no network, so each change can
be held to it. docs/COST.md says why it matters and what to do when a number here no longer fits."""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time

import pytest

from agent_verifier import ASK, ENFORCE, SHADOW, WARN, Finding, Report, cli
from agent_verifier.output import as_json, as_text, for_agent

SOURCE = os.path.dirname(os.path.dirname(cli.__file__))
HARNESS = 10_000                # characters after which at least one harness cuts off what a hook says
ONE = Finding('shop.dates', 'notes/monday.md', 'the order has no date', 'add the day it ships', 12, ENFORCE)
LONG = 'x' * 500                # more than a short text shows of one name or message


def many(count, rules=1, text='', level=ENFORCE):
    return [Finding('shop.rule-%d%s' % (r, text), 'notes/%d.md%s' % (n, text), 'the order has no date' + text,
                    'add the day it ships' + text * (r + 1), n, level) for r in range(rules) for n in range(count)]


def crowded(filler):
    """Long lines of every sort. The last line that gets room may go far beyond it, and `filler` moves where that happens."""
    odd = '@' + LONG                                    # a name that begins with a sign gets quotes too
    findings = [Finding('%d%s' % (n, LONG), odd, LONG, '%d%s' % (n, LONG), 1_000, (ENFORCE, ASK, WARN)[n % 3]) for n in range(30)]
    errors = [('shop.x', 'e' * filler)] + [('@%d%s' % (n, LONG), LONG) for n in range(11) for _ in range(2)]
    return as_text(Report([*findings, Finding('shop.x', 'f', 'odd', level=SHADOW)], errors, 4, 9_999, 9_999),
                   ['@%d.%d%s' % (n, n % 50, LONG) for n in range(100)])


ANSWERS = {
    'all is well': as_text(Report(ran=4)),
    'one finding': as_text(Report([ONE], ran=4)),
    'one finding, as JSON': as_json(Report([ONE], ran=4)),
    'one finding, for the agent whose step it is': for_agent(Report([ONE], ran=4)),
    '10 findings of one rule': as_text(Report(many(10), ran=4)),
    '1,000 findings of one rule': as_text(Report(many(1_000), ran=4)),
    '1,000 findings, for the agent whose step it is': for_agent(Report(many(1_000), ran=4)),
    'a check that breaks on 1,000 files': as_text(Report([], [('shop.dates', 'no table in %d.md' % n) for n in range(1_000)], 4)),
    '1,000 pictures and one odd text': as_text(Report(ran=4), ['img/%d.png' % n for n in range(1_000)] + ['src/odd.py']),
    '300 rules with a fix each, and 10 files unread': as_text(
        Report(many(1, 300, 'x' * 60), ran=4), ['%d%s' % (n, LONG) for n in range(10)]),
    'too much of everything': as_text(
        Report(many(50, 50, LONG), [('shop.%d%s' % (n, LONG), LONG) for n in range(100)], 4),
        ['%d.%d%s' % (n, n % 100, LONG) for n in range(1_000)]),
    'the longest that a search found': max((crowded(n) for n in range(1, 204, 2)), key=len),
}
# The length of each. A test fails when an answer grows, and also when it shrinks, so that what was won is kept.
COST = {
    'all is well': 40,
    'one finding': 134,
    'one finding, as JSON': 232,
    'one finding, for the agent whose step it is': 93,
    '10 findings of one rule': 672,
    '1,000 findings of one rule': 770,
    '1,000 findings, for the agent whose step it is': 702,
    'a check that breaks on 1,000 files': 131,
    '1,000 pictures and one odd text': 182,
    '300 rules with a fix each, and 10 files unread': 8_671,
    'too much of everything': 8_580,
    'the longest that a search found': 9_423,
}


def test_no_answer_costs_more_than_is_recorded():
    now = {name: len(answer) for name, answer in ANSWERS.items()}
    assert now == COST, 'an answer changed its length. If it grew, make it shorter, or say in the pull request what the ' \
        'agent gets for it. Then record the new length in COST'
    assert max(now.values()) < HARNESS
    assert ': enforce: ' in ANSWERS['too much of everything']     # the gravest finding is shown, whatever else there is


def test_what_is_left_out_is_counted():
    pick = random.Random(7)
    for _ in range(300):
        findings = [Finding('shop.%d' % pick.randrange(9), 'f%d' % n, '%dy' % n * pick.randrange(1, 99), 'fix %d' % pick.randrange(3),
                            level=pick.choice([WARN, ENFORCE])) for n in range(pick.randrange(90))]
        errors = [('shop.%d' % pick.randrange(30), 'e%d' % n * pick.randrange(1, 99)) for n in range(pick.randrange(60))]
        unread = ['u%d.%d' % (n, pick.randrange(30)) + 'z' * pick.choice([0, 0, 300]) for n in range(pick.randrange(60))]
        report = Report(findings, errors, 1)
        text, full, data = as_text(report, unread), as_text(report, unread, full=True), json.loads(as_json(report, unread))
        shown = text.split('\n')
        assert len(text) < HARNESS and shown[-1] == full.split('\n')[-1]
        assert all(x in full for x in [f.why for f in findings] + [e for _, e in errors] + unread)
        assert [len(data[x]) for x in ('findings', 'errors', 'unread')] == [len(findings), len(errors), len(unread)]
        more = re.search(r'^and (\d+) more \((.*?)\)', text, re.M)
        for level, number in (('warn', WARN), ('enforce', ENFORCE)):
            left = re.search(r'(\d+) %s' % level, more[2]) if more else None
            assert sum(f.level == number for f in findings) == text.count(': %s: ' % level) + int(left[1] if left else 0)
        assert len(findings) == len(re.findall(': (?:warn|enforce): ', text)) + int(more[1] if more else 0)
        if any(f.level == ENFORCE for f in findings):       # the gravest are never the ones left out first
            assert ': enforce: ' in text
        others = re.search(r'^and (\d+) other check', text, re.M)
        assert len({name for name, _ in errors}) == text.count(' could not finish: e') + int(others[1] if others else 0)
        assert not unread or shown[-1].endswith(', %d not checked' % len(unread))


def test_the_words_of_a_short_text():
    folder = 'folder/' * 60
    report = Report([Finding('shop.x', x, 'odd', fix, level=WARN) for x, fix in ((folder + 'one.md', ''), ('f', 'mend'), ('g', 'mend'))],
                    ran=1, skipped=2, other=3)
    assert as_text(report).split('\n') == [
        folder[:100] + '...' + (folder + 'one.md')[-100:] + ': warn: odd [shop.x]', 'f: warn: odd [shop.x]', 'g: warn: odd [shop.x]',
        '    fix for these 2: mend', 'pass: checks ran 1 time(s), 3 finding(s), 2 skipped by a guard or a gate, 3 for another kind of input']
    wide = as_text(Report([Finding('shop.x', 'f', '\u6642' * 200, level=WARN)] * 90), encoding='cp1252')
    assert len(wide) < HARNESS and '\\u6642' in wide
    signs = '\U0001f600' * 200                           # each counts as two in a harness that is written in JavaScript
    text = for_agent(Report([Finding('shop.%d' % n, signs, signs, level=WARN) for n in range(90)]))
    assert 7_000 < len(text.encode('utf-16-le')) // 2 < HARNESS
    assert text.split('\n')[0] == '"%s": warn: %s [shop.0]' % ((signs[:50] + '...' + signs[:50],) * 2)


def test_a_very_long_word_costs_no_time():
    start = time.process_time()
    text = for_agent(Report([Finding('shop.x', 'f', 'begin' + '\0' * 30_000_000 + 'end', level=WARN)]))
    assert time.process_time() - start < 1 and len(text) < 300 and 'begin' in text and 'end [shop.x]' in text


PACK = '''
from agent_verifier import Check, Finding, Pack
def words(i):
    if 'boom' in i.parts[0].text:
        raise ValueError('no table')
    return {Finding('kitchen.words', p.name, 'the soup has ' + w, 'take it out') for p in i.parts for w in set(p.text.split())}
pack = Pack('kitchen', (1, 0), lambda s: [Check('kitchen.words', words, frozenset({'message'}))])
'''
CONFIG = '[pack.kitchen]\npath = "kitchen.py"\n[suite.reply]\nall = ["kitchen"]\n[suite.change]\nall = ["kitchen"]\n' \
    '[suite.skipped]\nall = [{ when = { event = "reply" }, run = "kitchen" }]\n'


@pytest.fixture
def home(tmp_path):
    (tmp_path / 'kitchen.py').write_text(PACK)
    (tmp_path / 'verifier.toml').write_text(CONFIG)
    return tmp_path


@pytest.mark.parametrize('event, text, code, said', [
    ('reply', '.', 0, 'the soup has .'),                    # a warning does not fail the run, and is still told
    ('reply', 'boom', 3, 'could not finish'),
    ('skipped', 'salt', 0, 'checks ran 0'),                 # nobody looked, so there is something to tell
    ('reply', ' ', 4, 'nothing was checked'),
    ('nowhere', 'salt', 4, 'nothing was checked'),
])
def test_quiet_hides_only_that_all_is_well(home, capsys, event, text, code, said):
    (home / 'draft').write_text(text)
    assert cli.main(['--root', str(home), 'run', event, '--quiet', '--message', str(home / 'draft')]) == code
    assert said in capsys.readouterr().out


def test_an_agent_pays_nothing_while_all_is_well(home, capsys):
    (home / 'kitchen.py').write_text(PACK.replace('set(p.text.split())', '()'))
    (home / 'draft').write_text('salt')
    assert cli.main(['--root', str(home), 'run', 'reply', '--quiet', '--message', str(home / 'draft')]) == 0
    assert capsys.readouterr().out == ''


def test_quiet_leaves_out_what_is_in_shadow_too(home, capsys):
    (home / 'verifier.toml').write_text(CONFIG.replace('["kitchen"]', '[{ run = "kitchen", at = "shadow" }]'))
    (home / 'draft').write_text('salt')
    ask = ['--root', str(home), 'run', 'reply', '--message', str(home / 'draft')]
    assert cli.main(ask) == 0 and capsys.readouterr().out.endswith('0 finding(s), 1 in shadow\n')
    assert cli.main([*ask, '--quiet']) == 0 and capsys.readouterr().out == ''


def test_the_same_input_gives_the_same_bytes(home, tmp_path_factory):
    """Whatever the folder, the process and the time. A text that differs each time cannot be cached or left out as known."""
    other = tmp_path_factory.mktemp('elsewhere') / 'copy'
    shutil.copytree(home, other)
    for more in ([], ['--full'], ['--format', 'json']):
        got = {subprocess.run([sys.executable, '-m', 'agent_verifier', '--root', str(root), 'run', 'reply', '--message', '-', *more],
                              input='salt basil dill thyme mint', env={**os.environ, 'PYTHONHASHSEED': seed, 'PYTHONPATH': SOURCE}, text=True,
                              capture_output=True).stdout for root, seed in ((home, '1'), (other, '2'))}
        assert len(got) == 1 and 'basil' in got.pop()
    show = "from agent_verifier import Report; from agent_verifier.output import as_text; print(as_text(Report([], " \
        "[('shop.%d' % n, 'e') for n in range(6)]), ['%d.%s' % (n, 'abcde'[n % 5]) for n in range(15)] + ['odd.py']))"
    got = {subprocess.run([sys.executable, '-c', show], env={**os.environ, 'PYTHONHASHSEED': seed, 'PYTHONPATH': SOURCE}, text=True,
                          capture_output=True).stdout for seed in '1234'}
    assert len(got) == 1 and '): 16\n    odd.py\n    3 *.a, such as 0.a\n' in got.pop()     # the rarest first
