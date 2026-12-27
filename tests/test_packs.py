"""Every pack of this repository: its fixtures, its metadata, and this repository's own configuration."""
import base64
import gzip
import html
import io
import json
import os
import quopri
import random
import re
import shutil
import string
import subprocess
import sys
import textwrap
import time
import tomllib
import unicodedata
import urllib.parse
import zlib
from dataclasses import replace

import pytest

from agent_verifier import ENFORCE, WARN, Finding, Input, Part, Report, ToolCall, all_, cli, compile_plan, compose, config, ext, fixtures, output, protocol
from agent_verifier.edge import repository
from agent_verifier.match import matches
from agent_verifier.model import Before

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def folder(name):
    return os.path.join(ROOT, 'packs', name, 'agent_verifier_' + name.replace('-', '_'))


# git leaves a folder behind that still holds __pycache__, so only one with a module counts
PACKS = sorted(x for x in os.listdir(os.path.join(ROOT, 'packs')) if os.path.isfile(os.path.join(folder(x), '__init__.py')))


@pytest.fixture(autouse=True)
def no_terms(monkeypatch):
    """The terms of whoever runs the tests would be looked for in the fixtures too."""
    monkeypatch.delenv('AGENT_VERIFIER_DISCLOSURE', raising=False)


@pytest.mark.parametrize('name', PACKS)
def test_fixtures(name):
    pack = ext.find(name, folder(name))
    assert fixtures.problems(pack) == []
    for f in pack.fixtures:                             # an agent pays for each word, and the text cuts what is longer
        check = next(c for c in ext.checks_of(pack, f.settings) if c.name == f.check)
        assert [x for x in compile_plan(check)(f.input).findings if max(len(x.why), len(x.fix)) > output.LONGEST] == []


OLD = {                                                 # the checks with findings that `only = "new"` can leave out, as docs/PACKS.md has them
    'guidance': ['prose', 'references'], 'licences': ['dependencies', 'imports', 'notices', 'versions'], 'records': ['numbering', 'totals']}


@pytest.mark.parametrize('name', PACKS)
def test_a_finding_that_can_be_old_is_the_same_whatever_a_file_was_before(name):
    pack, marked = ext.find(name, folder(name)), set()
    for f in (f for f in pack.fixtures if f.input.surface == 'change'):
        for look in (compile_plan(c) for c in ext.checks_of(pack, f.settings) if 'change' in c.reads):
            found = [(x, x.about) for x in look(f.input).findings if x.about]
            marked |= {x.rule for x, _ in found}
            for was in (lambda p: None, lambda p: '', lambda p: p.text, lambda p: p.text + '\nSoup and bread are on the menu.\n'):
                then = look(replace(f.input, parts=tuple(replace(p, before=was(p)) for p in f.input.parts)))
                assert [(x, x.about) for x in then.findings if x.about] == found
    assert marked == {name + '.' + x for x in OLD.get(name, [])}


WATER, WORDY = 'Water the tall tomatoes in the morning before the sun reaches them.\n\n', ' '.join(x + y for x in 'BCDFGHJ' for y in 'aeiouy')
GPL, TAGGED = '# GNU General Public ' + 'License\n', '# SPDX-License-' + 'Identifier: %s\n'
COPIES, ENTRIES, LEEK = {'copies': [['oven.sh', 'guide.md']]}, {'series': [r'^## No\. (\d+)']}, {'packages': {'leek': 'MIT', 'pepper': {'licence': 'GPL-3.0-only', 'version': '1'}}}
READ, UV = {**LEEK, 'versions': True}, '[[package]]\nname = "pepper"\nversion = "%s"\nsource = { registry = "https://pypi.org/simple" }\n'


@pytest.mark.parametrize(('name', 'settings', 'before', 'after', 'found', 'known'), [
    # what is told of one line and one text can be old: it moves with its line, and the next one is new
    ('guidance', {}, {'AGENTS.md': '[x](a.md)'}, {'AGENTS.md': '\n[x](a.md)\n[x](a.md)\n[y](b.md)'}, ['references'] * 2, 1), ('guidance', {}, {'AGENTS.md': 'See [x](a.md)'}, {'AGENTS.md': 'Read [x](a.md)'}, ['references'], 0),
    ('guidance', {}, {'AGENTS.md': WORDY + '\nby hand.'}, {'AGENTS.md': 'Now.\n\n' + WORDY + '\nby hand.'}, [], 1), ('guidance', {}, {'AGENTS.md': WORDY + '\nby hand.'}, {'AGENTS.md': WORDY + '\nby hose.'}, ['losses', 'prose'], 0),
    ('records', {}, {'a.md': '7 checks: 5 pass, 1 fail'}, {'a.md': 'Now\n7 checks: 5 pass, 1 fail\n9 checks: 5 pass, 1 fail'}, ['totals'], 1),
    ('records', ENTRIES, {'a.md': '## No. 1\n## No. 3'}, {'a.md': '## No. 1\n\n## No. 3\n## No. 5'}, ['numbering'], 1), ('records', ENTRIES, {'a.md': '## No. 1\n## No. 3'}, {'a.md': '## No. 3'}, ['numbering'], 0),
    ('licences', LEEK, {'oven.py': 'import soup'}, {'oven.py': '\nimport soup\nimport salt'}, ['imports'], 1), ('licences', LEEK, {'oven.py': 'import soup'}, {'oven.py': 'import soup\nimport soup.bowl'}, [], 1),
    ('licences', LEEK, {'requirements.txt': 'soup'}, {'requirements.txt': 'soup\nsalt'}, ['dependencies'], 1),
    ('licences', LEEK, {'oven.py': TAGGED % 'GPL-3.0-only'}, {'oven.py': TAGGED % 'GPL-3.0-only' + TAGGED % 'GPL-2.0-only'}, ['notices'], 1),
    ('licences', READ, {'requirements.txt': 'leek==1'}, {'requirements.txt': '\nleek==1'}, [], 1), ('licences', READ, {'requirements.txt': 'leek==1'}, {'requirements.txt': 'leek==2'}, ['versions'], 0),
    ('licences', READ, {'requirements.txt': 'leek'}, {'requirements.txt': '\nleek'}, [], 1), ('licences', READ, {'uv.lock': UV % '1'}, {'uv.lock': UV % '2'}, ['versions'], 1),
    # whoever could not look says so again, though it was the same before
    ('guidance', {}, {'AGENTS.md': None}, {'oven.sh': 'x'}, ['losses', 'references'], 0), ('records', COPIES, {'oven.sh': 'x', 'guide.md': None}, {'oven.sh': 'y'}, ['copies'], 0),
    ('licences', LEEK, {'requirements.txt': '-r more.in', 'more.in': 'leek'}, {'requirements.txt': '-r more.in\n', 'more.in': 'leek\nsoup'}, ['dependencies'], 0),
    ('licences', LEEK, {'pyproject.toml': '['}, {'pyproject.toml': '[ '}, ['dependencies'], 0), ('licences', READ, {'uv.lock': '['}, {'oven.py': ''}, ['versions'], 0),
    ('licences', LEEK, {'oven.py': TAGGED % 'MIT OR'}, {'oven.py': TAGGED % 'MIT OR' + 'x = 1'}, ['notices'], 0),
    # what names one of several, or tells of a whole file or of two, could hide the next one
    ('guidance', {}, {'AGENTS.md': WATER * 2}, {'AGENTS.md': WATER * 2 + 'Now.'}, ['prose'], 0), ('records', COPIES, {'oven.sh': 'x', 'guide.md': 'z'}, {'oven.sh': 'y'}, ['copies'], 0),
    ('licences', LEEK, {'oven.py': GPL}, {'oven.py': GPL + 'x = 1\n' + GPL}, ['notices'], 0),
    ('plans', {'files': ['plan.json']}, {'plan.json': '{"packages": [{"id": "A"}, {"id": "A"}, {"id": "B", "needs": ["A"]}], "standing": {"G1": "x"}, "goals": {"G1": "x"}}'}, {'oven.sh': 'x'}, ['needs'], 0)])
def test_no_new_fault_hides_behind_an_old_one(name, settings, before, after, found, known):
    """A None is a file that is no text."""
    def files(texts, was):
        return tuple(Part(x, text, before=was.get(x)) for x, text in texts.items() if text is not None), tuple(x for x, text in texts.items() if text is None)
    pack, tree, (parts, unread), (still, still_unread) = ext.find(name, folder(name)), frozenset({**before, **after}), files(after, before), files({x: t for x, t in before.items() if x not in after}, before)
    was = Before(Input('change', (), tree=frozenset(before), still=still, still_unread=still_unread), {p.name: p for p in files(before, before)[0]}, frozenset(before), frozenset(after))
    suite = all_(*ext.checks_of(pack, {**pack.settings, **settings}))
    report = compile_plan(compose.new(suite))(Input('change', parts, tree=tree, unread=unread, still=still, still_unread=still_unread, was=was))
    assert not report.errors and [f.rule for f in report.findings] == [name + '.' + x for x in found] and len(report.known) == known


def test_a_name_that_holds_a_term_in_another_encoding_is_not_printed():
    name, terms = '\xd1\xee\xeb\xfc.md', {'terms': ['\u0421\u043e\u043b\u044c'], 'required': False}         # as cp1251 has it
    given = Input('commits', (Part(name, '', 'file', None, 'c1'),), to='x')
    for show in (False, True):
        [f] = output.without_hidden(compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {**terms, 'show': show})))(given))[0].findings
        assert ('in the name' in f.why, name in str(f), f.line) == (True, show, 0)
    [found] = compile_plan(ext.checks_of(ext.find('disclosure', folder('disclosure')), terms)[0])(Input('change', (Part(r'\xd1\xee\xeb\xfc.md', 'Rice\n'),))).findings
    assert 'in the name' in found.why and 'xd1' not in found.where                     # as a change has it


def test_no_other_check_names_a_branch_with_a_term_in_another_encoding():
    name = '\u0421\u043e\u043b\u044c'.encode('cp1251').decode('latin-1')
    for show in (False, True):
        checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['\u0421\u043e\u043b\u044c'], 'required': False, 'show': show})
        [found] = compile_plan(all_(*checks))(Input('commits', (Part('branch', name, 'branch'),), to='x')).findings
        assert ('in the name' in found.why, found.hides) == (True, '' if show else name)
        [said] = checks[0].hide(['refs/heads/%s is behind' % name])
        assert (name in said, 'is behind' in said) == (show, True)


def test_a_commit_whose_message_nobody_could_read_is_named():
    name = 'commit 1a2b3c4d5'
    given = Input('commits', (Part(name, 'Blue Heron, soup', 'commit', commit='c1'), Part(name, 'encoding Blue Heron', 'header', commit='c1')), to='x', unread=(name,))
    report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))(given)
    assert len(report.findings) == 3 and all(f.where == name for f in output.without_hidden(report)[0].findings)


def test_the_name_of_a_file_is_hidden_where_a_place_may_hold_it():
    """The name also stands in what was not read."""
    name, terms = '\xd1\xee\xeb\xfc.md', ['\u0421\u043e\u043b\u044c', 'private:kitchen/recipes']
    for seen in ([], [name]):
        report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': terms, 'required': False, 'seen': seen})))(
            Input('commits', (Part(name, '', 'file', None, 'c1'),), to='https://git.example/kitchen/recipes', unread=(name,)))
        shown, unread = output.without_hidden(report, (name,))
        assert {f.level for f in shown.findings} <= {WARN} and name not in str(shown.findings) + str(unread)


SAID = [('\u8ba1\u5212', 'gbk'), ('\u4e2d\u56fd', 'gb18030'), ('\u516c\u8def', 'gbk'), ('\u98df\u9e7d', 'big5'), ('\u4e2d\u6751', 'euc-jp'), ('\u30b9\u30fc\u30d7', 'euc-jp'), ('\u30b9\u30fc\u30d7', 'shift-jis'), ('\ud55c\uad6d', 'euc-kr'),
        ('\ucc45\uc0c1', 'cp949'), ('\ucc45\uc0c1', 'johab'), ('\u041f\u0451\u0442\u0440', 'cp1251'), ('\u0421\u043e\u043b\u044c', 'cp866'), ('\u0421\u043e\u043b\u044c', 'koi8-r'), ('\u0421\u043e\u043b\u044c', 'iso8859-5'), ('\u0421\u043e\u043b\u044c', 'mac-cyrillic'),
        ('\u041c\u0435\u043d\u0456', 'koi8-u'), ('\u0395\u03af\u03bd\u03b1\u03b9', 'cp737'), ('\u0e2a\u0e21\u0e38\u0e14', 'cp874'), ('\u0e02\u0e49\u0e32\u0e27', 'cp874'), ('\u05de\u05dc\u05d7\u05d9\u05dd', 'cp862'), ('\u0628\u0635\u0644\u0627', 'cp1256'),
        ('\u98df\u54c1', 'gbk'), ('\u4ec0\u4e48', 'gbk'), ('Gr\xfcner Apfel', 'cp437'), ('Cr\xe8me', 'mac-roman'), ('\u0160unka', 'cp852'), ('\u0421\u0438\u043d\u044f\u044f \u0446\u0430\u043f\u043b\u044f', 'cp1251'), ('\u5c71\u7530 \u592a\u90ce', 'shift-jis')]


def _coded(text, code):
    """As git has a message that was written in this encoding: each byte that is no UTF-8 as a letter of Latin-1."""
    return text.encode(code).decode('utf-8', repository.LOOSE)


def _said(text, terms, kind='commit'):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': terms, 'required': False, 'seen': ['**']})
    return [(f.rule.split('.')[1], f.line) for f in compile_plan(all_(*checks))(Input('commits', (Part('soup', text, kind, commit='c1'),), to='x')).findings]


@pytest.mark.parametrize(('term', 'code'), SAID)
def test_a_term_is_found_in_an_encoding_that_nothing_names(term, code):
    near = '\u6751\u516c' if code in ('gbk', 'gb18030', 'big5', 'euc-jp', 'shift-jis') else '\u0e01' if code == 'cp874' else ''
    said = ['Fix the %s page', '%s', 'Add rice\n\n(%s)', near + '%s' + near]
    if ' ' in term:
        said += [x % term.replace(' ', y) for x in ('%s', 'x %s x') for y in ('-', '\n  ', '_', *('\u3000\u30fb' if near else '\xa0' * (code != 'cp1251') + '\xa0\u2013' * (code == 'cp1251')))]
    for text in said:
        for form in (str, str.lower, str.upper, str.capitalize) if len(term) == len(term.upper()) else (str,):
            for kind in ('commit', 'branch', 'person', 'header'):
                assert set(_said(_coded(text % form(term) if '%s' in text else form(text), code), [term], kind)) == {('terms', 3 if 'rice' in text else 1)}, (text, kind)
    assert _said(_coded('Fix the %s page' % term, code), ['Blue Heron']) == []


@pytest.mark.parametrize('text', [
    '\xe4\xf6\xfc\xdf \xe1\xe9\xed\xf3\xfa\xfc\xf1 \u011b\u0161\u010d\u0159\u017e\xfd\xe1\xed\xe9 \xe0\xe1\xe2\xe3\xe4\xe5', '\u201cSoup\u201d \u2192 5 \u20ac \xa9 \xae \xab\xa0Leek\xa0\xbb \U0001f600\U0001f389 \u250c\u2500\u2510 \xb7\xb7\xb7',
    '\u5c0f\u9ea6\u7c89\u306e\u30d1\u30f3\u3068\u5869', '\uc18c\uae08\uacfc \ucd94\uac00', '\u0424\u0430\u0441\u043e\u043b\u044c \u0438 \u0440\u0438\u0441', '\u0e19\u0e49\u0e33\u0e1b\u0e25\u0e32', '\u03a6\u03b1\u03ba\u03ad\u03c2'])
def test_a_message_in_utf_8_holds_no_term_in_another_encoding(text):
    assert _said(text, [term for term, _ in SAID]) == []


@pytest.mark.parametrize(('term', 'text'), [
    ('L\xf5ks', 'N\xfc\xfcd l\xe4ks see katki'), ('S\u0131ra', 'P\u0159idej pl\xe1tek s\xfdra'), ('Par\xe1', 'Remplac\xe9 par\xa0: la soupe'),              # one letter in the place of another one
    ('\u0e41\u0e1a\u0e19', 'C\u1ea3m \u01a1n m\u1eb9'), ('\u0e41\u0e1a\u0e01', 'Ch\xe0o b\u1ea1n'), ('\u0e41\u0e1a\u0e19', '\xab\xa0\u1eb9\xa0\xbb'), ('\u0445\u043e\u0434', '\u5ba4'),        # three bytes, which are one letter
    ('\u03bb\u03bf\u03c3', '\ub2e4\uace0 '), ('\u9f8d\u9f8d', '\u0444\u0444'), ('\u7ad9\u5458', '\u0561\u057e\u0531'),
    ('\u0144\u015e\u015f\u0144\u015e\u015f', '\u4e2d\u4e2d'), ('\u0445\u0431\u0439\u0443\u0411\u043e', '\u5869\u306e'), ('\u929d\u51cb\u8449', '\u4e2d' * 99)])
def test_a_word_in_utf_8_that_has_the_bytes_of_a_term(term, text):
    assert _said(text, [term]) == _said('Add %s, now' % text, [term]) == []


def test_a_term_that_is_utf_8_by_accident_in_another_encoding():
    """Such as these two signs in GBK. They are letters of two scripts, which stand side by side in no word."""
    terms, said = ['\u98df\u54c1'], '\u02b3\u01b7'
    assert said == _coded(terms[0], 'gbk')
    for text in (said, 'Add %s, now' % said, '(%s)' % said, *(_coded(x, 'gbk') for x in ('\u6309\u98df\u54c1', '\u98df\u54c1\u6309', '\u98df\u54c1\u5c55', '\u5c0f\u98df\u54c1'))):
        assert _said(text, terms) == [('terms', 1)], text
    for term in ('\u7ad9\u5458', '\u754e\u90a6\u554a'):              # the same, where no other letter stands beside it, or where nothing has a name in UTF-8
        assert _said('Add %s, now' % _coded(term, 'gbk'), [term]) == [('terms', 1)], term
    for text in ('\u4e2d' * 9 + said, said + '\u4e2d' * 9):               # so many letters are no accident
        assert _said(text, terms) == [] and _said(text[1:-1], terms) == _said(text[1:-1].replace(said, ''), terms), text
    assert _said(said, terms, 'file') == _said(said, terms, 'data') == []


def test_a_sign_of_one_byte_among_letters_of_utf_8():
    """Such as the one for times. The letters beside it are good UTF-8 all the same."""
    text, term = '\u5009\u5dfb\u52fa\u4f2d\u5872\u5ae1\u5ee6\u602f%s2', '\u672c\u884c'
    for sign in 'x\xd7\xb0\xb7\xa9\xe9\xa0':
        assert _said(text % sign, [term]) == _said((text % sign)[2:], [term]) == [], sign
    assert _said('\u03b1\u4e2d\u4e2d', ['\u929d\u51cb\u8449']) == _said('\u4e2d\u2879\u4e2d', ['\u0e42\u0e01\u0e19']) == []              # nor does a letter of another script, or no letter at all, say more


def test_a_message_with_very_many_terms_in_another_encoding_takes_no_long_time():
    start = time.perf_counter()
    for text in (_coded('\u4fee\u590d\u84dd\u9e6d\u8ba1\u5212\u7684\u9875\u9762\u3002\n' * 9_000, 'gbk'), _coded('\u84dd\u9e6d\u8ba1\u5212 ' * 20_000, 'gbk')):
        assert _said(text, ['\u84dd\u9e6d\u8ba1\u5212'])[-1] == ('terms', text.count('\n') or 1)
    assert _said('\u4e2d' * 60_000, ['\u929d\u51cb\u8449']) == [] and time.perf_counter() - start < 3


def test_a_term_in_another_encoding_right_beside_other_words():
    """The byte beside it can make one letter with its first or its last one, or look like a letter."""
    for term, text, code, there in (
            ('\u6309\u94ae', '\u59b9\u6309\u94ae', 'gbk', 1), ('\u5c0f\u59b9', '\u5c0f\u59b9\u6309', 'gbk', 1), ('\u98df\u76d0', 'x\u98df\u76d0x', 'gbk', 1), ('\u98df\u76d0', '2\u98df\u76d02', 'gbk', 1),
            ('ABC\u5546\u5e97', '\u682a\u5f0f\u4f1a\u793eABC\u5546\u5e97', 'shift-jis', 1), ('ABC\u5546\u5e97', '\u516c\u53f8ABC\u5546\u5e97', 'big5', 1), ('ABC\u5546\u5e97', 'fooABC\u5546\u5e97', 'shift-jis', 0),
            ('\u041f\u0435\u0442\u0440\u043e\u0432', '\xab\u041f\u0415\u0422\u0420\u041e\u0412\xbb', 'cp1251', 1), ('\u041f\u0435\u0442\u0440\u043e\u0432', '\u041f\u0415\u0422\u0420\u041e\u0412\u20132', 'cp1251', 1),
            ('\u041f\u0435\u0442\u0440\u043e\u0432', '\u041f\u0415\u0422\u0420\u041e\u0412\u0410', 'cp1251', 0), ('\u041f\u0435\u0442\u0440\u043e\u0432', '\u041f\u0415\u0422\u0420\u041e\u0412\u0451', 'cp1251', 0),
            ('\u0421\u043d\u0435\u0433', '\xab\u0421\u041d\u0415\u0413\xbb', 'cp1251', 1),
            ('\u0e41\u0e01\u0e07', '\u0e41\u0e01\u0e07\u0e08\u0e37\u0e14', 'cp874', 1), ('\u0e41\u0e01\u0e07', '\u0e01\u0e34\u0e19\u0e41\u0e01\u0e07\u0e44\u0e01\u0e48', 'cp874', 1),              # its bytes are a letter of UTF-8, those beside it are not
            ('\u0421\u0438\u043d\u044f\u044f \u0446\u0430\u043f\u043b\u044f', '\u0421\u0438\u043d\u044f\u044f. \u0426\u0430\u043f\u043b\u044f', 'cp1251', 0)):          # the end of a sentence
        assert _said(_coded(text, code), [term]) == [('terms', 1)] * there, text


@pytest.mark.parametrize('code', ['cp1251', 'cp866', 'koi8-r', 'iso8859-5', 'mac-cyrillic'])
def test_a_longer_word_in_another_encoding_is_no_term(code):
    for word in ('\u0444\u0430\u0441\u043e\u043b\u044c', '\u0441\u043e\u043b\u044c\u044e', '\u0444\u0430\u0441\u043e\u043b\u044c\u044e', '\u0441\u043e\u043b\u044c2'):
        assert _said(_coded('Add %s, now' % word, code), ['\u0421\u043e\u043b\u044c']) == [], word


def test_which_words_are_looked_for_in_another_encoding():
    for term, text, code, there in (
            ('\u0441\u043e\u043b\u044c', '\u0421\u043e\u043b\u044c', 'cp1251', 1), ('\u0421\u043e\u043b\u044c', '\u0421\u041e\u043b\u044c', 'cp1251', 0),            # with a capital, but not in any mix
            ('\u0441\u0438\u043d\u044f\u044f \u0446\u0430\u043f\u043b\u044f', '\u0421\u0438\u043d\u044f\u044f \u0446\u0430\u043f\u043b\u044f', 'cp1251', 1), ('\u0441\u0438\u043d\u044f\u044f \u0446\u0430\u043f\u043b\u044f', '\u0421\u0438\u043d\u044f\u044f \u0426\u0430\u043f\u043b\u044f', 'cp1251', 1),
            ('\u0440\u0438\u0441', '\u0440\u0438\u0441', 'cp866', 1), ('\u0427\u0430', '\u0427\u0430', 'cp866', 0),            # three bytes, and two
            ('\u0442\u0430\u043a', '\u0442\u0430\u043a', 'cp866', 1), ('\u0441\u0430\u043c\u0430', '\u0441\u0430\u043c\u0430', 'cp866', 1),            # three that are one sign in UTF-8 and no letter, or a letter and one byte more
            ('\xd6le', '\xd6le', 'cp437', 0), ('\xd6len', '\xd6len', 'cp437', 1),                    # the same with plain letters among them
            ('\u0141aba', '\u0141aba', 'cp1250', 0), ('\u0141aba', '\u0141aba', 'cp852', 1), ('\u0141abas', '\u0141abas', 'cp1250', 1)):          # a usual letter alone, and one that no text in UTF-8 has
        assert _said(_coded('Add %s, now' % text, code), [term]) == [('terms', 1)] * there, text
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    lists = [pack['read']('a list', ['Cr\xe8me', '\u0421\u043e\u043b\u044c'])]
    assert not [*pack['elsewhere']('Cr\xe8me', lists)]           # as it stands, which another reading finds
    said = _coded('\u0421\u043e\u043b\u044c', 'cp1251')
    assert [lines for *lines, _ in pack['elsewhere']('%s\nrice, %s, %s\r\n\r%s' % ((said,) * 4), lists)] == [[1, 1], [2, 2], [4, 4]]                # once for its lines
    lists = [pack['read']('a list', ['\u0421\u0438\u043d\u044f\u044f \u0446\u0430\u043f\u043b\u044f'])]
    assert [lines for *lines, _ in pack['elsewhere'](_coded('Rice\n\u0421\u0438\u043d\u044f\u044f\n\n\u0446\u0430\u043f\u043b\u044f', 'cp1251'), lists)] == [[2, 4]]


def test_the_guide_says_how_many_encodings_there_are():
    codes = sys.modules[ext.find('disclosure', folder('disclosure')).checks.__globals__['elsewhere'].__globals__['written'].__module__].CODES
    with open(os.path.join(ROOT, 'docs', 'PACKS.md'), encoding='utf-8') as f:
        assert 'as %d encodings write it' % len(set(codes)) in f.read()


def test_two_findings_that_print_the_same_are_one():
    """Such as those on two long sentences of one line. And what they are about is not handed on to be printed."""
    prose = next(c for c in ext.checks_of(ext.find('guidance', folder('guidance'))) if c.name == 'guidance.prose')
    now = Input('change', (Part('AGENTS.md', '%s one. %s two.' % (WORDY, WORDY[::-1])),))
    [found] = compile_plan(prose)(now).findings
    was = Before(Input('change', ()), {'AGENTS.md': now.parts[0]}, frozenset({'AGENTS.md'}), frozenset({'AGENTS.md'}))
    assert found.line == 1 and compile_plan(compose.new(prose))(replace(now, was=was)).known == [found]
    said = output.without_hidden(Report(findings=[replace(found, words=('one',))]))[0].findings
    assert [(f.words, f.about) for f in said] == [((), '')]


@pytest.mark.parametrize('name', PACKS)
def test_metadata(name):
    with open(os.path.join(ROOT, 'packs', name, 'pyproject.toml'), 'rb') as f:
        project = tomllib.load(f)['project']
    assert project['entry-points'][ext.GROUP] == {name: os.path.basename(folder(name)) + ':pack'}
    assert project['name'] == 'agent-verifier-' + name and project['license'] == 'MIT OR Apache-2.0'
    for x in ('LICENSE-MIT', 'LICENSE-APACHE'):         # links, which end up in the wheel as files
        assert os.path.samefile(os.path.join(ROOT, x), os.path.join(ROOT, 'packs', name, x))
    with open(os.path.join(ROOT, 'docs', 'PACKS.md'), encoding='utf-8') as f:
        text = f.read()
    pack = ext.find(name, folder(name))
    known = {f.check for f in pack.fixtures} | set(pack.settings)      # test_fixtures holds every check to its fixtures
    assert {x for x in known if '`%s`' % x not in text} == set()


def test_this_repository_passes_its_own_suite(capsys):
    code = cli.main(['--root', ROOT, 'run', 'pre-merge', '--all'])
    assert code == 0, capsys.readouterr().out


def test_a_plan_that_nobody_looked_at_does_not_pass():
    pack = ext.find('plans', folder('plans'))
    for given, inside in (('plan/*.json', 'plans/a.json'), ('garden*.md', 'plan.json'), ('plan.json', 'plan.json')):
        settings = {'files': [given]} if given.endswith('/*.json') else {'files': ['plan.json'], 'documents': [given]}
        text = '{"packages": [{"id": "P1", "goals": ["G1"]}], "goals": {"G1": ""}}'
        report = compile_plan(all_(*ext.checks_of(pack, settings)))(Input('change', (Part(inside, text),)))
        assert report.outcome() == 'unchecked' and given in str(report.errors)
    one = Input('change', (Part('plan.json', '{"packages": [{"id": "P1"}]}'),))
    for settings, words, checks in (({'files': ['plan.json']}, 'plan.json has no goals', 1), ({}, 'no plan is named', 3)):
        report = compile_plan(all_(*ext.checks_of(pack, settings)))(one)
        assert report.outcome() == 'unchecked' and len(report.errors) == checks and words in str(report.errors)


def test_a_fault_of_a_plan_is_reported_on_its_own_line():
    text = '{"packages": [\n{"id": "P1", "issue": 5},\n{"id": "P2", "needs": ["P1", "P9"], "issue": 5},\n{"id": "P3", "goals": ["G9"]}],\n"goals": {"G1": ""}}'
    checks = ext.checks_of(ext.find('plans', folder('plans')), {'files': ['plan.json']})
    report = compile_plan(all_(*checks))(Input('change', (Part('plan.json', text),)))
    assert sorted((f.rule, f.line) for f in report.findings) == [('plans.goals', 4), ('plans.goals', 5), ('plans.issues', 3), ('plans.needs', 3)]


@pytest.mark.parametrize(('name', 'settings'), [
    ('guidance', {'documents': []}), ('guidance', {'documents': ['./AGENTS.md']}), ('guidance', {'passage': 0}),
    ('guidance', {'past': ['removed', '']}), ('guidance', {'intended': [' ']}),
    ('records', {'documents': []}), ('records', {'documents': ['/docs/*.md']}), ('licences', {'sources': ['./*.py']}),
    ('records', {'totals': ['(\\d+) tests, (\\d+) failed']}), ('records', {'totals': ['(?P<total>\\d+) tests']}),
    ('records', {'series': ['Loaf \\d+']}), *[('records', {'copies': [x]}) for x in ('ab', ['a'], ['a', 1])],
    ('licences', {'packages': {'soup': 5}}), ('licences', {'packages': {'soup': 'MIT AND'}}),
    *(('licences', {'packages': {'soup': x}}) for x in ({'version': '1'}, {'licence': 'MIT', 'version': 1}, {'licence': 'MIT', 'version': [1]}, {'licence': 'MIT', 'at': '1'}, {'licence': 'MIT AND'},
        *({'licence': 'MIT', 'version': x} for x in ('>', '>=1.2rc1', '>=1.2 <2', '>=1.2,', '>=1.2,2', '>=1,<two', '>=1.2,!=1.3', '>==1', '>=2,<1', '>2,<2.0', '>=2,<2', '>2,<=2', '>=2,<3,<1', '<0', ['1', '<1,>3'], ['*', '^1.2'],
                                                         '!=1.3,>=1.2', '^1.2', '~1.2', '~=1.2', '==1.2', '=1.2', '1.2,<2', '1.*', '1.2 - 2', '**', '1.x', '1.X.2', 'x', '1.2||1.3', '1.2|1.3', 'v1.x', '', ' ', '1.', '1..2')))),
    *(('licences', {'packages': {x: {'licence': 'MIT', 'version': '>=1'}}}) for x in ('https://git.example/soup', 'github:home/soup', 'git@git.example:home/soup')),
    ('test-reports', {'skipped': -1}), ('test-reports', {'least': 0}),
    ('lifecycle-definition', {'files': []}), ('lifecycle-definition', {'files': ['./lifecycle.yaml']}), ('lifecycle-definition', {'adoption': ['/a.yaml']}),
    ('git-safety', {'protected': ['refs/heads/main']}), ('disclosure', {'seen': ['./assets/**']}), ('git-safety', {'protected_tags': ['/v*']})])
def test_a_setting_that_cannot_work_is_refused(name, settings):
    with pytest.raises(ext.PackError):
        ext.checks_of(ext.find(name, folder(name)), settings)


def test_a_check_that_is_told_nothing_to_look_for_does_not_exist():
    def names(name, **settings):
        return {c.name for c in ext.checks_of(ext.find(name, folder(name)), settings)}
    assert names('git-safety', protected=[]) == set() and names('git-safety', protected=[], protected_tags=['v*']) == {'git-safety.branches'}
    assert names('records') == {'records.totals'} and 'licences.notices' not in names('licences', sources=[])


@pytest.mark.parametrize(('name', 'settings'), [('guidance', {}), ('records', {}), ('licences', {'sources': ['*.md']})])
def test_a_repository_without_the_named_files_is_not_passed(name, settings):
    plan = compile_plan(all_(*ext.checks_of(ext.find(name, folder(name)), settings)))

    def outcome(*tree, gone=()):
        return plan(Input('change', (Part('soup.py', ''), *(Part(x, '', before='Rye\n') for x in gone)), tree=frozenset(['soup.py', *tree]))).outcome()
    assert outcome() == 'unchecked' and outcome('AGENTS.md') == 'pass'
    assert outcome('AGENTS.md', 'AGENTS.md/soup.py') == 'unchecked'         # a folder
    assert outcome(gone=['AGENTS.md']) == 'unchecked' and outcome('AGENTS.md', gone=['CLAUDE.md']) == 'pass'


def test_a_project_without_source_files_passes_with_the_usual_names_of_sources():
    pack = ext.find('licences', folder('licences'))
    for more in ([], ['**/*.vue']):
        plan = compile_plan(all_(*ext.checks_of(pack, {'sources': [*pack.settings['sources'], *more]})))
        assert plan(Input('change', (Part('soup.md', 'leeks'),), tree=frozenset(['soup.md']))).outcome() == 'pass'
    plan = compile_plan(next(c for c in ext.checks_of(pack, {'sources': ['*.vue']}) if c.name == 'licences.notices'))
    assert plan(Input('change', unread=('soup.vue',))).outcome() == 'pass'  # it is there, and the run names it
    plan = compile_plan(next(c for c in ext.checks_of(pack, {'sources': ['*.vue'], 'exclude': ['soup*']}) if c.name == 'licences.notices'))
    assert plan(Input('change', tree=frozenset(['soup.vue']))).outcome() == 'unchecked' and plan(Input('change', tree=frozenset(['soup.vue', 'menu.vue']))).outcome() == 'pass'


def test_what_the_last_guide_said_is_named_when_it_is_deleted():
    plan = compile_plan(next(c for c in ext.checks_of(ext.find('guidance', folder('guidance'))) if c.name == 'guidance.losses'))
    report = plan(Input('change', (Part('AGENTS.md', '', before='Water the tomatoes in the morning, before the sun reaches the greenhouse.\n'),)))
    assert [f.where for f in report.findings] == ['AGENTS.md'] and len(report.errors) == 1


@pytest.mark.parametrize('text', ['import %s\n', 'from .%s import a\n', 'x = 1\nfrom %s import a\n'])
def test_a_name_without_an_end_is_read_in_time(text):
    """Python's own parser takes time with the square of its parts."""
    names, start = ext.find('licences', folder('licences')).checks.__globals__['modules_of'], time.perf_counter()
    for name in ('soup.' * 100_000 + 'a', 'soup' + ' .a' * 100_000, 'soup' + '\\\n. a' * 100_000, 'soup' + ' ' * 100_000 + '.a' * 2_000, 'soup.hot.a'):
        assert [x for x, _ in names(text % name)] == ([] if '.%s' in text else ['soup'])
    assert time.perf_counter() - start < 2


TAG = 'SPDX-License-Identifier' + ':'
UNITS = ['1,', '(', '[a', '](<', '](a(', '[a]: ', '9', '[', '](', '](x', '```a\n', '~~~\n', '\n', ' ', '\t\n', '# ', '"', '| ', '- ', 'a. ', '1 tests ', '1 tests: 1 passed, ', '`a/',
         '0a1b2c3d4e5f67', 'kitchen/', 'x "a" ', 'a*b', '../', '/* ', 'GNU ', TAG + ' ', TAG + ' (', 'import a, ', 'import \\\n', 'from a ', ':', ';import ']
# Signs that go on for long after a beginning that some check looks for: what is before them, the sign, what is after them.
LONG = [(before, sign, after) for before, after in (
            (TAG + ' MIT', 'x'), (TAG + ' (', ')'), ('from ', ''), ('from a.', 'x'), ('import a', ''), ('print "x"\nimport ', '('),
            ('12 tests: 9 passed', 'x'), ('[a](', 'x'), ('[a](<', 'x'), ('[a]: ', 'x'), ('`', ''), ('```', '`'), ('- ', 'x'), ('-r ', 'x'), ('soup', 'x'), ('soup==1', ' x'))
        for sign in (' ', 'a', '1', '(', '*', '-', '`', '\\')] + [('"blue".', '\n', '..\n"heron"')]


@pytest.mark.parametrize('name', ['AGENTS.md', 'a.py', 'requirements.txt', 'lifecycle.yaml'])
def test_no_text_takes_long(name):
    given = {'disclosure': {'terms': ['blue heron', 'Leek', 'owner:kitchen', 'public:kitchen/menu'], 'required': False}, 'records': {'documents': ['**']}, 'guidance': {}, 'licences': {'versions': True},
             'lifecycle-definition': {'adoption': ['*']}}
    plan = compile_plan(all_(*(c for pack, s in given.items() for c in ext.checks_of(ext.find(pack, folder(pack)), s))))
    for before, unit, after in [('', x, '') for x in UNITS] + LONG:
        start = time.perf_counter()
        plan(Input('change', (Part(name, before + unit * (40_000 // len(unit)) + after),), tree=frozenset([name])))
        assert time.perf_counter() - start < 1, (before, unit, after)           # most take a few milliseconds


def test_many_findings_take_no_long_time():
    n = 4000
    plan = {'packages': [{'id': 'V%d' % i, 'needs': ['V%d' % (i + 1), 'V%d' % (i + 2), 'W'], 'goals': ['G%d' % i], 'issue': i // 2} for i in range(n)],
            'goals': {'H%d' % i: '' for i in range(n)}}
    text = '\n'.join('%d tests: 1 passed, 1 failed' % i for i in range(3, n))
    before = '\n'.join('- Water the tomatoes in bed %d before the sun is on them.' % i for i in range(n))
    for name, settings, part, found in (
            ('plans', {'files': ['plan.json']}, Part('plan.json', json.dumps(plan, indent=1)), 3 * n + n // 2 + 2),
            ('records', {'documents': ['a.md']}, Part('a.md', text), n - 3),
            ('licences', {}, Part('requirements.txt', '\n'.join('soup-%d' % i for i in range(n))), n),
            ('licences', {'versions': True}, Part('package-lock.json', json.dumps({'packages': {'node_modules/soup-%d' % i: {'version': '1'} for i in range(n)}})), n),
            ('guidance', {}, Part('AGENTS.md', 'Water them.', before=before), 101)):
        start = time.perf_counter()
        report = compile_plan(all_(*ext.checks_of(ext.find(name, folder(name)), settings)))(
            Input('change', (part,), tree=frozenset([part.name])))
        assert time.perf_counter() - start < 2 and len(report.findings) == found, (name, len(report.findings))


def test_what_a_manifest_names_is_reported_on_its_own_line():
    checks = ext.checks_of(ext.find('licences', folder('licences')))
    for name, text, lines in (
            ('requirements.txt', 'a_b\nA.b.C\ngit+https://git.example/soup\n-r ../more.txt\n', {1, 2, 3, 4}),
            ('package.json', '{"dependencies": {\n"b": "1",\n"@a/b": "1",\n"x": "npm:@c/b@2"}}', {2, 3, 4}),
            ('pyproject.toml', '# work it out\n[project]\ndynamic = ["dependencies"]\n', {0})):
        report = compile_plan(all_(*checks))(Input('change', (Part(name, text),), tree=frozenset([name])))
        assert {f.line for f in report.findings} == lines, report.findings


def test_the_checks_that_only_warn():
    settings = {'records': {'series': ['(\\d+)'], 'copies': [['a', 'b']]}, 'git-safety': {'roots': ['a1']}}
    made = [c for name in PACKS for c in ext.checks_of(ext.find(name, folder(name)), settings.get(name))]
    assert {c.name for c in made if c.level == WARN} == {'guidance.references', 'guidance.losses', 'guidance.prose', 'records.numbering'}
    assert {c.level for c in made} == {WARN, ENFORCE}
    # a record that cannot be read, such as a link, holds nothing up
    report = compile_plan(*(c for c in made if c.name == 'records.totals'))(Input('change', (Part('a.md', ''),), unread=('b.md',)))
    assert [f.level for f in report.findings] == [WARN]


@pytest.mark.parametrize(('expression', 'answer'), [
    ('MIT', True), ('GPL-3.0-only', False), ('GPL-3.0-only OR MIT', True), ('MIT or GPL-3.0-only', True), ('MIT AND GPL-3.0-only', False),
    ('GPL-3.0-only AND MIT', False), ('(MIT OR GPL-3.0-only) AND ISC', True), ('(GPL-3.0-only AND MIT) OR ISC', True), ('(GPL-3.0-only)', False),
    ('GPL-2.0-only WITH Classpath-exception-2.0', True), ('GPL-3.0-only WITH Classpath-exception-2.0', False), ('MIT WITH LLVM-exception', True),
    *[(x, None) for x in ('', 'MIT AND', 'OR MIT', '(MIT', '(MIT ISC)', 'MIT)', 'MIT ISC', 'MIT, ISC', 'MIT WITH', 'MIT WITH GPL-3.0-only', 'MIT WITH AdditionRef-No-Sale', 'WITH')]])
def test_an_expression_of_licences(expression, answer):
    allows, allowed = ext.find('licences', folder('licences')).checks.__globals__['allows'], {'MIT', 'ISC', 'GPL-2.0-only WITH Classpath-exception-2.0'}
    if answer is None:
        with pytest.raises(ValueError, match='expression|bracket|exception'):
            allows(expression, allowed)
    else:
        assert allows(expression, allowed) is answer


@pytest.mark.parametrize(('name', 'text', 'names'), [
    ('package.json', '{"dependencies": {"a": "npm:@b/c@1", "d": "e/f#v1", "g": "git+ssh://h/i", "j": "1", "k": "file:k", "l": "file:l.tgz", "m": "../m", "n": "./n.tgz"}}',
     ['npm:@b/c', 'github:e/f', 'git+ssh://h/i', 'npm:j', 'npm:k', 'file:l.tgz', 'npm:m', 'file:./n.tgz']),
    ('package.json', '{"overrides": {"a": "1", "b": {"c": "npm:d@1", "e": "$e"}}, "resolutions": {"f": "g/h"}, "pnpm": {"overrides": {"i": "git://j"}}}',
     ['git://j', 'github:g/h', 'npm:d']),
    ('Cargo.toml', '[dependencies]\na = "1"\nb = {package = "c"}\nd = {git = "https://e/f"}\n[patch.crates-io]\na = {git = "https://g"}\n'
     'h = {path = "h"}\n[replace]\n"i:1" = {git = "https://j"}\n', ['cargo:a', 'cargo:c', 'https://e/f', 'https://g', 'https://j']),
    ('requirements.txt', 'A_b[c]>=1\nd@https://e/f#sha256=1\ngit@g:h/i\n-e git+https://j/k@v1#egg=l\nfile:///m\n/n\n../o\n-i https://p\nq\\\nr\\\n  >=1\n',
     ['a-b', 'https://e/f', 'git@g:h/i', 'git+https://j/k@v1', 'file:///m', 'file:/n', 'qr']),
    ('pyproject.toml', '[tool.uv]\noverride-dependencies = ["a @ https://b/c"]\nconstraint-dependencies = ["x"]\n[tool.uv.sources]\n'
     'd = [{git = "https://e"}, {path = "f"}, {git = "https://f"}]\ng = {workspace = true}\n', ['https://b/c', 'https://e', 'https://f']),
    ('pyproject.toml', '[tool.poetry.dependencies]\npython = "3"\nh = {url = "https://i"}\nj = [{version = "1"}, {git = "https://k"}, {git = "https://l"}]\n'
     '[tool.poetry.group.x.dependencies]\nm = "1"\n[tool.poetry.dev-dependencies]\nn = "1"\n', ['https://i', 'j', 'https://k', 'https://l', 'm', 'n']),
    ('pyproject.toml', '[build-system]\nrequires = ["a"]\n[project]\ndependencies = ["b"]\noptional-dependencies.x = ["c"]\n[dependency-groups]\n'
     'd = ["d", {include-group = "e"}]\ne = [{include-group = "f"}]\n[tool.pdm.dev-dependencies]\nx = ["g"]\n', ['a', 'b', 'c', 'g', 'd']),
    ('pyproject.toml', '[tool.hatch.envs.x]\nextra-dependencies = ["a"]\noverrides.env.CI.dependencies = [{value = "b", if = ["1"]}]\n[tool.hatch.build]\n'
     'hooks.custom.dependencies = ["c"]\n[[tool.x.y]]\ndependencies = ["d"]\n[tool.hatch.build.targets.wheel]\nrequire-runtime-dependencies = true\n[tool.z.dependencies]\n"@e/f" = "1"\n',
     ['a', 'b', 'c', 'd', '@e/f'])])
def test_what_a_dependency_is_judged_as(name, text, names):
    assert ext.find('licences', folder('licences')).checks.__globals__['reader'](name)(text) == names


@pytest.mark.parametrize(('name', 'text', 'held'), [
    ('uv.lock', 'version = 1\n[[package]]\nname = "Soup.Hot"\nversion = "2.0"\nsource = { registry = "https://pypi.org/simple" }\n'
     '[[package]]\nname = "a"\nversion = "1"\nsource = { git = "https://b/c?tag=v1#93f5" }\n[[package]]\nname = "d"\nversion = "4"\nsource = { url = "https://e/d.whl" }\n'
     '[[package]]\nname = "f"\nversion = "5"\nsource = { path = "f.whl" }\n' + ''.join('[[package]]\nname = "ours"\nsource = { %s = "." }\n' % x for x in ('editable', 'virtual', 'directory')),
     [('soup-hot', '2.0', 'soup-hot'), ('https://b/c', '93f5', 'a'), ('https://e/d.whl', '4', 'd'), ('f', '5', 'f')]),
    ('poetry.lock', '[[package]]\nname = "a"\nversion = "1"\n[[package]]\nname = "b"\nversion = "2"\n[package.source]\ntype = "legacy"\nurl = "https://index"\n'
     '[[package]]\nname = "c"\nversion = "3"\n[package.source]\ntype = "git"\nurl = "https://c"\nreference = "main"\nresolved_reference = "93f5"\n'
     '[[package]]\nname = "d"\nversion = "4"\n[package.source]\ntype = "url"\nurl = "https://d.whl"\n[[package]]\nname = "e"\nversion = "5"\n[package.source]\ntype = "file"\nurl = "e.whl"\n'
     '[[package]]\nname = "ours"\nversion = "1"\n[package.source]\ntype = "directory"\nurl = "."\n',
     [('a', '1', 'a'), ('b', '2', 'b'), ('https://c', '93f5', 'c'), ('https://d.whl', '4', 'd'), ('e', '5', 'e'), ('ours', '1', '')]),
    ('Cargo.lock', '[[package]]\nname = "ours"\nversion = "1"\n[[package]]\nname = "a"\nversion = "2"\nsource = "registry+https://x"\n'
     '[[package]]\nname = "b"\nversion = "3"\nsource = "git+https://b?branch=x#93f5"\n', [('cargo:ours', '1', ''), ('cargo:a', '2', 'cargo:a'), ('https://b', '93f5', 'cargo:b')]),
    ('package-lock.json', json.dumps({'packages': {
        '': {'name': 'ours', 'version': '1'}, 'node_modules/@a/b': {'version': '2'}, 'node_modules/c/node_modules/@a/b': {'version': '3'}, 'node_modules/d': {'name': 'e', 'version': '4', 'peerDependencies': {'m': '1'}, 'peerDependenciesMeta': {'m': {'optional': True}}},
        'tools/f/node_modules/i': {'resolved': 'git://i#a1'}, 'tools/f': {'version': '5', 'dependencies': {'g': 'github:h/g', 'i': 'h/i', 'j': 'h/j'},
                                                                              'peerDependencies': {'k': '1', 'l': '1'}, 'peerDependenciesMeta': dict.fromkeys('kl', {'optional': True})},
        'node_modules/k': {'resolved': 'k', 'link': True}, 'node_modules/f': {'resolved': 'tools/f', 'link': True}, 'node_modules/g': {'version': '6', 'resolved': 'git+ssh://git@h/g.git#93f5'}}}),
     [('npm:@a/b', '2', 'npm:@a/b'), ('npm:@a/b', '3', 'npm:@a/b'), ('npm:e', '4', 'npm:e'), ('git://i', 'a1', 'git://i'), ('npm:f', '5', ''),
      ('git+ssh://git@h/g.git', '93f5', 'git+ssh://git@h/g.git'), ('', '', 'github:h/g'), ('', '', 'github:h/i'), ('', '', 'npm:l')])])
def test_what_a_lock_file_holds(name, text, held):
    assert list(ext.find('licences', folder('licences')).checks.__globals__['LOCKS'][name](text)) == held


def test_a_new_version_asks_for_its_licence_again():
    def found(record, version, *more):
        settings = {'versions': True, 'packages': {**dict(more), 'soup': record}}
        checks = [c for c in ext.checks_of(ext.find('licences', folder('licences')), settings) if c.name == 'licences.versions']
        lock = Part('app/uv.lock', '[[package]]\nname = "soup"\nversion = "%s"\n' % version)     # it comes though the change leaves it alone
        assert all(matches(x, checks[0].needs) for x in (lock.name, 'uv.lock', 'pylock.dev.toml', 'app/soup.py.lock'))
        return [f.why for f in compile_plan(*checks)(Input('change', (Part('app/pyproject.toml', '[project]\ndependencies = ["soup>=1"]'),), still=(lock,) if version else ())).findings]
    read = {'licence': 'MIT', 'version': ['1.2', '1.1']}
    assert found(read, '1.2') == found(read, 'v1.1.0') == found({'licence': 'MIT', 'version': 'v1.2.0'}, '1.2') == []
    assert found({'licence': 'MIT', 'version': '*'}, '7') == found({'licence': 'MIT', 'version': '*'}, None) == []
    assert found(read, '1.3') == ['soup 1.3 is in use, and its licence was read at 1.1, 1.2']
    assert found('MIT', '1.3') == ['soup 1.3 is in use, and its licence was read for no version']
    assert found({'licence': 'MIT', 'version': '1.2+hot'}, '1.2+hot.0') == ['soup 1.2+hot.0 is in use, and its licence was read at 1.2+hot']
    assert found(read, None) == ['no lock file and no pin says which version of soup is in use']
    read = {'licence': 'MIT', 'version': ['1.0', ' >= 1.2, <2 ']}
    assert found(read, '1.0') == found(read, '1.2.0') == found(read, 'v1.10') == found({'licence': 'MIT', 'version': '<2'}, '0.1') == []
    assert found(read, '2') == ['soup 2 is in use, and its licence was read at 1.0, >=1.2,<2'] and found({'licence': 'MIT', 'version': '>=2,<=2.0'}, '2') == []
    assert found(read, '1.5rc1') == ['soup 1.5rc1 is in use, and its licence was read at 1.0, >=1.2,<2; a range holds only for versions of numbers and dots']
    assert found(read, '1.' + '5' * 5000) and found(read, None) == ['no lock file and no pin says which version of soup is in use']
    assert found({'licence': 'MIT', 'version': '1.0'}, '2', ('Soup', {'licence': 'MIT', 'version': '>=1'}))      # the last record of a package counts
    assert found({'licence': 'MIT', 'version': '<=0'}, '0') == found({'licence': 'MIT', 'version': '1!1.5'}, '1!1.5') == found({'licence': 'MIT', 'version': '1.0-a.x'}, '1.0-a.x') == []
    assert found({'licence': 'MIT', 'version': ' 1.5'}, '1.5') == ['soup 1.5 is in use, and its licence was read at  1.5']     # so that the blank shows
    assert found({'licence': 'MIT'}, '1.3') and found({'licence': 'GPL-3.0-only', 'version': '1.3'}, '1.3') == ['soup is under GPL-3.0-only, which is not allowed']


HERON = Input('message', (Part('reply', 'An egret\nand a Blue Heron.', 'message'),))


def test_the_terms_come_from_every_file_that_the_variable_names(tmp_path, monkeypatch):
    for n, text in enumerate(('\ufeff# birds\r\n\r\nblue heron\r\n', 'zone\regret\r')):         # as another editor writes them
        (tmp_path / str(n)).write_text(text, encoding='utf-8', newline='')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', os.pathsep.join(str(tmp_path / str(n)) for n in (0, 1)))
    report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')))))(HERON)
    assert [(f.rule, f.line, f.why) for f in report.findings] == [
        ('disclosure.terms', 1, 'a listed term is here: list 2, line 2'), ('disclosure.terms', 2, 'a listed term is here: list 1, line 3')]


@pytest.mark.parametrize(('text', 'why'), [
    (None, 'cannot be read'), (b'blue heron\xe9', 'not in UTF-8'), ('# blue heron', 'asks for nothing'), ('re:(blue heron', 'line 1 .* sign 1 '),
    ('x\nre:(?P=blue_heron)', 'line 2 .* sign 5 '), ('x\n\u200b\u2060', 'line 2 has no sign that can be seen'), ('re:(blue heron)*', 'line 1 matches an empty text'), ('blue heron # x', 'line 1 has a comment'), ('blue tit; blue heron', 'line 1 holds more than one'), ('blue tit\theron', 'line 1 holds more than one'),
    ('blue:\nauthor:(blue', 'line 2 is not a regular'), ('terms = ["blue heron"]', 'line 1 is TOML'), ('zone:', 'line 1 is empty after zone:'), ('private:blue', 'line 1 needs an owner'), ('public:blue', 'line 1 needs an owner'), ('public:a/b/c', 'line 1 needs an owner'),
    ('owner:blue/heron', 'line 1 needs only the name'), ('public:blue/heron', 'asks for nothing')])
def test_a_list_of_terms_that_cannot_be_used_is_not_quoted(tmp_path, monkeypatch, text, why):
    path = tmp_path / 'blue-heron.txt'
    if text is not None:
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(path))
    with pytest.raises(ext.PackError, match=why) as e:
        ext.checks_of(ext.find('disclosure', folder('disclosure')))
    assert 'blue' not in str(e.value)


@pytest.mark.parametrize('kind', ['toml', 'json', 'yaml', 'YML'])
def test_a_list_in_another_format_is_not_taken_for_terms(tmp_path, monkeypatch, kind):
    for text in ('terms = ["blue heron"]', '- blue heron', '["blue heron"]'):
        (tmp_path / ('blue-heron.' + kind)).write_text(text)
        monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / ('blue-heron.' + kind)))
        with pytest.raises(ext.PackError, match='plain text') as e:
            ext.checks_of(ext.find('disclosure', folder('disclosure')))
        assert 'blue' not in str(e.value)


def test_a_pattern_sees_lines_whatever_ends_them():
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['re:^hx-1$'], 'required': False})
    for text, line in (('hx-1', 1), ('\ufeffhx-1\r\n', 1), ('\nhx-1\n', 2), ('one\r\nhx-1\r\n', 2), ('one\rhx-1\rtwo', 2), ('one hx-1', None)):
        report = compile_plan(all_(*checks))(Input('message', (Part('reply', text, 'message'),)))
        assert [f.line for f in report.findings] == ([line] if line else []), text


@pytest.mark.parametrize(('to', 'holds'), [
    ('https://git.example/kitchen/recipes.git', False), ('git@git.example:Kitchen/recipes', False), ('https://me:key@git.example/kitchen/recipes/', False),
    ('ssh://git@bakery.example/oven/logs', False), ('https://git.example/oven/logs', True), ('https://git.example/kitchen/menus', True),
    ('https://git.example/other/recipes', True), ('https://git.example/bakery.example/oven/logs', True), ('https://git.example/group/kitchen/recipes', True), ('/srv/git/kitchen/recipes', True), ('', True)])
def test_a_list_does_not_hold_for_its_own_private_repositories(tmp_path, monkeypatch, to, holds):
    (tmp_path / 'a').write_text('blue heron\nzone:+0000\nprivate: kitchen/recipes\nPrivate:bakery.example/oven/logs')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / 'a'))
    plan = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')))))
    parts = (Part('menu.md', 'Blue Heron'), Part('a.bin', '\0', 'data'), Part('commit 1', 'A Cook <cook@kitchen.example> +0900', 'person'))
    assert [f.level for f in plan(Input('commits', parts, to=to, unread=('film.mp4',))).findings] == ([3] * 4 if holds else [1] * 2)       # what nobody could read is still named


@pytest.mark.parametrize('coding', ['utf-8', 'utf-8-sig', 'latin-1', 'utf-16', 'utf-16-le'])
@pytest.mark.parametrize('form', ['NFC', 'NFD'])
def test_a_term_is_found_however_a_pushed_file_is_written(coding, form):
    text = unicodedata.normalize(form, 'Two\r\nGr\u00fcne \u00c4pfel\r\n')
    if form == 'NFD' and coding in ('latin-1', 'utf-16-le'):
        return                                          # the first has no signs to write that, and nothing tells the second from other data
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['gr\u00fcne \u00e4pfel'], 'required': False, 'seen': ['a.txt']})
    parts = tuple(Part('a.txt', read, kind, commit='1a2b3c4d5e6f') for kind, read in repository._readings(text.encode(coding)))
    report = compile_plan(all_(*checks))(Input('commits', parts, to='x'))
    assert [(f.where, f.line) for f in report.findings] == [('a.txt in commit 1a2b3c4d5', 2)]


def test_prose_is_reported_on_its_own_line():
    checks = ext.checks_of(ext.find('guidance', folder('guidance')), {'sentence': 3})
    text = 'A b c.\n\n```\nx\n```\n\n# Heading\n\n| a |\n\nD e f g.\nH i j k.\n'
    report = compile_plan(all_(*checks))(Input('change', (Part('AGENTS.md', text),)))
    assert [f.line for f in report.findings] == [11, 12]


def test_a_passage_that_comes_again_is_named_once():
    repeats = ext.find('guidance', folder('guidance')).checks.__globals__['repeats']
    assert repeats('a b c d a b c d'.split(), 4) == [(0, 4)] and repeats('a b c d e a b c d e'.split(), 3) == [(0, 5)]


def test_what_makes_the_search_fast_hides_nothing():
    pack, rng = ext.find('disclosure', folder('disclosure')).checks.__globals__, random.Random(5)
    seen = set()
    for n in range(900):
        signs = 'sikK -\u017f\u0131\u0130\u212a\n1\u0441\u200b'[:rng.choice((6, 14))]
        term, text = ''.join(rng.choice(signs) for _ in range(rng.choice((3, 5, 9)))), ''.join(rng.choice(signs[:4] if n % 2 else signs) for _ in range(12))
        if n % 3 == 0:                                  # nearly the same
            text = ' ' + ''.join(rng.choice((x, x.upper(), x + rng.choice(' -\u200b'))) for x in (term if rng.random() < .8 else term[1:]))
        if not term.replace('\u200b', '').strip():
            continue
        for start in ('', 're:'):
            some, read = pack['read']('a list', [start + term]), pack['read_as'](pack['even'](text))
            made = some.terms[0]
            slow = any(made.made.search(t.one) or (made.made if start else made.plain).search(t.text) and (start or not term.isascii()) for t in read)
            assert any(pack['hits'](read, [some])) == bool(slow), (start, term, text)
            seen.add((bool(slow), text.isascii(), len(term), start))
    assert len(seen) == 24


HEX, LOWER, UPPER, WORD, SAFE = '0123456789abcdef', string.ascii_lowercase + string.digits, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567', string.ascii_letters + string.digits, string.ascii_letters + string.digits + '-_'
BEGIN, END = '-----BEGIN %s' + 'PRIVATE KEY-----', '-----END ' + 'PRIVATE KEY-----'
# each kind of key, as fixed signs and (signs, how many of them), because a whole one here would be taken for a real one
SHAPES = [
    ('a private key', BEGIN % '' + '\n', (WORD, 64)), ('a private key', '"' + BEGIN % 'RSA ' + '\\n', (WORD, 64)),
    ('a private key', 'Private-Lines: 1\n', (WORD, 48)), ('an AWS secret', 'aws-secret-access-key: ', (WORD, 40)), ('an AWS secret', 'AWS_SECRET_KEY => "', (WORD, 40)),
    ('a private key', '-----BEGIN PGP ' + 'PRIVATE KEY BLOCK-----\n\n', (WORD, 64)), ('a private key', BEGIN % 'RSA ' + '\nProc-Type: 4,ENCRYPTED\n', (WORD, 64)),
    ('an age key', 'AGE-SECRET-KEY-1', (UPPER, 58)), ('an AWS key', 'AKIA', (UPPER, 16)), ('an AWS key', 'ASIA', (UPPER, 16)), ('an AWS secret', 'aws_secret_access_key = ', (WORD, 40)), ('an AWS secret', 'awsSecretAccessKey: ', (WORD, 40)),
    ('an AWS secret', '"SecretAccessKey": "', (WORD, 40)), ('an Azure key', 'AccountKey=', (WORD, 86), '=='), ('an Azure key', 'SharedAccessKey=', (WORD, 43), '='),
    ('a Google key', 'AIza', (SAFE, 34), 'x'), ('a Google secret', 'GOCSPX-', (SAFE, 27), 'x'), ('a Google token', 'ya29.', (SAFE, 60)), *(('a GitHub token', 'gh%s_' % x, (WORD, 36)) for x in 'pousr'),
    ('a GitHub token', 'github_pat_', (WORD, 22), '_', (WORD, 59)), ('a GitLab token', 'glpat-', (SAFE, 20)), ('a GitLab token', 'glrt-', (SAFE, 20)),
    ('a Slack token', 'xoxb-', ('0123456789', 12), '-', (WORD, 24)), ('a Slack token', 'xoxe.xoxp-1-', (WORD, 60)), ('a Slack token', 'xapp-1-', (UPPER, 11), '-', (HEX, 64)),
    ('a Slack address to post to', 'https://hooks.slack.com/services/', (UPPER, 9), '/', (UPPER, 11), '/', (WORD, 24)),
    ('a Discord address to post to', 'https://discord.com/api/webhooks/', ('0123456789', 18), '/', (SAFE, 68)), ('a Telegram token', '1', ('0123456789', 9), ':AA', (SAFE, 32), 'x'),
    ('an Anthropic key', 'sk-ant-api03-', (SAFE, 95)), ('an OpenAI key', 'sk-', (WORD, 20), 'T3BlbkFJ', (WORD, 20)), ('an OpenAI key', 'sk-proj-', (SAFE, 74), 'T3BlbkFJ', (SAFE, 74)),
    ('an OpenAI key', 'sk-svcacct-', (SAFE, 60)), ('a Hugging Face token', 'hf_', (WORD, 34)), ('a Stripe key', 'sk_live_', (WORD, 24)), ('a Stripe key', 'rk_live_', (WORD, 24)),
    ('a Stripe secret', 'whsec_', (WORD, 32)), ('a Shopify token', 'shpat_', (HEX, 32)), ('an npm token', 'npm_', (WORD, 36)), ('a PyPI token', 'pypi-', (SAFE, 160)),
    ('a RubyGems key', 'rubygems_', (HEX, 48)), ('a Docker token', 'dckr_pat_', (SAFE, 27)), ('a DigitalOcean token', 'dop_v1_', (HEX, 64)),
    ('a SendGrid key', 'SG.', (SAFE, 22), '.', (SAFE, 42), 'x'), ('a Twilio key', 'SK', (HEX, 32)), ('a Databricks token', 'dapi', (HEX, 32)), ('a Vault token', 'hvs.', (SAFE, 24)),
    ('a Terraform token', (WORD, 14), '.atlasv1.', (SAFE, 67)), ('an Atlassian token', 'ATATT3', (SAFE, 180)), ('a Grafana token', 'glsa_', (WORD, 32), '_', (HEX, 8)),
    ('a signed token', 'eyJ', (SAFE, 33), '.eyJ', (SAFE, 60), '.', (SAFE, 43)), ('an address with a password', 'postgres://cook:', (WORD, 16), '@git.example/menu'),
    ('an address with a password', 'https://:', (WORD, 16), '@[::1]/'),
    ('a JSON Web Key', '{"kty": "RSA", "d": "', (SAFE, 86), '"}'), ('an AWS key', 'ABIA', (UPPER, 16)), ('an AWS key', 'ABSK', (WORD, 128)),
    ('an Azure secret', (WORD, 3), '8Q~', (WORD, 34)), ('a GitHub token', 'github_pat_', (WORD, 82)), ('a GitLab token', 'glagent-', (SAFE, 50)), ('a GitLab token', 'GR1348941', (SAFE, 20)),
    ('an OpenAI key', 'sk-', (WORD, 48)), ('an OpenRouter key', 'sk-or-v1-', (HEX, 64)), ('an API key', 'sk-', (HEX, 32)), ('an API key', 'sk-lf-', (HEX, 8), *['-', (HEX, 4)] * 3, '-', (HEX, 12)), ('an xAI key', 'xai-', (WORD, 80)), ('a Groq key', 'gsk_', (WORD, 52)),
    ('a Perplexity key', 'pplx-', (WORD, 48)), ('a Cursor key', 'key_', (HEX, 64)), ('a Replicate token', 'r8_', (WORD, 37)), ('a LangSmith key', 'lsv2_pt_', (HEX, 32), '_', (HEX, 10)),
    ('a Tavily key', 'tvly-dev-', (WORD, 32)), ('a Docker token', 'dckr_oat_', (SAFE, 32)), ('a Mailgun key', 'key-', (HEX, 32)), ('a Mailchimp key', (HEX, 32), '-us21'),
    ('a Brevo key', 'xkeysib-', (HEX, 64), '-', (WORD, 16)), ('a Vault token', 'hvb.', (SAFE, 138)), ('a Doppler token', 'dp.pt.', (WORD, 43)), ('a 1Password token', 'ops_eyJ', (WORD, 250)),
    ('a Tailscale key', 'tskey-auth-', (WORD, 16), '-', (WORD, 32)), ('a Pulumi token', 'pul-', (HEX, 40)), ('a Supabase key', 'sbp_', (HEX, 40)), ('a Supabase key', 'sb_secret_', (SAFE, 31)),
    ('a PlanetScale password', 'pscale_pw_', (SAFE, 43)), ('an Airtable token', 'pat', (WORD, 14), '.', (HEX, 64)), ('a Fly.io token', 'fm2_', (WORD, 200)), ('a Fly.io token', 'fo1_', (SAFE, 42), 'x'),
    ('a crates.io token', 'cio', (WORD, 32)), ('a NuGet key', 'oy2', (LOWER, 43)), ('an Atlassian token', 'ATBB', (WORD, 32)), ('a Grafana token', 'glc_', (WORD, 120)),
    ('a Sentry token', 'sntrys_', (WORD, 120)), ('a New Relic key', 'NRAK-', (UPPER, 27)), ('a Postman key', 'PMAK-', (HEX, 24), '-', (HEX, 34)), ('a Figma token', 'figd_', (SAFE, 40)),
    ('a Linear key', 'lin_api_', (WORD, 40)), ('a Notion token', 'ntn_', (WORD, 46)),
    ('an age key', 'AGE-SECRET-KEY-PQ-1', (UPPER, 90)), ('a JSON Web Key', "{'kty': 'oct', 'k': '", (SAFE, 22), "'}"), ('an AWS key', 'ACCA', (UPPER, 16)),
    *(('a GitLab token', x + '-', (SAFE, 20)) for x in ('gldt', 'glcbt', 'glptt', 'glft', 'glsoat', 'gloas', 'glimt', 'glffct', 'glrtr')), ('a Vault token', 'hvr.', (SAFE, 24)), ('a Doppler token', 'dp.st.dev.', (WORD, 43)), *(('a Doppler token', 'dp.%s.' % x, (WORD, 43)) for x in ('ct', 'sa', 'scim', 'audit')),
    ('a JSON Web Key', '"{\\"kty\\": \\"oct\\", \\"k\\": \\"', (SAFE, 22), '\\"}"'),
    ('a Hugging Face token', 'hf_oauth_', (SAFE, 60)), ('a Brevo key', 'xsmtpsib-', (HEX, 64), '-', (WORD, 16)), ('a PlanetScale password', 'pscale_tkn_', (SAFE, 43)), ('a PlanetScale password', 'pscale_oauth_', (SAFE, 43)),
    ('a Fly.io token', 'fm1a_', (WORD, 200)), ('a Fly.io token', 'fm1r_', (WORD, 200)), ('an Atlassian token', 'ATCTT3', (SAFE, 180)), ('a Grafana token', 'glsa_', (WORD, 32), '_', ('0123456789ABCDEF', 8)),
    *(('a Sentry token', 'sntry%s_' % x, (HEX, 64)) for x in 'uai'), ('a Linear key', 'lin_oauth_', (HEX, 64)), ('a LangSmith key', 'lsv2_sk_', (HEX, 32), '_', (HEX, 10))]


@pytest.mark.parametrize(('text', 'lines'), [
    ('a=\nb\nBlue Heron', (3, 3)), ('<a\nb>\nBlue Heron', (3, 3)), ('\\n%0A&#10;\nBlue Heron', (2, 2)), ('Blue\n\nHeron', (1, 3)), ('a\nBlue %48eron', (2, 2)),
    ('a\nU291cCBhbmQgYnJlYWQgZm9yIEJsdWUg\nSGVyb24=\nb', (2, 3)), ('a\nVTI5MWNDQmhibVFnWW5KbFlXUWdabTl5SUVKc2RX\n\nVWdTR1Z5YjI0PQ==\n', (2, 4)), ('Blue Heron, and Blue Heron', (1, 1)),
    ('U291cCBmb3IgYWxs, \nx\nRm9yIEJsdWUgSGVyb24=, \nx\nU291cCBmb3IgYWxs', (3, 3)), ('bread for all\n\0\nbread for all\nRm9yIEJsdWUgSGVyb24=\n\0', (4, 4))])
def test_a_term_is_named_at_the_lines_where_it_is_written(text, lines):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert [x[:2] for x in pack['hits'](pack['read_as'](text, '\0' in text), [pack['read']('a list', ['Blue Heron'])])] == [lines]


@pytest.mark.parametrize('text', ['Ospreys are birds. 0sprey', 'Osprey\n0sprey', '0sprey and Osprey', 'seaosprey 05prey'])
def test_digits_for_letters_are_found_beside_the_word_itself(text):
    assert _rules(text, ['Osprey'], before='Osprey') == [('terms', 1 + text.count('\n'))]


@pytest.mark.parametrize(('term', 'text', 'data'), [
    ('Robin', 'getRobinId', None), ('Wren', 'getWrenId', None), ('Wren', None, 'xwRenx, xWrenx'), ('Jay', None, 'getJayId'), ('Wren', 'w-r-e-n', None), ('Jay', None, 'j-a-y'), ('Starling', '5tar ling', None),
    ('Sparrow', '5parrow, spar row', None), ('Sparrow', None, 'x5parrow, spar row'), ('Starling', 'getStarling2', None)])
def test_a_term_needs_so_many_letters_for_each_other_spelling(term, text, data):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['hits'](pack['read_as'](text or data), [pack['read']('a list', [term])]))) == bool(text)


@pytest.mark.parametrize(('term', 'text', 'found'), [
    ('Robin', '\1Robin\2', True), ('Robin', '\1robin\2', True), ('Robin', 'R-o-b-i-n', False), ('Robin', 'getRobinId', False), ('Osprey', 'O-s-p-r-e-y', True), ('Osprey', 'getOspreyId', True),
    ('Osprey', 'T3NwcmV5IGFuZCBPc3ByZXk=', True), ('Osprey', '\1Ospreys', True), ('Osprey', '\1Os%70rey+soup\2', True), ('Robin', 'Um9iaW4gYW5kIFJvYmlu', True),
    ('Heron Bay', '\1Gr&#252;ne [(Her) 20 (on Ba) -1.5 (y)] TJ', True), ('Heron Bay', 'x\0<4865726f6e20426179> Tj', True)])
def test_in_data_only_a_longer_term_is_looked_for_in_other_spellings(term, text, found):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['hits'](pack['read_as'](text, True), [pack['read']('a list', [term])]))) == found


@pytest.mark.parametrize('text', [
    'https://git.example/?a=1&q=F5%20Kitchen', 'q%3DF5%20Kitchen', 'q%253DF5%2520Kitchen', '<b a=F5&#32;Kitchen>', 'q=F5 <b>Kit</b>chen', '{"a": "b\\u003dF5\\u0020Kitchen"}', 'a&equals;F5&nbsp;Kitchen', 'a\nq=F5%20\nKitchen\nb',
    'q=%46%35%20Kitchen', 'q=\\x46\\x35 Kit\\x63hen', '50%25F5%20Kitchen', 'id=4635204b69746368656e', 'id=3DRjUgS2l0Y2hlbg==', 'data:x;base64,46 35 20 4b 69 74 63 68 65 6e', 'a.70,53,32,75,105,116,99,104,101,110.',
    '\\tRjUgS2l0Y2hlbg==', '-RjUgS2l0', 'a/b/RgA1ACAASwBpAHQAYwBoAGUAbgA='])
def test_a_term_that_looks_like_a_part_of_what_is_before_it_is_found(text):
    pack, line = ext.find('disclosure', folder('disclosure')).checks.__globals__, 1 + text.startswith('a\n')
    lists = [pack['read']('a list', ['F5 Kitchen' if text != '-RjUgS2l0' else 'F5 Kit'])]
    assert [x[:2] for x in pack['hits'](pack['read_as'](text), lists)] == [(line, 2 * line - 1)]


@pytest.mark.parametrize(('text', 'term'), [('a=1&section%20nine', 'Section Nine'), ('{"a": "b=\\nosprey"}', 'Osprey'), ('v=66,108,117,101,32,72,101,114,111,110', 'Blue Heron'), ('x=\nblue%20heron', 'Blue Heron')])
def test_a_term_behind_a_sign_that_could_mean_more_is_found(text, term):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert list(pack['hits'](pack['read_as'](text), [pack['read']('a list', [term])]))


@pytest.mark.parametrize(('before', 'after'), [('The soup is Blue=20=\nand\n', 'The soup is Blue=20=\nHeron\n'), ('=4F=\nsoup and\nBlue=\nleek\n', '=4F=\nsprey and\nBlue=\nleek\n'),
    ('Salt=20=\nand=20=\nBlue=20=\nsoup\n', 'Salt=20=\nand=20=\nBlue=20=\nHeron\n')])
def test_a_term_whose_end_came_later_is_new(before, after):
    """In a mail, a word goes on in the next line, and the line where it starts was there before."""
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron', 'Osprey'], 'required': False})))
    assert len(checks(Input('change', (Part('a.eml', after, before=before),))).findings) == 1
    assert not checks(Input('change', (Part('a.eml', after + 'Soup\n', before=after),))).findings


@pytest.mark.parametrize(('asks', 'who', 'wrong'), [
    ('zone:+0000', 'A Cook <cook@home.example> +0900', 1), ('zone:+0000', 'A Cook <cook@home.example> +0000', 0),
    ('author:.*@kitchen.example>', 'A Cook <cook@home.example> +0000', 1), ('author:.*@kitchen.example>', 'A Cook <cook@kitchen.example> +0900', 0),
    ('author:.*@kitchen.example>', 'A Cook <cook@kitchen.example>', 0), ('heron', 'A Cook <cook@home.example> +0900', None)])
def test_a_list_can_ask_for_the_people_or_the_time_zones_alone(asks, who, wrong):
    checks = {c.name: c for c in ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': [asks], 'required': False})}
    assert ('disclosure.people' in checks) is (wrong is not None)
    assert len(compile_plan(all_(*checks.values()))(Input('commits', (Part('commit 1', who, 'person'),), to='x')).findings) == (wrong or 0)


def _lines(data):
    return base64.encodebytes(data).decode()


ENCODERS = {
    'address': urllib.parse.quote, 'form': urllib.parse.quote_plus, 'page': lambda s: '<img alt="%s">' % html.escape(s), 'numbers': lambda s: ''.join('&#%d;' % ord(x) for x in s),
    'mail': lambda s: quopri.encodestring(s.encode()).decode(), 'base64': lambda s: _lines(s.encode()), 'string': lambda s: json.dumps(_lines(s.encode())), 'json': json.dumps,
    'short lines': lambda s: '"%s"' % '"\n + "'.join(re.findall('.{1,60}', base64.urlsafe_b64encode(s.encode()).decode())), 'gzip': lambda s: _lines(gzip.compress(s.encode())),
    'zlib': lambda s: 'soup/' + base64.b64encode(zlib.compress(s.encode())).decode(), 'UTF-16': lambda s: _lines(s.encode('utf-16-le')), 'hex': lambda s: s.encode().hex(),
    'bytes': lambda s: ', '.join('0x%02x' % x for x in s.encode()), 'tens': lambda s: str([*s.encode()]) if s.isascii() else s, 'code': lambda s: ''.join('\\x%02x' % x for x in s.encode()),
    'units': lambda s: ''.join('\\u%04x' % ord(x) for x in s)}


def test_a_term_is_found_in_whatever_it_is_packed():
    rng, pack = random.Random(4), ext.find('disclosure', folder('disclosure')).checks.__globals__
    ways = {'Blue Heron': ('Blue Heron', 'blue-heron', 'getBlueHeronId', 'Blue <b>Heron</b>'), 'Osprey': ('Osprey', 'OSPREY'), 'Gr\u00fcne \u00c4pfel': ('Gr\u00fcne \u00c4pfel', 'gruene-aepfel')}
    words = ['soup', 'for the', 'x1', 'caf\u00e9', '\u3053\u308c', 'salt,', '(bread)', '"leek"', 'a = 1', "it's"]
    for _ in range(3000):
        term = rng.choice(list(ways))
        text, path = rng.choice(ways[term]), []
        for _ in range(rng.randrange(1, 4)):
            path.append(rng.choice(list(ENCODERS)))
            text = ENCODERS[path[-1]]('%s %s, %s' % (rng.choice(words), text, rng.choice(words)))
        assert list(pack['hits'](pack['read_as'](pack['even']('%s\n%s\n' % (rng.choice(words), text))), [pack['read']('a list', [term])])), (path, text)


# where a key usually stands
AROUND = ['key = "%s"', "KEY='%s'", 'export TOKEN=%s && run', 'token: %s', '{"a": "{\\"token\\":\\"%s\\"}"}', '<Token>%s</Token>', '<!--%s-->', 'https://git.example/x?token=%s&a=1', 'https://cook:%s@git.example/a',
          'curl -H "Authorization: Bearer %s" https://git.example', 'run --token %s', '- `%s`', '**%s**', '_%s_', '| a | %s |', '(%s)', 'The key is %s.', 'Server=x;Key=%s;Db=y', '"a\\n%s\\r\\n"',
          '//git.example/:_authToken=%s', '&quot;%s&quot;', 'token%%3D%s%%26a', '${TOKEN:-%s}', "b'%s'", '\u201c%s\u201d', 'a\xa0%s\xa0b', '\u9375%s\u3067\u3059']


def test_each_kind_of_key_is_found():
    """Also right behind a letter, but not where its start is the end of a word."""
    rng, pack = random.Random(3), ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert {x for x, _, _ in pack['keys'].__globals__['ROWS']} == {x for x, *_ in SHAPES}
    for what, *shape in SHAPES:
        key = ''.join(x if isinstance(x, str) else ''.join(rng.choice(x[0]) for _ in range(x[1])) for x in shape)
        for text, line in ((key, 1), ('a\nit = <%s>\n' % key, 2), ('a\n\n' + base64.b64encode(b'it is ' + key.encode()).decode(), 3), *((x % key, 1) for x in AROUND)):
            assert (line, what) in {(first, x) for first, _, x, _ in pack['keys'](pack['read_as'](text))}, (what, text)
        if what not in ('a private key', 'an address with a password'):
            alone = shape[0] in ('SK', 'eyJ', 'SG.', 'ABSK', 'key_', 'key-', 'r8_', 'cio', 'oy2', 'ATBB') or str(shape[0]).startswith('dp.') or shape[-1] == '-us21' or key.startswith('sk-') and 'T3BlbkFJ' not in key
            assert bool(list(pack['keys'](pack['read_as']('https://git.example/bot%s,' % key)))) != alone, key


SIXTY = '0a1b2c3d4e5f6789' * 4
FORTY = 'a1B2/c3D4+e5F6g7' + 'H8i9J0k1L2m3N4o5P6q7R8s9'


@pytest.mark.parametrize(('text', 'found'), [
    ('https://api.telegram.org/bot5820473916:' + 'AAa1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q/sendMessage', True), ('x = 258204739165820:' + 'AAa1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q', False),
    ('https://canary.discord.com/api/v10/webhooks/582047391658204739/' + FORTY.replace('/', '-').replace('+', '_') * 2, True),
    ('<SecretAccessKey>%s</SecretAccessKey>' % FORTY, True), ('secretKey := "%s"' % FORTY, True), ('os.environ["AWS_SECRET_ACCESS_KEY"] = \'%s\'' % FORTY, True), ('Secret access key: ' + FORTY, True),
    ('{\\"SecretAccessKey\\":\\"%s\\"}' % FORTY, True), ('${AWS_SECRET_ACCESS_KEY:-%s}' % FORTY, True), ('["AWS_SECRET_ACCESS_KEY", "%s"]' % FORTY, True), ('secretKey' + FORTY, False),
    ('secret key ' + 'a1B2' * 11, False), ('/'.join(('secret_key', FORTY)), False),
    ('the task-ant-colony-optimization-of-a-kitchen', False), ('a desk-admin-with-3-drawers-and-9-boxes-for-salt-and-leek', False),
    ('cache_key_' + SIXTY, False), ('the-key-' + SIXTY[:32], False), ('sk-%s-and-more' % ('a1B2c3D4e5' * 4), False), ('sb' + '_secret_%s-key.txt' % ('a1B2c3D4e5' * 3), True), ('gl' + 'pat-%s-key.txt' % ('a1B2c3D4e5' * 2), True)])
def test_a_key_in_a_form_of_its_own(text, found):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['keys'](pack['read_as'](text)))) == found


@pytest.mark.parametrize(('password', 'found'), [
    ('Soup-secret-49!', True), ('s0upbre4d', True), ('s0up%40bre4dxyz9', True), ('s0up$bre4dxyz9', True), ('heronheron12', True), ('Passw0rd2024!xK', True),
    ('password', False), ('password123', False), ('my-secret-pw', False), ('YOUR_PASSWORD', False), ('$PASSWORD', False), ('${PASSWORD}', False), ('soupandbread', False), ('postgres', False), ('%(password)s', False), ('%MENU_DB%', False), ('%MENU_DB', True),
    ('aaaaaaaa1', False), ('********', False), ('xxxx-xxxx-1', False), ('changemechange', False), ('mypassphrase1', True),
    ('x' * 26 + 'Ab1#cd', True), ('change-me-' * 6 + 'Ab1#cd', True), ('passwordpasswd' * 3 + 'Ab1#cd', True)])
def test_what_is_a_password_in_an_address(password, found):
    pack, start = ext.find('disclosure', folder('disclosure')).checks.__globals__, time.perf_counter()
    for before in ('postgres://cook', 'https://', 'redis://' + 'c' * 90):
        assert bool(list(pack['keys'](pack['read_as']('%s:%s@db.git.example/menu' % (before, password))))) == found
    assert time.perf_counter() - start < 1              # a long row of such words can be divided in very many ways


@pytest.mark.parametrize('text', [
    '("%s", "%s")' % (BEGIN % '', END), 'Copy it from %s to the end of the file.' % BEGIN % '', '%s\n%s' % (BEGIN % '', END),
    'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9' + '.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.' + 'SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV' + '_adQssw5c',
    'AccountKey=' + 'Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1' + 'OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=='])
def test_what_only_shows_how_a_key_looks_is_none(text):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert not list(pack['keys'](pack['read_as'](text)))


@pytest.mark.parametrize(('parts', 'names'), [
    ((Part('a.zip', 'Menus', commit='a' * 40), Part('a.zip/blue heron.md', 'Leek', commit='a' * 40)), 1),
    ((Part('a.zip', 'Menus', before='', commit='a' * 40), Part('a.zip/blue heron.md', 'Leek', before='Leek', commit='a' * 40), Part('a.zip/blue heron.md', '', commit='a' * 40)), 1),
    ((Part('a.zip', 'Menus', before='', commit='a' * 40), Part('a.zip/blue heron.md', '', before='Leek', commit='a' * 40)), 0)])
def test_the_name_of_a_file_in_an_archive_is_a_name(parts, names):
    """Where the archive had it before, or has it no more, it is nothing new."""
    report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))(Input('commits', parts))
    assert [(f.rule, f.hides) for f in report.findings] == [('disclosure.terms', 'a.zip/blue heron.md')] * names


def test_what_is_packed_in_a_text_stays_small():
    pack, data = ext.find('disclosure', folder('disclosure')).checks.__globals__, bytes(30_000_000)
    for _ in range(3):
        data = b' '.join([base64.b64encode(zlib.compress(data, 9))] * 13)
    start = time.perf_counter()
    read = pack['read_as'](data.decode())
    assert time.perf_counter() - start < 5 and sum(len(t.text) for t in read) < 30_000_000 and any(t.sealed for t in read)


def test_much_of_one_kind_takes_no_long_time():
    plan = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))
    for unit, count in (('GET https://git.example/blue-heron/ 200\n', 10_000), ('secret_access_key' + ' ' * 200_000, 1), ('ab ' * 100_000, 1), ('<', 300_000), (BEGIN % '', 9000),
                        ('66, 108, ', 60_000), ('/eJw', 250_000), ('/iVBORw0' * 750 + ';', 160), ('/eJxTyklNz', 100_000), ('<' + 'a' * 1_000_000, 1), ('<a:', 300_000), ('<' + 'a-' * 900, 500), (BEGIN % '' + 'Comment: x ' * 90_000, 1)):
        start = time.perf_counter()
        report = plan(Input('message', (Part('reply', unit * count, 'message'),)))
        assert time.perf_counter() - start < 4 and len(report.findings) == count * ('heron' in unit), unit[:40]


def _held(data):
    return base64.b64encode(data).decode()


BIRD = b'Leek soup for Blue Heron.'


@pytest.mark.parametrize('text', [
    ('A/' + _held(gzip.compress(b'Leek', mtime=0)).rstrip('=')) * 20_000 + 'A/' + _held(gzip.compress(BIRD, mtime=0)), _held(gzip.compress(b'Leek') + gzip.compress(BIRD)),
    _held(gzip.compress(b'Leek') * 20_000 + zlib.compress(BIRD)), _held(gzip.compress(b'Leek') + BIRD), _held(zlib.compress(BIRD)[2:-4]), _held(b'x^2 and ' + BIRD),
    'A/' + _held(gzip.compress(b'Leek') * 3 + gzip.compress(BIRD)), _held(b'\xff\xfe\xfd' * 9 + BIRD), _held(gzip.compress(b'\x89PNG' + bytes(range(128, 256)) + BIRD))],
    ids=['many', 'two', 'many in one', 'and a text', 'deflate', 'no zlib', 'four in a folder', 'among others', 'in a picture'])
def test_each_piece_of_what_is_packed_is_read(text):
    start, checks = time.perf_counter(), ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})
    report = compile_plan(all_(*checks))(Input('message', (Part('reply', text, 'message'),)))
    assert [f.rule for f in report.findings] == ['disclosure.terms'] and not report.errors and time.perf_counter() - start < 4


# a piece starts at every 12th byte, and each goes on for long before it breaks
ENDLESS = _held((b'\xff\xff\xffx\x9c\0' + (60_000).to_bytes(2, 'little') + (5535).to_bytes(2, 'little') + b'\1\1') * 50_000)


@pytest.mark.parametrize(('text', 'cut'), [(_held(zlib.compress(bytes(9_000_000))), True), (_held(zlib.compress(bytes(900_000))), False), (ENDLESS, True)])
def test_what_is_too_much_to_read_is_no_pass(text, cut):
    start, checks = time.perf_counter(), ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False, 'seen': ['seen.md']})
    for i in (Input('message', (Part('reply', text, 'message'), Part('b', 'Blue Heron', 'message'))), Input('change', (Part('a.md', text), Part('b', 'Blue Heron')))):
        report = compile_plan(all_(*checks))(i)         # the term counts all the same
        assert [f.where for f in report.findings] == ['b'] and [name for name, _ in report.errors] == ['disclosure.keys', 'disclosure.terms'] * cut
    for name in ('a.md', 'seen.md'):
        report = compile_plan(all_(*checks))(Input('commits', (Part(name, text),), to='x'))
        assert [f.rule for f in report.findings] == ['disclosure.unread'] * (cut and name == 'a.md') and not report.errors
    assert time.perf_counter() - start < 8


def test_what_is_packed_too_often_is_no_pass():
    pack, text = ext.find('disclosure', folder('disclosure')).checks.__globals__, 'Soup for Blue Heron'
    for deep in range(1, 13):
        text = base64.b64encode(text.encode()).decode()
        read = pack['read_as'](text)
        assert (bool(list(pack['hits'](read, [pack['read']('a list', ['Blue Heron'])]))), any(t.sealed for t in read)) == (deep < 10, deep > 9), deep


def test_a_text_that_is_packed_too_often_line_by_line_is_named():
    data = b'soup'
    for deep in range(1, 12):
        data = base64.encodebytes(b'For the soup and the bread of the kitchen, ' + data)
        assert [f[0] for f in _rules(data.decode(), ['Blue Heron'], surface='commits')] == ['unread'] * (deep > 9), deep


@pytest.mark.parametrize('sign', '+-')
def test_a_patch_of_base64_is_read_without_its_signs(sign):
    said = ''.join(random.Random(3).choices(string.ascii_letters, k=300)) + ' For the Blue Heron and the soup'
    for packed in (base64.encodebytes(said.encode()), base64.encodebytes(zlib.compress(said.encode()))):
        patch = ''.join('%s%s\n' % (sign, x) for x in packed.decode().splitlines())
        for text in (patch, '@@ -0,0 +1,6 @@\n' + patch, patch + ' Rice\n', patch + 'Thanks\n', 'Soup\n' + patch, '-Rice\n+Leek\n' + patch, 'x' * 76 + '.\n' + patch):
            assert [rule for rule, _ in _rules(text, ['Blue Heron'])] == ['terms'], text


def test_base64_can_have_a_plus_at_the_start_of_two_lines():
    """There it is no sign of a patch, or what is packed in it could not be unpacked."""
    some = random.Random(2)
    there = {True: 0, False: 0}
    for n in range(400):
        size = some.choice((600, 900))
        packed = base64.encodebytes(zlib.compress(('For the Blue Heron ' + ''.join(some.choices(string.ascii_letters, k=size))).encode(), 9)).decode()
        there[bool(re.search('^[+].*\n[+]', packed, re.M))] += 1
        assert _rules(packed, ['Blue Heron']) == [('terms', 1)], packed
    assert there[True] > 0


@pytest.mark.parametrize('end', [0, 1, 2, 31])
def test_a_large_file_in_base64_takes_no_long_time(end):
    text, start = base64.encodebytes(random.Random(1).randbytes(570_000 + end)).decode(), time.perf_counter()
    assert _rules(text, ['Blue Heron']) == [] and time.perf_counter() - start < 4


@pytest.mark.parametrize('text', [
    '{"a": 0.3333333333333333, "b": 0.3333333333333333}\n', 'a = 0.3333333333333333\nb = 0.3333333333333333\n', 'x = (x & 0x3333333333333333) + ((x >> 2) & 0x3333333333333333);\n', '3' * 9_000, '33 ' * 3_000,
    '0x33, ' * 2_000, ('33 ' * 16 + '\n') * 200, '%s\n' % ('3' * 63 + 'd') * 200, 'MzMz' * 2_000, '\\x33' * 2_000, 'Qk' + 'MzMz' * 9_000])
def test_a_row_of_the_same_sign_is_no_text_in_a_text(text):
    """On the base 16, a row of 3s is a row of 3s again."""
    start = time.perf_counter()
    assert _rules(text, ['Blue Heron'], surface='commits') == [] and time.perf_counter() - start < 1


@pytest.mark.parametrize(('text', 'found'), [
    ('https://cook:%s@api.kitchen.dev' % '3000?soupBread', True), ('http://localhost:3000?email=cook@soup.dev', False), ('https://api.kitchen.dev:8443?user=cook@soup.dev', False), *(('https://cook:%s@api.kitchen.dev' % x, True) for x in ('3000soup?Bread', '3000#Soup=1', '3000?Soup=1', 'S0up@Br3ad?x=4nd')), ('http://[::1]:3000#user=cook@soup.dev', False),
    *(('postgres://cook:%s@db.kitchen.dev/menu' % x, False) for x in ('passphrase', 'passwordhere', 'APIKEYHERE', 'my_passwort', 'anonymous')), ('postgres://cook:%s@db.kitchen.dev/menu' % 'adminPassword', True),
    ('postgres://cook:postgres@localhost.localdomain/menu', False)])
def test_what_is_no_password_in_an_address(text, found):
    assert _rules(text) == [('keys', 1)] * found


def test_a_password_ends_before_what_an_address_asks_for():
    text = 'postgres://cook:%s@db.kitchen.dev?application_name=cook@laptop' % PASSED
    assert _rules(text) == [('keys', 1)] and not _rules(text, samples=[PASSED])
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert [said for *_, said in pack['keys'](pack['read_as'](text))] == [PASSED]
    for short in ('%s', 'soup', 'S0up!'):               # which is no password that counts, whatever follows
        assert not _rules(text.replace(PASSED, short)), short


def test_a_long_password_of_usual_words_takes_no_long_time():
    start = time.perf_counter()
    for words in ('the_new_old_', 'my-', 'pg_', 'userkey'):
        text = ('https://cook:%s@db.kitchen.dev/\n' % ('newuserkey_' + words * (3_900 // len(words)) + 'zz')) * 30
        assert len(_rules(text)) == 30, words
    assert time.perf_counter() - start < 5


def test_a_picture_or_a_broken_file_after_the_name_of_a_folder_is_named():
    pack, junk = ext.find('disclosure', folder('disclosure')).checks.__globals__, bytes(range(128, 256))
    for data, sealed in ((b'\x89PNG' + junk, True), (b'\x1f\x8b\x08' + junk, True), (b'x\x9c' + junk, False), (b'\x89PNG' + junk[:90], False)):
        assert any(t.sealed for t in pack['read_as']('files/' + _held(data))) == sealed


def test_what_was_there_before_costs_little():
    """An archive of many pages, a picture in many lines, and very many keys: none of it is prepared again for each of them."""
    start, checks = time.perf_counter(), ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})
    page, old = '<p>Soup %d</p>\n<footer>Blue Heron</footer>\n' + '<p>salt</p>\n' * 20, base64.encodebytes(b'\x89PNG' + random.Random(1).randbytes(1_500_000)).decode()
    before = ''.join(page % n for n in range(2_000))
    pages = Input('commits', tuple(Part('site.zip/%d.html' % n, page % n, before=before) for n in range(2_000)), to='x')
    icon = Input('commits', (Part('a.svg', '<image href="data:image/png;base64,%s"/>' % old[:700_000], before='<image href="data:image/png;base64,%s"/>' % old),), to='x')
    for i, rules in ((pages, []), (icon, ['disclosure.unread'])):
        report = compile_plan(all_(*checks))(i)
        assert [f.rule for f in report.findings] == rules and not report.errors
    some = 'a1B2c3D4e5F6g7H8i9J0 '
    for text in (('Private-Lines: 8 ' + some) * 9_000, '----BEGIN PRIVATE' + (' KEY----' + some) * 9_000):
        assert compile_plan(all_(*checks))(Input('message', (Part('reply', text, 'message'),))).findings
        assert compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False, 'samples': ['made up']})))(Input('message', (Part('reply', text, 'message'),))).findings
    assert time.perf_counter() - start < 20


@pytest.mark.parametrize('term', ['Blue Heron', 'Osprey', 'Wren', '\u0447\u0430\u0439\u043a\u0430', 'Gr\xfcne \xc4pfel', '\u9752\u9dfa', 're:osp[a-r]ey', 're:\u9752[\u9d00-\u9dff]'])
def test_a_term_among_other_data_is_found_in_utf_16(term):
    """Most of what other data gives in that code is no word, so only a term in a script without capitals is looked for in all of it."""
    pack, rng = ext.find('disclosure', folder('disclosure')).checks.__globals__, random.Random(6)
    word = {'re:osp[a-r]ey': 'Osprey', 're:\u9752[\u9d00-\u9dff]': '\u9752\u9dfa'}.get(term, term)
    for n in range(24):
        junk = [rng.randbytes(rng.choice((40, 3001))) for _ in range(2)]
        for some in (word.encode(('utf-16-le', 'utf-16-be')[n % 2]), b''):
            found = []
            for kind, text in repository._readings(b'\xff\0\xfe' + junk[0] + b'\0\0' + some + b'\0\0' + junk[1]):
                text = pack['even'](text)
                found += [text.split('\n')[first - 1] for first, *_ in pack['hits'](pack['read_as'](text, kind == 'data'), [pack['read']('a list', [term])])]
            assert not some and not found or any(word in line for line in found), n


def test_what_was_found_holds_though_the_rest_breaks(monkeypatch):
    pack = ext.find('disclosure', folder('disclosure'))
    read = pack.checks.__globals__['read_as']
    monkeypatch.setitem(pack.checks.__globals__, 'read_as', lambda text, data=False: read(text, data) if text != 'broken' else 1 / 0)
    text = Input('message', (Part('a', 'Blue Heron, gh' + 'p_a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8', 'message'), Part('b', 'broken', 'message'), Part('c', 'Blue Heron', 'message')))
    for _ in range(2):
        report = compile_plan(all_(*ext.checks_of(pack, {'terms': ['Blue Heron'], 'required': False})))(text)
        assert [(f.rule, f.where) for f in report.findings] == [('disclosure.keys', 'a'), ('disclosure.terms', 'a')]
        assert [name for name, _ in report.errors] == ['disclosure.keys', 'disclosure.terms'] and report.outcome() == 'fail'


@pytest.mark.parametrize(('to', 'terms', 'level'), [('git.example/kitchen/menus', ['Blue Heron', 'private:kitchen/recipes'], 3), ('git.example/kitchen/recipes', ['Blue Heron', 'private:kitchen/recipes'], 1),
                                                    ('git.example/kitchen/recipes', [], 3), ('git.example/kitchen/recipes', ['zone:+0000'], 3)])
def test_what_nobody_could_read_is_named_once(to, terms, level):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': terms, 'required': False})
    parts = (Part('a.bin', 'x\0', 'data'), Part('menu.md', 'data:x/y;base64,' + base64.b64encode(bytes(range(128, 256))).decode()))
    findings = compile_plan(all_(*checks))(Input('commits', parts, to=to, unread=('film.mp4',))).findings
    assert [(f.where, f.rule, f.level) for f in findings] == [(x, 'disclosure.unread', level) for x in ('a.bin', 'film.mp4', 'menu.md')]
    assert all(len(f.why) <= 200 and len(f.fix) <= 200 for f in findings)


def test_a_line_of_a_pattern_is_one_in_what_is_packed_too():
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    some = [pack['read']('a list', ['re:^hx-1$', 're:soup.stew'])]
    for text, found in (('soup\nhx-1\nbread', True), ('soup hx-1\nbread', False), ('soup stew', True), ('soup\nstew', False), ('hx-1', True)):
        packed = 'a\n' + base64.b64encode(text.encode()).decode()
        assert [x[:2] for x in pack['hits'](pack['read_as'](packed), some)] == [(2, 2)] * found, text
        assert bool(list(pack['hits'](pack['read_as'](text), some))) == found


def test_a_finding_of_disclosure_hides_the_term_unless_it_may_show_it():
    text = Input('change', (Part('soup/blue-heron.md', 'Add\nBLUE HERON soup\n'), Part('menu.md', 'blue heron\n')), unread=('blue heron.png',))
    pack = ext.find('disclosure', folder('disclosure'))
    hidden, shown = (compile_plan(all_(*ext.checks_of(pack, {'terms': ['egret', 'blue heron'], 'required': False, 'show': show})))(text).findings for show in (False, True))
    assert {(f.where, f.line) for f in shown} == {('soup/blue-heron.md', 0), ('blue heron.png', 0), ('soup/blue-heron.md', 2), ('menu.md', 1)}
    assert {f.line for f in hidden} == {0, 1, 2} and {f.where for f in hidden} == {'menu.md', 'a place whose name holds a listed term or a key'}
    assert {f.hides for f in hidden} == {'', 'soup/blue-heron.md', 'blue heron.png'} and {f.hides for f in shown} == {''}
    assert 'heron' not in str([(f.where, f.why, f.fix) for f in hidden]).lower() and all('settings.terms, line 2' in f.why for f in hidden)
    assert all('heron"' in f.why.lower() for f in shown)
    assert {(f.where == 'menu.md', f.line, f.fix) for f in hidden} == {
        (False, 0, 'rename the file'), (True, 1, 'say it in words that point at nothing private'), (False, 2, 'say it in words that point at nothing private')}


@pytest.mark.parametrize('show', [False, True])
def test_a_key_is_not_quoted_and_is_to_be_revoked(show):
    key = 'gh' + 'p_' + 'a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8'
    text = Input('commits', (Part(key + '.md', 'x', commit='1a2b3c4d5e'), Part('menu.md', '\n' + key, commit='1a2b3c4d5e'), Part('commit 1a2b3c4d5', key, 'commit', commit='1a2b3c4d5e'),
                             Part('branch', key, 'branch')), to='x')
    findings = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False, 'show': show})))(text).findings
    somewhere = 'a place whose name holds a listed term or a key'
    assert {(f.where, f.line) for f in findings} == {(somewhere + ' in commit 1a2b3c4d5', 0), ('menu.md in commit 1a2b3c4d5', 2), ('commit 1a2b3c4d5', 1), ('branch', 1)}
    assert key not in str([(f.where, f.why, f.fix) for f in findings]) and {f.fix.split(',')[0] for f in findings} == {'take it out'}
    assert {f.hides for f in findings} == {'', key + '.md', key}


@pytest.fixture
def kitchen(tmp_path, monkeypatch):
    """A repository whose hook is `disclosure`, with a private list, and git in it."""
    def git(*args):
        who = ['-c', 'user.name=A Cook', '-c', 'user.email=cook@kitchen.example', '-c', 'commit.gpgsign=false']
        return subprocess.run(['git', '-C', str(tmp_path / 'shop'), *who, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()

    env = {**os.environ, 'TZ': 'UTC', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(tmp_path / 'shop')], check=True, env=env)
    subprocess.run(['git', 'init', '-q', '--bare', str(tmp_path / 'there')], check=True, env=env)
    (tmp_path / 'verifier.toml').write_text(
        '[pack.disclosure]\npath = "disclosure"\n[suite.pre-push]\nall = ["disclosure"]\n')
    (tmp_path / 'disclosure').symlink_to(folder('disclosure'))
    (tmp_path / 'list.txt').write_text('blue heron\nzone:+0000\nauthor:.* <.*@kitchen\\.example>\n')
    monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / 'list.txt'))
    git.root = tmp_path / 'shop'
    return git


def push(git, capsys, monkeypatch, *more, ref='refs/heads/main'):
    there = str(git.root.parent / 'there')
    monkeypatch.setattr('sys.stdin', io.StringIO('%s %s %s %s\n' % (ref, git('rev-parse', ref), ref, '0' * 40)))
    code = cli.main(['--root', str(git.root), '--config', str(git.root.parent), 'run', 'pre-push', *more, '--push', 'origin', there])
    said = capsys.readouterr()
    return code, said.out + said.err


def test_a_push_is_refused_for_what_only_a_commit_on_its_way_holds(kitchen, capsys, monkeypatch):
    for text in ('Soup.\n', 'Soup.\nFor Blue Heron.\n', 'Soup.\n'):
        (kitchen.root / 'menu.md').write_text(text)
        kitchen('add', '-A')
        kitchen('commit', '-qm', 'Change the menu')
    code, said = push(kitchen, capsys, monkeypatch)
    at = kitchen('rev-parse', 'HEAD~1')[:9]
    assert code == 1 and 'menu.md in commit %s:2' % at in said and 'list 1, line 1' in said and 'heron' not in said.lower()
    kitchen('reset', '-q', '--soft', 'HEAD~2')
    assert push(kitchen, capsys, monkeypatch)[0] == 0


@pytest.mark.parametrize('form', ['text', 'json'])
def test_nothing_that_the_command_says_names_a_hidden_file(kitchen, capsys, monkeypatch, form):
    monkeypatch.setattr(repository, 'SENT', 100)
    (kitchen.root / 'blue heron \u00e9.bin').write_bytes(bytes(200))
    kitchen('add', '-A')
    kitchen('commit', '-qm', 'Add a picture')
    code, said = push(kitchen, capsys, monkeypatch, '--format', form)
    assert code == 1 and 'heron' not in said and '(hidden)' in said and 'nobody could look' in said


def test_no_other_check_names_a_branch_with_a_term(kitchen, capsys, monkeypatch):
    (kitchen.root.parent / 'verifier.toml').write_text('[pack.disclosure]\npath = "disclosure"\n[pack.git-safety]\npath = "git-safety"\n'
                                                       '[pack.git-safety.settings]\nprotected = ["blue-heron"]\n[suite.pre-push]\nall = ["disclosure", "git-safety"]\n')
    (kitchen.root.parent / 'git-safety').symlink_to(folder('git-safety'))
    kitchen('commit', '-q', '--allow-empty', '-m', 'x')
    monkeypatch.setattr('sys.stdin', io.StringIO('x %s refs/heads/blue-heron %s\n' % (kitchen('rev-parse', 'HEAD'), 'ab' * 20)))
    code = cli.main(['--root', str(kitchen.root), '--config', str(kitchen.root.parent), 'run', 'pre-push', '--push', 'x', str(kitchen.root.parent / 'there')])
    said = ''.join(capsys.readouterr())
    assert code == 1 and 'git-safety' in said and 'refs/heads/(hidden)' in said and 'heron' not in said


def test_many_names_are_hidden_fast():
    names = ['%s-heron/%d.md' % (color, n) for color in ('blue', 'red', 'green', 'white') for n in range(2000)]
    start = time.perf_counter()
    report, _ = output.without_hidden(Report(findings=[Finding('t.x', 'a place', 'x', hides=name) for name in names] + [Finding('t.y', names[-1], 'x')]))
    assert {f.where for f in report.findings} == {'a place', '(hidden)'} and time.perf_counter() - start < 2


def _rules(text, terms=(), before=None, surface='message', **settings):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': [*terms], 'required': False, **settings})
    return [(f.rule.split('.')[1], f.line) for f in compile_plan(all_(*checks))(Input(surface, (Part('a.txt', text, before=before),))).findings]


@pytest.mark.parametrize(('host', 'real'), [('db.kitchen.dev', True), ('db.prod.internal:5432', True), ('10.0.0.5', True), ('db', False), ('localhost', False), ('menu.localhost', False), ('127.0.0.1', False),
                                            ('0.0.0.0:5432', False), ('db.kitchen.example', False), ('example.com', False), ('host.docker.internal', False), ('menu.svc.cluster.local', False),
                                            ('db.kitchen.dev.', True), ('db.kitchen.dev\u306b', True), ('\u6599\u7406.\u65e5\u672c', True), ('db.my-example.com', True), ('127.0.0.1.kitchen.dev', True), ('db.kitchen.example.', False), ('db.kitchen.example\u306b', False),
                                            ('127.0.0.1.', False), ('127.0.0.1\u306b', False), ('menu.localhost.', False),
                                            ('[2a01:4f8:c0c::5]', True), ('[2a01:4f8:c0c::5]:5432', True), ('[::ffff:10.0.0.5]', True), ('[fe80::5%eth0]', True), ('[::1]', False), ('[::1]:5432', False), ('[::]', False), ('[::ffff:127.0.0.1]', False),
                                            ('db.kitchen.dev?application_name=cook@laptop', True), ('localhost?application_name=cook@laptop.kitchen.dev', False)])
def test_a_usual_password_is_a_real_one_at_a_real_server(host, real):
    for word in ('postgres', 'rootpassword', 'admin' + '123', 'soupandbread'):
        for text in ('postgres://cook:%s@%s/menu', 'It is postgres://cook:%s@%s'):
            assert _rules(text % (word, host)) == [('keys', 1)] * real, (word, text)
    for word in ('password', 'my-secret-password', 'GITLAB_TOKEN', 'GITHUB_PAT', 'accesskey', 'yourpassword', 'token1234', '[password]', 'x-oauth-basic', 'testtest'):
        assert _rules('postgres://cook:%s@%s/menu' % (word, host)) == [], word


def _openssh(seed):
    """One as `ssh-keygen -t ed25519` writes it without a passphrase: all of them begin with the same line."""
    lines = textwrap.wrap(base64.b64encode(b'openssh-key-v1\0\0\0\0\4none\0\0\0\4none\0\0\0\0\0\0\0\1\0\0\0\x33\0\0\0\x0bssh-ed25519\0\0\0 ' + random.Random(seed).randbytes(200)).decode(), 70)
    return '\n'.join([BEGIN % 'OPENSSH ', *lines, END, ''])


def test_a_private_key_that_begins_like_the_one_before_it_is_new():
    old, new = _openssh(1), _openssh(2)
    assert old.split('\n')[1] == new.split('\n')[1] and not _rules(old + 'Soup\n', before=old, surface='change')
    assert _rules(new, before=old, surface='change') == [('keys', 1)] and _rules(old + new, before=old, surface='change') == [('keys', 1 + old.count('\n'))]


@pytest.mark.parametrize('form', [
    '%s\n%s\n%s\n', '"{\\"key\\": \\"%s\\\\n%s\\\\n%s\\"}"', '"key = \\"%s\\\\n%s\\\\n%s\\"\\n",', 'KEY = (\n    b"%s\\n"\n    b"%s\\n"\n    b"%s\\n"\n)', '#define KEY \\\n"%s\\n"\\\n"%s\\n"\\\n"%s\\n"\n',
    'const key = "%s\\n\\\n%s\\n\\\n%s"\n', '$key = "%s\\n" .\n    "%s\\n" .\n    "%s";\n', '// %s\n// %s\n// %s\n', '-%s\n-%s\n-%s\n', 'k = "%s" & vbCrLf & _\n    "%s" & vbCrLf & _\n    "%s"\n', '$k = "%s" . PHP_EOL .\n    "%s" . PHP_EOL .\n    "%s";\n'])
def test_a_private_key_is_found_as_a_program_or_a_patch_has_it(form):
    assert [x for x, _ in _rules(form % (BEGIN % '', 'MIIEvQIBADANBgkqhkiG9w0BAQEFAASC' + 'BKcwggSjAgEAAoIBAQC7Vq2', END))] == ['keys']


def test_a_private_key_that_only_begins_in_a_guide_ends_there():
    """Else each change below it would count as one of the key, and no sample could cover it."""
    start = '# How it looks\n\n    %s\n    MIIEvQIBADANBgkqhkiG9w0BAQEFAASC...\n' % (BEGIN % '')
    for below in ('\nSoup is good for you.\n', '\n| Soup | Bread |\n|-----|-----|\n'):
        old = start + below * 200 + 'Serve it with leek.\n'
        assert _rules(old) == [('keys', 3)] and not _rules(old.replace('leek', 'bread'), before=old) and not _rules(old, samples=[start])
        assert _rules(old.replace('FAASC', 'FAASD'), before=old) == [('keys', 3)]


PASSED = 's0up4nd' + '7bre8d'


@pytest.mark.parametrize(('text', 'found'), [
    ('postgresql://cook:%s@/menu?host=/cloudsql/kitchen:eu:soup', True), ('postgres://cook:%s@${DB_HOST}:5432/menu', True), ('f"postgres://cook:%s@{host}:5432/menu"', True), ('"mongodb://cook:%s@" + host', True),
    ('smtp://cook@kitchen.example:%s@smtp.kitchen.example:587', True), ('https://aws:' + 'k9Lm2Pq7Xw' * 90 + '%s@git.example/pypi/', True), ('postgres://cook:S0up@%s@db.example/menu', True), *(('postgres://cook:%%s%s@db.example/menu' % x, True) for x in ('@oup.2024', '@oup=1', '@oup?1', '@2024&Bread', '@Soup=9', '@Kq9.Lm2pW')), ("postgres://cook:S0up'%s@db.example/menu", True), ("'postgres://cook:'%s'@db.example/menu'", False),
    ('{"x":"postgres:\\/\\/cook:%s@db.example\\/menu"}', True), ('"postgres://cook:%s@#{host}/menu"', True), ('uses: docker://node:22.11.0-%s@sha256:' + '0f1e2d3c' * 8, False)])
def test_a_password_is_found_in_each_kind_of_address(text, found):
    assert _rules(text % PASSED) == [('keys', 1)] * found


@pytest.mark.parametrize(('text', 'found'), [
    ('AWS_SECRET_ACCESS_KEY=%s', True), ('  - name: AWS_SECRET_ACCESS_KEY\n    value: %s\n', True), ('{"name": "AWS_SECRET_ACCESS_KEY", "value": "%s"}', True), ('variable "aws_secret_access_key" {\n  default = "%s"\n}', True),
    ('variable "aws_secret_access_key" {\n  type        = string\n  description = "for the kitchen"\n  sensitive   = true\n  default     = "%s"\n}', True), ('secret_access_key: str = "%s"', True), ('SecretAccessKey: aws.String("%s"),', True), ('  AwsSecretAccessKey:\n    Type: String\n    Default: %s\n', True),
    ('SecretAccessKey: decode("%s")', True), ("process.env.AWS_SECRET_ACCESS_KEY || '%s'", True), ('const secretAccessKey: string = "%s"', True), ('config.setSecretKey("%s");', True), ('  - name: AWS_SECRET_ACCESS_KEY\n    valueFrom: %s\n', False)])
def test_a_secret_is_found_where_its_name_is_a_field_of_its_own(text, found):
    assert _rules(text % FORTY) == [('keys', 1)] * found


def test_a_hash_that_a_program_makes_a_key_of_is_no_secret():
    for text in ('secret_key = hashlib.sha1("%s")', "secretKey = fromHex('%s')", 'SECRET_KEY: sha1(%s)'):
        assert _rules(text % ('0f1e2d3c' * 4 + '4b5a6978')) == [], text


@pytest.mark.parametrize('text', ['%s-token.txt', 'revoked %s_secret today', 'fix/revoke-%s-token-now', '%s'])
def test_a_word_behind_a_key_does_not_make_it_a_sample(text):
    assert _rules(text % ('glp' + 'at-a1B2c3D4e5F6g7H8i9J0')) == [('keys', 1)] and not _rules(text % ('glp' + 'at-your-token-goes-in-here'))


@pytest.mark.parametrize('sample', ['glpat-%s' % 'a1B2c3D4e5F6g7H8i9J0', 'sk_live_%s' % 'made0up1for2this3guide', 'postgres://cook:%s@git.example/menu' % PASSED])
def test_a_sample_at_the_end_of_a_long_line_is_one(sample):
    """There the next line can go on with it, and what they make together is no other key."""
    text = 'Set it in the shell before you start the kitchen: export SOUP=%s\nand then start it.' % sample
    assert not _rules(text, samples=[sample]) and _rules(text)


def test_a_private_key_beside_a_sample_counts():
    """Both begin with the same line, and here they stand in one line of a JSON."""
    for made_up, real in ((1, 2), (2, 1)):
        both = json.dumps({'guide': _openssh(made_up), 'kitchen': _openssh(real)})
        assert _rules(both, samples=[_openssh(made_up)]) == [('keys', 1)] and not _rules(both, samples=[_openssh(1), _openssh(2)])


def test_a_private_key_that_is_no_sample_takes_no_long_time():
    start = time.perf_counter()
    assert _rules(_openssh(1).replace('\n-----END', '\\' * 15_000 + '\n-----END'), samples=[_openssh(2)]) == [('keys', 1)]
    assert time.perf_counter() - start < 0.5


def test_a_token_ends_before_the_dots_that_follow_it():
    """Some have dots in them, and what follows one is no part of it."""
    for token in ('ya2' + '9.a0AfB9cD3eF7gH1iJ5kL2mN8oP4qR6sT0uV7wX9yZ1', 'ya2' + '9.c.b0AfB9cD3eF7gH1iJ5kL2mN8oP4qR6sT0uV7wX9yZ1', 'gh' + 's_8273645_eyJhbGciOiJSUzI1.eyJpc3MiOiIxMjM0Iiwi.kP3mX9qLr5TnWzY7bCfJ'):
        for text in ('%s', 'refreshing %s... done', 'Bearer %s..."', 'rm %s.token.json', 'It is %s.'):
            assert _rules(text % token) == [('keys', 1)] and not _rules(text % token, samples=[token]), text


def _deflated(data):
    packed = zlib.compressobj(9, zlib.DEFLATED, -15)
    return packed.compress(data) + packed.flush()


@pytest.mark.parametrize('before', ['6F9619FF-8B86-D011-B42D-00CF4FC964FF,', 'SoupOfTheDayInAutumn\t', '<diagram name="Page-1" id="C5RBs43oDa-KdzZeNtuy">', '<image id="KitchenPicture2024">\n'])
@pytest.mark.parametrize('pack', [lambda x: x, gzip.compress, zlib.compress, _deflated], ids=['as it is', 'gzip', 'zlib', 'deflate'])
def test_what_is_packed_right_behind_another_value_is_read(before, pack):
    line = 1 + before.count('\n')
    assert _rules(before + _held(pack('Brot f\u00fcr Frau M\u00fcller, und Suppe'.encode())), ['M\u00fcller']) == [('terms', line)]


def test_a_picture_right_behind_another_value_is_seen():
    text = '<image id="KitchenPicture2024">%s</image>' % _held(b'\x89PNG\r\n\x1a\n' + bytes(range(256)))
    assert _rules(text, surface='commits') == [('unread', 1)]


@pytest.mark.parametrize('pack', [lambda x: x, gzip.compress, zlib.compress], ids=['as it is', 'gzip', 'zlib'])
def test_what_is_packed_is_read_as_php_and_a_patch_have_it(pack):
    rng = random.Random(6)
    for _ in range(40):
        words = [' '.join(rng.choice(('soup', 'leek', 'bread', 'salt', 'pan')) for _ in range(12)) for _ in range(2)]
        data = pack(('%s M\u00fcller %s' % tuple(words)).encode())
        patch = ['@@ -1 +1,9 @@', ' a: 1', *('+' + x for x in _lines(data).splitlines())]
        assert _rules(json.dumps({'a': _held(data)}).replace('/', '\\/'), ['M\u00fcller']) == [('terms', 1)] and _rules('\n'.join(patch), ['M\u00fcller']) == [('terms', 3)]


@pytest.mark.parametrize('pack', [zlib.compress, _deflated], ids=['zlib', 'deflate'])
def test_what_is_too_large_is_not_passed_over_however_it_is_packed(pack):
    text = _held(pack(b'Soup for Blue Heron. ' + b'leek, salt and bread. ' * 60_000))
    assert _rules(text, ['Blue Heron'], surface='commits') == [('terms', 1), ('unread', 1)]
    report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False})))(Input('message', (Part('reply', text, 'message'),)))
    assert report.errors


@pytest.mark.parametrize(('text', 'term'), [
    ("{\\rtf1 M\\u252\\'fcller}", 'M\u00fcller'), ('{\\rtf1 M\\u252 ?ller}', 'M\u00fcller'), ("{\\rtf1 {\\loch\\b\\loch Blue}{\\loch  Heron.}}", 'Blue Heron'), ('{\\rtf1 Blue\\~Heron}', 'Blue Heron'), ('{\\rtf1 {\\b Blue} Heron}', 'Blue Heron'),
    ('{\\rtf1 \\u1095 ?\\u1072 ?\\u1081 ?\\u1082 ?\\u1072 ?}', '\u0427\u0430\u0439\u043a\u0430'),
    ('{\\rtf1\n{{\\pard\\intbl \\ql \\f0 \\sa0 \\li0 \\fi0 blue {\\b heron}\\par}\n\\cell}}', 'Blue Heron'), ('{\\rtf1\\pard\\sa200\\f0\\fs22\\lang7 blue \\b heron\\b0\\par}', 'Blue Heron'),
    ('{\\rtf1 the soup\\emdash blue {\\b heron}\\emdash it is late\\par}', 'Blue Heron'), ('{\\rtf1 {\\loch\\i\\loch\no}{\\loch\nsprey is late}}', 'Osprey'), ("{\\rtf1 M\\'FCller}", 'M\u00fcller'),
    ('id,note\n1,"{\\rtf1 Soup\\par}"\n2,"{""cook"": ""M\\u00fcller""}"\n', 'M\u00fcller'), ('A file in RTF starts with `{\\rtf1`.\n\nThe log says "soup\\nosprey is late".\n', 'Osprey'),
    (json.dumps({'a': 'name: "soup"\nosprey: 1\n'}), 'Osprey'), ("s = 'it is \\'soup\\'\\nosprey is late'", 'Osprey'), ('M\\"{\\i}ller', 'M\u00efller'),
    ('author = {M{\\"u}ller, Ada}', 'M\u00fcller'), ('M\\"uller', 'M\u00fcller'), ("H\\'eron", 'H\u00e9ron'), ('Zo\\"{e} Wren', 'Zo\u00eb Wren'), ('Fran\\c{c}ois', 'Fran\u00e7ois'), ('S{\\o}ren', 'S\u00f8ren'), ('Stra\\ss e', 'Stra\u00dfe'),
    ('Subject: =?UTF-8?q?f=C3=BCr=20Blue=20Hero?=\n =?UTF-8?q?n=20und=20Leek?=', 'Blue Heron'), ('Subject: =?utf-8?b?0YHRg9C/INC00LvRjyDQp9Cw?=\n =?utf-8?b?0LnQutCwINC4INGA0YvQsdCw?=', '\u0427\u0430\u0439\u043a\u0430'),
    ('data = \'\\x%s\'::bytea' % b'Blue Heron and leek'.hex(), 'Blue Heron'), ('1\t\\\\x%s' % gzip.compress(b'Blue Heron and leek').hex(), 'Blue Heron'),
    (json.dumps({'type': 'Buffer', 'data': [*'S\u00fc\u00df f\u00fcr M\u00fcller'.encode()]}), 'M\u00fcller'), (json.dumps([*gzip.compress(b'Blue Heron and leek')], indent=1), 'Blue Heron'),
    ('echo -e "\\e[32mosprey\\e[0m"', 'Osprey'), ('^[[32mosprey^[[0m is up', 'Osprey'), ('[1;32mosprey[0m is up', 'Osprey'), ('\\e[1mblue\\e[0m heron', 'Blue Heron')])
def test_a_term_is_found_in_the_marks_and_escapes_of_many_programs(text, term):
    assert [x for x, _ in _rules(text, [term])] == ['terms'] and not _rules(text, ['Egret'])


@pytest.mark.parametrize(('term', 'text', 'found'), [
    ('Blue Heron', 'BLUE HERON\u2122 is out', True), ('Blue Heron', 'Blue\u2122 Heron', True), ('Wren', 'Wren\u2122', True), ('Wren', 'Wren\xb9', True), ('Blue Heron\u2122', 'Blue Heron', True), ('hx\xb2', 'HX\xb2', True), ('hx\xb2', 'hx2', True),
    ('Blue 7', 'It is blue. 7 cooks came.', False), ('Blue 7', 'It is blue 7', True), ('Wren2', 'Wren\xb2 is late', True), ('CO2 Soup', 'the CO\xb2 Soup', True), ('Wren2', 'Wren\xb3 is late', False), ('hx\xb2', 'an hx', False), ('Blue Heron', '\u1d2e\u02e1\u1d58\u1d49 \u1d34\u1d49\u02b3\u1d52\u207f', True),
    ('\u0417\u0435\u043b\u0451\u043d\u044b\u0439 \u0413\u0443\u0441\u044c', '\u0437\u0435\u043b\u0435\u043d\u044b\u0439 \u0433\u0443\u0441\u044c', True), ('\u0391\u03b8\u03ae\u03bd\u03b1', '\u0391\u0398\u0397\u039d\u0391', True),
    ('\u0393\u03b1\u03bb\u03ac\u03b6\u03b9\u03bf\u03c2 \u0395\u03c1\u03c9\u03b4\u03b9\u03cc\u03c2', '\u0393\u0391\u039b\u0391\u0396\u0399\u039f\u03a3 \u0395\u03a1\u03a9\u0394\u0399\u039f\u03a3', True),
    ('\u0413\u0430\u0433\u0430\u0440\u0430', '\u0433\u0430\u0433\u0430-\n\u0440\u0430', True), ('\u0413\u0430\u0433\u0430\u0440\u0430', '\u041f\u0440\u043e\u0435\u043a\u0442\u0413\u0430\u0433\u0430\u0440\u0430', True),
    ('\u0413\u0430\u0433\u0430\u0440\u0430', '\u0433\u0430\u0433\u0430\u0440\u0430\u043c\u0438', False),
    ('\u84dd\u9e6d\u9879\u76ee', '\u5173\u4e8e\u84dd\u9e6d\n\u9879\u76ee\u7684\u8ba1\u5212', True), ('\uc65c\uac00\ub9ac', '\uc65c\uac00\n  \ub9ac', True), ('\u84dd\u9e6d\u9879\u76ee', '\u84dd\u9e6d\u7684\u9879\u76ee', False),
    ('Anna Wren', '1;Anna;Wren', True), ('Anna Wren', 'We saw Anna; Wren was off.', False), ('Blue Heron', '$a = "for Blue " .\n     "Heron";', True), ('Blue Heron', 'a = "for Blue " .. "Heron"', True),
    ('Blue Heron', 'It is "Blue". "Heron" is off.', False), ('Prof Wren', 'Prof. Wren', True), ('Blue Heron', 'It is blue. Heron is off.', False)])
def test_a_term_is_found_beside_signs_and_in_any_script(term, text, found):
    assert _rules(text, [term]) == [('terms', 1)] * found


@pytest.mark.parametrize(('line', 'found'), [
    ('"re:\\bhx-\\d+"', True), ('- "re:\\\\bhx-\\\\d+",', True), ("'re:\\bhx-\\d+'", True), ('\ufeffre:\\bhx-\\d+', True), ('"HX-12",', True), ('"re:\\bab-\\d+"', False)])
def test_a_line_of_a_list_can_stand_in_quotes(line, found):
    assert _rules('as in hx-12', [line]) == [('terms', 1)] * found


def test_a_quoted_line_for_the_people_holds_and_one_that_means_nothing_is_refused():
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    some = pack['read']('a list', ['"zone:+0000"', '- "author:.* <.*@kitchen\\\\.example>",', '"private:kitchen/recipes"'])
    assert some.zones == ['+0000'] and some.authors[0].fullmatch('A <a@kitchen.example>') and some.homes == [['kitchen', 'recipes']] and not some.terms
    for line in ('"re:x', '[zone:+0000]', '"- re:x"', '@owner:kitchen', '"public:kitchen/menu'):
        with pytest.raises(ValueError, match='line 1 has a sign before its first word'):
            pack['read']('a list', [line])


def test_each_line_is_told_by_its_own_number():
    """In a text in RTF its own lines mean nothing, and between two subjects of a mail one can be empty."""
    assert _rules('{\\rtf1 Soup\\par\nblue\n {\\b heron}\\par\nleek\\par\nosprey}', ['Blue Heron']) == [('terms', 2)]
    assert _rules('Soup\n' + _lines(b'{\\rtf1 {\\loch\\i\\loch\r\no}{\\loch\r\nsprey is late}}'), ['Osprey']) == [('terms', 2)]
    assert _rules("{\\rtf1 Soup\\par\nleek\\par\n\\loch\\f1\nM\\'fc\\loch\nller}", ['M\u00fcller']) == [('terms', 4)]
    old = '=?UTF-8?q?Soup?=\n\n=?UTF-8?q?Leek?=\nsalt\n'
    assert _rules(old + 'M=C3=BCller\n', ['M\u00fcller']) == [('terms', 5)] == _rules(old + 'M=C3=BCller\n', ['M\u00fcller'], before=old)


@pytest.mark.parametrize(('text', 'before', 'found'), [
    ('{\\rtf1 Osp{\\b rey}}\nleek', '', 1), ('{\\rtf1 Soup}\n{\\rtf1 leek\\par\nOsp{\\b rey}\\par}\nbread', '', 3), ('{\\rtf1 Os{\\b p=\nrey}}', '', 1), ('{\\rtf1 leek\\\nOsp{\\b rey}\\\nsoup too}', '{\\rtf1 leek\\\nOsp{\\b rey}\\\nsoup}', 0),
    ('{\\rtf1 leek\\\nOsp{\\b rey}\\\nsoup}', '', 2), ('{\\rtf1 Osprey\nOsp{\\b rey}}', '{\\rtf1 Osprey\nsoup}', 2), ('{\\rtf1 Osprey\nand {\\b leek}}', '{\\rtf1 Osprey\nsoup}', 0),
    ('an Osprey and Osp=\nrey', 'an Osprey and Osp=\nsoup', 1), ('an Osprey and Osp=\nleek', 'an Osprey and Osp=\nsoup', 0), (base64.b64encode(b'a\r\nSubject: =?utf-8?Q?Osp?=\r\n =?utf-8?Q?rey?=\r\n').decode(), '', 1),
    # beside one that was there, in the next line or written in another way
    ('<key>\nc291cCBzb3VwIG9zcHJleSBwYW4gc3RldyBtZW51\nIGxlbW9u</osprey>', '<key>\nc291cCBzb3VwIHNhbHRlZCBwYW4gc3RldyBtZW51\nIGxlbW9u</osprey>', 2),
    ('=?utf-8?Q?=4Fsprey?=\n =?utf-8?Q?_soup?= {\\rtf1 \\u79?sprey}', '=?utf-8?Q?=4Fnion?=\n =?utf-8?Q?_soup?= {\\rtf1 \\u79?sprey}', 1),
    ('=?utf-8?Q?=4Fsprey?=\n =?utf-8?Q?_soup?= an Osprey\n =?utf-8?Q?_leek?=', '=?utf-8?Q?=4Fnion?=\n =?utf-8?Q?_soup?= an Osprey\n =?utf-8?Q?_leek?=', 1),
    ('{\\rtf1 Osprey\nand Osp{\\b rey}\\par}', '{\\rtf1 Osprey\nand soup\\par}', 2), ('79, 115, 112, 114, 101, 121, 32, 105, 115\nNGY3MzcwNzI2NTc5', '79, 115, 112, 114, 101, 121, 32, 105, 115\nNGY3MzcwNzI', 2),
    # and one that was there itself, where only the line behind it is another one
    ('icon: c291cCBmb3IgT3NwcmV5\nname: leek', 'icon: c291cCBmb3IgT3NwcmV5\nname: salt', 0), ('soup=\nwith Osprey and =\nleek', 'soup=\nwith Osprey and =\nsalt', 0),
    ('{\\rtf1 \\u223?\\u223?\\u223?\nOsp{\\b rey}\nsoup}', '{\\rtf1 \\u223?\\u223?\\u223?\nOsp{\\b rey}\nsalt}', 0), ('{\\rtf1 Osp{\\b rey} soup\n{\\b le}ek}', '{\\rtf1 Osp{\\b rey} soup\n{\\b sa}lt}', 0),
    # a text in RTF that nothing closes, before one that is whole, and inside of another
    ('{\\rtf1 is its start\n{\\rtf1 Osp{\\b rey}}\nleek', '', 2), ('{\\rtf1 is its start\n{\\rtf1 leek}\nOsp{\\b rey}', '', 3), ('{\\rtf1 {\\rtf1 leek}\nOsp{\\b rey}}', '', 2), ('{\\rtf1 cook=\nOsp{\\b rey}}', '', 2),
    # and a sign that stands for the end of a line, which is none in the file
    ('{\\rtf1 \\u10?Osp{\\b rey}}', '', 1), ('{\\rtf1 \\u-65526?Osp{\\b rey}}', '', 1), ('{\\rtf1 \\u10?\nand Osp{\\b rey}\nleek}', '{\\rtf1 \\u10?\nand soup\nleek}', 2),
    (base64.b64encode(b'{\\rtf1 \\u13?\\u10?Osp{\\b rey}}').decode(), '', 1)])
def test_a_term_is_told_at_its_own_line(text, before, found):
    assert _rules(text, ['Osprey'], before=before) == [('terms', found)] * bool(found)


def test_a_new_term_is_told_whatever_stands_around_it():
    """Each of these signs can stand for the end of a line, or for none, or start a text in which they mean another thing."""
    signs = ['\n', '\n', '\r\n', '\v', '\x85', '\u2028', '{\\rtf1 ', '{', '}', '{\\b ', '\\par ', '\\cell', '\\\n', '\\u10?', "\\u10\\'0a", '\\u13?', '\\u-65526?', "\\'0a", '\\u000a', '\\n', '\\r\\n', '\\x0a', '\\012',
             '&#10;', '&#13;&#10;', '&NewLine;', '%0A', '%250A', '=0A', '=\n', '=\v', '=', '=3D\n', '=?utf-8?q?', '?=', '?=\n =?utf-8?q?', 'CkEKQgpDCkQK', '0a 0a 0a 6c 65 65 6b', 'soup', ' ', '-\n', '<b>', '<br>', '\x1b$B', '\\ss ', '\xdf', '> ']
    rng, pack, tried = random.Random(3), ext.find('disclosure', folder('disclosure')).checks.__globals__, 0
    lists = [pack['read']('a list', ['Osprey'])]
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Osprey'], 'required': False})))
    for _ in range(2000):
        start, end = (''.join(rng.choice(signs) for _ in range(rng.randrange(9))) for _ in range(2))
        start = '{\\rtf1 ' * rng.randrange(2) + start
        text, old = (start + x + end for x in (rng.choice(('Osprey', 'Osp{\\b rey}', '\\u79?sprey', '%4Fsprey', 'T3NwcmV5IGlz', 'Osp=\nrey')), 'leek'))
        found, line = [x[:2] for x in pack['hits'](pack['read_as'](pack['even'](text)), lists)], pack['even'](start + 'x').count('\n') + 1
        if found:
            report, tried = checks(Input('change', (Part('a.txt', text, before=old),))), tried + 1
            assert any(first <= line <= last for first, last in found) and report.findings and not report.errors, ascii(text)
    assert tried > 1000


def test_a_key_in_a_paragraph_is_told_once():
    key = 'glpat' + '-a1B2c3D4e5F6g7H8i9J0'
    assert _rules('{\\rtf1 soup\nand %s\nleek}' % key) == [('keys', 2)] and not _rules('{\\rtf1 soup\nand %s\nleek}' % key, before='{\\rtf1 soup\nand %s\nsalt}' % key)
    assert _rules('{\\rtf1 soup\nand %s\n%s}' % (key, key), before='{\\rtf1 soup\nand %s\nsalt}' % key) == [('keys', 3)]


def test_what_stands_far_apart_is_not_put_together():
    assert not _rules("Caf\\'e\nis blue\n%sheron soup\nCr\\`eme\n" % ('leek\n' * 9), ['Blue Heron']) and not _rules('Caf%C3%A9 is blue\n' + 'leek\n' * 9 + 'heron soup f%C3%BCr=42', ['Blue Heron'])
    assert _rules("Rio\n\n\\'{E}po\n", ['Rio \xc9po']) == [('terms', 1)]


def test_a_table_of_small_numbers_is_no_picture():
    rng = random.Random(1)
    for _ in range(200):
        assert not _rules('soup,leek,bread\n' + '\n'.join(rng.choice(('1,0,0', '0,1,0', '0,0,1')) for _ in range(150)) + '\n', surface='commits')
    assert _rules(json.dumps([*b'\x89PNG\r\n\x1a\n', *range(256)]), surface='commits') == [('unread', 1)]


@pytest.mark.parametrize('name', ['wren.md', 'docs/wren.md', 'docs/wren/menu.md', 'blue/heron.md', 'https://cook:%s@git.example/menu' % PASSED, 'a~b/wren.md'])
def test_a_key_of_what_a_tool_is_given_is_read_as_it_was(name):
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Wren', 'Blue Heron'], 'required': False})))
    for some, count in ((name, 1), ('docs/soup.md', 0)):
        i = protocol.as_input({'event': 'before-tool', 'tool': {'name': 'post', 'input': {'files': {some: 'x'}}}})[0]
        found = checks(i).findings
        assert len(found) == count and all(f.where.startswith('a place whose name') for f in found)


@pytest.mark.parametrize('show', [False, True])
def test_no_other_check_quotes_what_was_found_in_a_text(show):
    """A key never, and a term only where it may be shown. What only looks alike stays, or the gap would tell the term."""
    text = 'git+https://cook:%s@git.example/kitchen/soup.git\nBlue_Heron_Client==1.2\ndocs/wren.md\nsee docs/menu.md\n' % PASSED
    said = ['git+https://cook:%s@git.example has no licence' % PASSED, 'blue-heron-client has no licence', 'docs/wren.md leads nowhere', 'docs/wrench.md leads nowhere', 'a listed term is here: docs/menu.md']
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron', 'Wren', 'listed'], 'required': False, 'show': show})
    report = compile_plan(all_(*checks))(Input('change', (Part('requirements.txt', text + 'listed\n'),)))
    report.findings += [Finding('t.x', 'a.md', why) for why in said]
    out = output.without_hidden(report)[0].findings
    others = [f.why for f in out if f.rule == 't.x']
    assert others == ['git+https://cook:(hidden)@git.example has no licence', *(said[1:] if show else
                      ['(hidden) has no licence', 'docs/(hidden) leads nowhere', 'docs/wrench.md leads nowhere', 'a (hidden) term is here: docs/menu.md'])]
    assert {f.why for f in out if f.rule == 'disclosure.terms'} == ({'a listed term is here: "Blue_Heron"', 'a listed term is here: "wren"', 'a listed term is here: "listed"'} if show else
                                                                    {'a listed term is here: settings.terms, line %d' % n for n in (1, 2, 3)})
    assert not any(f.words or f.hides for f in out)


def test_what_a_pattern_finds_at_the_start_of_a_line_is_hidden_in_a_sentence():
    """Also where that line was there before, so that `disclosure` itself says nothing of it."""
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['re:^hx-\\d+$'], 'required': False})
    report = compile_plan(all_(*checks))(Input('change', (Part('a.txt', 'hx-12\nsoup\n', before='hx-12\n'),)))
    report.findings.append(Finding('t.x', 'a.txt', 'dependency hx-12: it has no licence, unlike "hx-soup"', 'see `hx-12`.'))
    [out] = output.without_hidden(report)[0].findings
    assert (out.why, out.fix) == ('dependency (hidden): it has no licence, unlike "hx-soup"', 'see `(hidden)`.')


@pytest.mark.parametrize('length', range(190, 206))
def test_half_of_a_word_is_no_word(length):
    """Of two long lines, only what is near the place where they meet is put together."""
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Osprey'], 'required': False})))
    near = 'a' + 'x' * (length - 150) + ' soup' * 28
    for text in ('soup ' * 80 + 'end\n' + near + ' Ospreys are here in the soup', 'Here are seaosprey ' + near + '\n' + 'soup ' * 20):
        assert not checks(Input('message', (Part('reply', text, 'message'),))).findings
    assert checks(Input('message', (Part('reply', 'soup and bread ' * 20 + near + ' for the Os\nprey in the soup', 'message'),))).findings


def test_a_folder_with_the_name_of_an_owner_is_not_hidden():
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['owner:kitchen', 'Wren'], 'required': False})
    names = ['kitchen/Soup.java', 'src/kitchen/wren/Soup.java', 'src/kitchen/a@2x:soup.png', 'src/kitchen/a.png', 'src/kitchen/a@2x.png']
    report = compile_plan(all_(*checks))(Input('change', (Part(names[0], 'Soup'),), tree=frozenset([*names[1:3], names[4]]), unread=(names[3],)))
    report.findings += [Finding('t.x', where, 'see kitchen/recipes') for where in (*names[:3], 'kitchen/recipes', 'git.example/kitchen/recipes', '//git.example/kitchen/recipes')]
    found, unread = output.without_hidden(report, names[3:])
    assert [(f.where, f.why) for f in found.findings] == [(where, 'see (hidden)') for where in (names[0], 'src/kitchen/(hidden)/Soup.java', names[2], *['(hidden)'] * 3)]
    assert unread == (*names[3:],)


def test_the_key_of_an_input_that_names_a_repository_is_hidden():
    """It is no file, so it can hold the name of one, whoever writes it."""
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['owner:kitchen'], 'required': False})
    report = compile_plan(all_(*checks))(Input('tool', (Part('tool/input/kitchen~1recipes', 'https://cook:%s@git.example/menu' % PASSED, 'input'),), tool=ToolCall('mail_send')))
    report.findings.append(Finding('t.x', 'tool/input/kitchen~1recipes', 'see tool/input/kitchen~1recipes/0'))
    found = output.without_hidden(report)[0].findings
    assert len(found) == 3 and not any('recipes' in x for f in found for x in (f.where, f.why, f.fix))


def test_a_name_that_another_check_writes_in_its_own_way_is_hidden_too():
    """In small letters, with other signs, or in the middle of a line where a pattern asks for the start of one."""
    key = 'shp' + 'at_3F9a0c7be1d24586a07b3c9e5d18f264'
    checks = [*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['re:^hx-\\d+'], 'required': False}), *ext.checks_of(ext.find('licences', folder('licences')))]
    report = output.without_hidden(compile_plan(all_(*checks))(Input('change', (Part('requirements.txt', 'soup==1\n%s\nhx-12\n' % key),), tree=frozenset(['requirements.txt']))))[0]
    said = '\n'.join(f.why for f in report.findings)
    assert said.count('(hidden)') == 2 and 'dependency soup' in said and '3f9a' not in said.lower() and 'hx' not in said


@pytest.mark.parametrize('word', ['\u00c4pf3l-S\u00fcp7', 'Gr\u00f6\u00df3-Kl\u00f6\u00df3', 'S\u200b0upTim3'])
def test_a_password_with_other_letters_is_hidden_as_it_is_written(word):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False})
    report = compile_plan(all_(*checks))(Input('message', (Part('a.txt', 'Stra\u00dfe\nhttps://cook:%s@git.example/menu' % word),)))
    report.findings.append(Finding('t.x', 'a.md', 'soup for %s is late' % word))
    out = output.without_hidden(report)[0].findings
    assert [f.why for f in out if f.rule == 't.x'] == ['soup for (hidden) is late'] and len(out) == 2


def test_very_many_words_are_hidden_fast():
    words = ['soup-%d_Leek%d' % (n, n) for n in range(20_000)]
    start = time.perf_counter()
    report = Report(findings=[Finding('t.x', 'here', 'x', words=tuple(words)), *(Finding('u.y', 'there', 'the %s, in $%s' % (x.lower(), x.replace('_', '-'))) for x in words)])
    assert {f.why for f in output.without_hidden(report)[0].findings} == {'x', 'the (hidden), in $(hidden)'} and time.perf_counter() - start < 4


def test_what_other_checks_quote_is_searched_as_a_text_is():
    """In each spelling, also of a term that was there before, and each secret of a line."""
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Gr\xfcne \xc4pfel', 'Blue Heron', 'Wren'], 'required': False})
    other = 'L3ek5nd' + 'Salt9x'
    said = {'docs/Gr\xfcne \xc4pfel.md leads nowhere': '(hidden) leads nowhere', 'docs/Gr\xfcne%20\xc4pfel/menu.md leads nowhere': 'docs/(hidden)/menu.md leads nowhere',
            'docs/blue\\_heron.md leads nowhere': 'docs/(hidden) leads nowhere', 'docs/blue/heron.md leads nowhere': '(hidden) leads nowhere', 'it says Qmx1ZSBIZXJvbg==': 'it says (hidden)',
            'the plan for\nBlue\nHeron has gone': 'the plan for\n(hidden) has gone', 'B l u e  H e r o n is there': '(hidden)', 'the wrench is blue': 'the wrench is blue',
            'git+https://cook:%s@git.example/soup.git has no licence' % PASSED: 'git+https://cook:(hidden)@git.example/soup.git has no licence', 'the password %s is short' % other: 'the password (hidden) is short',
            'glpat' + '-a1B2c3D4e5F6g7H8i9J0 has no licence': '(hidden) has no licence'}
    text = 'a = ["https://cook:%s@git.example/soup", "https://cook:%s@git.example/stew"]\n' % (PASSED, other)
    report = compile_plan(all_(*checks))(Input('change', (Part('a.toml', text),)))
    report.findings += [Finding('t.x', 'docs/wren.md', why, why) for why in said]
    report.errors.append(('t.y', 'no wren'))
    out, unread = output.without_hidden(report, ['a.png', 'soup/blue heron.png'])
    assert [(f.where, f.why, f.fix) for f in out.findings if f.rule == 't.x'] == [('docs/(hidden)', x, x) for x in said.values()]
    assert out.errors == [('t.y', 'no (hidden)')] and unread == ('a.png', '(hidden)')
    for made in (compose.over(all_(*checks), [Input('message', (Part('a', 'Soup'),))]), compile_plan(all_(*checks))(Input('message', (Part('a', 'Soup'),)))):
        made.findings.append(Finding('t.x', 'a', 'no wren'))        # nothing was found, and it is hidden all the same
        assert output.without_hidden(made)[0].findings == [Finding('t.x', 'a', 'no (hidden)')]


def test_what_begins_like_many_keys_takes_no_long_time():
    for what, signs, pattern in ext.find('disclosure', folder('disclosure')).checks.__globals__['keys'].__globals__['ROWS']:
        for sign in signs:
            for more in ('', 'a-', '.', ': ', 'a1B2c3D4e5F6g7H8i9J0k1L2.'):
                start = time.perf_counter()
                list(pattern.finditer((sign + more) * (100_000 // len(sign + more))))
                assert time.perf_counter() - start < 1, (what, sign, more)
    start = time.perf_counter()
    assert not _rules('{"kty":"oct","k":"%s"}' % ('soup_key_' * 20_000)) and not _rules('GIT binary patch\n' + 'delta 7\nIcmZo*0Du4h\n\n' * 20_000)
    assert _rules('ey' + 'JhbGciOiJIUzI1.' + 'eyJ' + 'soup_key_' * 20_000 + '.kP3mX9qLr5TnWzY7bCfJh') == [('keys', 1)] and time.perf_counter() - start < 2


def test_many_keys_take_no_longer_than_their_text():
    rng, start = random.Random(2), time.perf_counter()
    text = '\n'.join('http://user%d:%s@10.0.0.%d:8080' % (n, ''.join(rng.choices(string.ascii_letters + string.digits, k=12)), n % 99) for n in range(8000))
    for some in (text, text.replace('\n', ' ')):
        report = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False})))(Input('change', (Part('a.txt', some),)))
        assert report.findings and output.without_hidden(report)
    assert time.perf_counter() - start < 8


def test_no_term_is_shown_with_a_key_in_it():
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['re:\\S+kitchen\\.example\\S*', 'Heron'], 'required': False, 'show': True})
    report = compile_plan(all_(*checks))(Input('change', (Part('menu.yml', 'url: postgres://cook:%s@db.kitchen.example/menu\nHeron\n' % PASSED),)))
    assert sorted(f.why for f in report.findings) == ['a listed term is here: "Heron"', 'a listed term is here: settings.terms, line 1', 'what looks like a key is here: an address with a password']


def test_a_file_that_is_read_in_two_ways_is_one_file_for_each_part():
    parts = [Part('soup.txt', x, kind, commit='a' * 40) for kind, x in repository._readings('Leek soup'.encode('utf-16'))]
    plan = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'required': False})))
    some = config._parts(Input('commits', (*parts, Part('commit 1', 'Add soup', 'commit'), Part('commit 1', 'A Cook', 'person')), to='x', unread=('film.mp4',)))
    assert [(len(i.parts), len(i.unread), len(plan(i).findings)) for i in some] == [(len(parts), 0, 0), (1, 0, 0), (1, 0, 0), (0, 1, 1)]


@pytest.mark.parametrize('zero', ['', '\0'])
def test_a_term_that_was_there_before_is_not_new_in_a_file_with_zeros(zero):
    checks = ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['blue heron'], 'required': False, 'seen': ['a']})
    old, new = (zero.join(x) + zero for x in ('Soup\nBlue Heron\n', 'Bread\nBlue Heron\n'))
    found = [len(compile_plan(all_(*checks))(Input('commits', (Part('a', new, 'data', before),), to='x')).findings) for before in (None, old)]
    assert found == [1, 0]


def test_what_an_agent_posts_is_held_to_the_list_and_not_quoted(kitchen):
    home, src = str(kitchen.root.parent), os.path.join(ROOT, 'src')
    (kitchen.root.parent / 'verifier.toml').write_text(
        '[pack.disclosure]\npath = "disclosure"\n[suite.before-tool]\nall = [{ when = { tool = "post_*" }, run = "disclosure" }]\n')
    given = {'text': 'For Blue Heron', 'files': {'blue heron \u00e9.md': 'BLUE heron'}}
    event = json.dumps({'event': 'before-tool', 'tool': {'name': 'post_note', 'input': given}})
    r = subprocess.run([sys.executable, '-m', 'agent_verifier', '--config', home, 'decide'], input=event, env={**os.environ, 'PYTHONPATH': src},
                       capture_output=True, text=True)
    answer = json.loads(r.stdout)
    assert answer['decision'] == 'deny' and len(answer['findings']) == 3 and 'heron' not in (r.stdout + r.stderr).lower()


def _patch(data):
    """What `git diff --binary` writes for a new file."""
    small = zlib.compress(data)
    rows = [small[i:i + 52] for i in range(0, len(small), 52)]
    return 'GIT binary patch\nliteral %d\n%s\n' % (len(data), ''.join((string.ascii_uppercase + string.ascii_lowercase)[len(x) - 1] + base64.b85encode(x, pad=True).decode() + '\n' for x in rows))


FAR = 'The soup is for all of us, and for those who come later, '
DUMPED = '00000000: 536f 7570 2061 6e64 2066 6f72 2042 6c75  Soup and for Blu\n00000010: 6520 4865 726f 6e                        e Heron\n'


@pytest.mark.parametrize(('text', 'places'), [
    ('a\n' + DUMPED + 'b', [(2, 3)]), ('00000000: c3a9 c3a9 c3a9 c3a9 c3a9 c3a9 c3a9 2020\n00000010: 426c 7565 2048 6572 6f6e 20c3 a90a\n', [(2, 2)]), ('a\n' + _patch(b'Soup\nfor Blue Heron') + 'b', [(3, 4)]), ('a\n"Blue He"\n  + "ron"\nb', [(2, 3)]), ('a\nBlue He**ron**\nb', [(2, 2)]),
    ('a\n%sBlue He\nron and the others' % FAR, [(2, 3)]), ('a\n"x" +\n"Blue He" +\n"ron"\nBlue Heron\n', [(3, 4), (5, 5)]), ('"Blue "\n"He"\n"ro"\n"n"\nsoup', [(1, 4)]),
    ('a.py:12:Blue He-\na.py:13:ron\nb', [(1, 2)]), ('a\n%sas\nthe Blue Heron\nb' % FAR, [(3, 3)]), ('"for " +\n"Blue Heron"', [(2, 2)])])
def test_a_term_in_what_is_put_together_has_the_lines_that_it_came_from(text, places):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert sorted(x[:2] for x in pack['hits'](pack['read_as'](text), [pack['read']('a list', ['Blue Heron'])])) == places


def _rows(data, form):
    """What `hexdump -C`, `od` and `xxd` print for it: the bytes with a space between each `size` of them, `swapped` or not, and the text."""
    place, width, size, swapped, text = form
    out = []
    for at in range(0, len(data), width):
        row = data[at:at + width]
        words = [row[n:n + size] for n in range(0, len(row), size)]
        some = ' '.join((x.ljust(size, b'\0')[::-1] if swapped else x).hex() for x in words)
        out.append(place % at + ' ' + (some.ljust(width * 2 + width // size + 1) + ''.join(chr(x) if 32 <= x < 127 else '.' for x in row) if text else some))
    return '\n'.join(out) + '\n'


@pytest.mark.parametrize('form', [
    ('%08x:', 16, 2, False, True), ('%08x:', 32, 2, False, True), ('%08x:', 8, 2, False, True), ('%08x:', 16, 1, False, True), ('%08x:', 16, 4, False, True), ('%08x ', 16, 1, False, True),
    ('%07o', 16, 1, False, False), ('%07o', 16, 2, True, False), ('%07x', 16, 2, True, False), ('%07d', 16, 1, False, False), ('%07d', 16, 2, True, False),
    ('%07d', 8, 1, False, False), ('%07o', 16, 4, True, False), ('%08x', 32, 4, True, True)])
def test_a_term_in_a_dump_is_told_at_its_rows(form):
    """Wherever in it, and a row that changes elsewhere makes nothing else new."""
    pack = ext.find('disclosure', folder('disclosure'))
    checks, width = compile_plan(all_(*ext.checks_of(pack, {'terms': ['Osprey'], 'required': False}))), form[1]
    for n in range(48):
        data = (b'soup and bread and leek and salt, for you and for me ' * 2)[:n] + b' Osprey ' + b'and the soup that is left ' * 2
        found = {x[:2] for x in pack.checks.__globals__['hits'](pack.checks.__globals__['read_as']('a\n' + _rows(data, form)), [pack.checks.__globals__['read']('a list', ['Osprey'])])}
        assert found == {((n + 1) // width + 2, (n + 6) // width + 2)}, (n, found)
        assert not checks(Input('change', (Part('a.md', _rows(data + b' for a guest, and more of it', form), before=_rows(data + bytes(9), form)),))).findings


@pytest.mark.parametrize('dump', [
    '0000000 734f 7270 7965 000a\n0000007\n', '0000000    734f    7270    7965    000a\n0000007\n', '0000000 7270734f 000a7965\n0000007\n', '0000000 4f 73 70 72 65 79 0a\n0000007',
    '0000000    6f53    7075    6620    726f    7420    6568    4f20    7073\n0000010    6572    0079\n0000013\n'])
def test_a_term_in_a_short_dump_is_found(dump):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    lists = [pack['read']('a list', ['Osprey'])]
    assert [*pack['hits'](pack['read_as'](dump), lists)] and not [*pack['hits'](pack['read_as'](dump.replace('72', '73')), lists)]


@pytest.mark.parametrize('text', [
    'Gr\xfcn<b>fink</b>', 'Gr\xfcn**fink**', 'the Gr\xfcn-\nfink', 'Fink, Gr\xfcner', '"Gr\xfcn"\n  + "fink"', 'Gr\xfcn&shy;fink', '<td>Gr\xfcner</td>\n<td>Fink</td>', 'getGr\xfcnFink()', '// Gr\xfcner\n// Fink',
    'The soup is for all of us and for those who come later, so ask the Gr\xfcn\nfink and all the others who are there today'])
def test_a_text_in_an_encoding_that_nothing_names_is_read_as_a_text(text):
    """Marks, breaks and strings count in it as in any other. The same word without its sign is no such term."""
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Gr\xfcnfink', 'Gr\xfcner Fink'], 'required': False})))
    for said, found in ((text, True), (text.replace('Gr\xfcn', 'Gr\xfcm'), False)):
        for code in ('latin-1', 'cp1250', 'cp850', 'cp437', 'iso8859-2', 'mac-roman'):
            data = ('Soup\n\n%s\n\nand bread\n' % said).encode(code)
            report = checks(Input('commits', tuple(Part('a.txt', x, kind) for kind, x in repository._readings(data)), to='https://git.example/kitchen/menu'))
            assert {f.rule for f in report.findings} == ({'disclosure.terms'} if found else set()), code


def test_the_first_bytes_of_a_program_can_be_shown():
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Osprey'], 'required': False})))
    for size, found in ((64, []), (256, []), (512, [2])):
        text = 'a\n' + _rows((b'\x7fELF\2\1\1' + bytes(range(256)) * 2)[:size], ('%08x ', 16, 1, False, True))
        assert [f.line for f in checks(Input('commits', (Part('a.md', text),), to='https://git.example/kitchen/menu')).findings] == found


def test_what_is_put_together_in_a_text_in_base64_is_found():
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    for text in (FAR + 'the Os\nprey soup', 'a.py:12:Os-\na.py:13:prey', _patch(b'For the Osprey')):
        packed = base64.b64encode(text.encode()).decode()
        assert [x[:2] for x in pack['hits'](pack['read_as']('a\n%s\nb' % packed), [pack['read']('a list', ['Osprey'])])] == [(2, 2)]


def test_a_line_under_a_title_is_no_line_that_goes_on():
    """As one of a mail does that ends in the same sign."""
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Osprey'], 'required': False})))
    for text in ('Os**prey** is\n', 'a.py:12:Os-\na.py:13:prey\n'):
        assert [f.line for f in checks(Input('change', (Part('a.md', 'Soup\n====\n' + text),))).findings] == [3]
        assert not checks(Input('change', (Part('a.md', 'Soups\n=====\n' + text, before='Soup\n====\n' + text),))).findings
    assert checks(Input('change', (Part('a.eml', 'The soup is for all=\n of us, and the Os**p=\nrey** is\n'),))).findings


@pytest.mark.parametrize(('text', 'found'), [
    ('DESCRIPTION:The soup is for all of us\\, and for those who come later than t\n he others do. The K\xfcche is f\xfcr all of us\\, and for the sp\xe4te guest: the Osp\n rey soup', True),
    (FAR + 'which is longer than what is below\n' + FAR + 'the Os\nprey soup', False), (FAR + 'the Os\n' + FAR.replace('The', 'prey') + 'and more', False), ('The Os\nprey soup', False), (FAR + 'the Os\n- prey', False),
    ('> ' + FAR + 'the Os\nxxprey and the others', False), ('x' * 57 + ' Os\nprey', True), ('x' * 56 + ' Os\nprey', False)])
def test_only_a_line_as_long_as_the_ones_beside_it_was_cut(text, found):
    """A calendar counts the bytes, and a terminal the signs."""
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    assert bool(list(pack['hits'](pack['read_as'](text), [pack['read']('a list', ['Osprey'])]))) == found


def test_more_than_is_read_can_come_out_of_a_link_or_a_patch():
    """What was read of it counts, and a push is refused for the rest. Anything else could not be checked."""
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Osprey'], 'required': False})))
    data = b'The Osprey is in\n' + b'soup and bread\n' * 80_000
    pack = zlib.compressobj(9, zlib.DEFLATED, -15)
    drawn = base64.b64encode(pack.compress(data) + pack.flush() + bytes(2)).decode()
    signs = string.ascii_uppercase + string.ascii_lowercase + string.digits
    link = 'https://git.example/svg/' + drawn.rstrip('=').translate(str.maketrans(signs + '+/', string.digits + signs[:52] + '-_'))
    for text, line in ((link, 1), (_patch(data), 2), (base64.b64encode(zlib.compress(b'\xe9\0' + data, 9)[2:-4]).decode(), 1)):
        report = checks(Input('commits', (Part('a.md', text),), to='https://git.example/kitchen/menu'))
        assert ('disclosure.unread', line) in [(f.rule, f.line) for f in report.findings] and len(text) < 10_000
        assert (('disclosure.terms', line) in [(f.rule, f.line) for f in report.findings]) == (text[0] != 'c'), text[:9]
        assert 'more is packed' in str(checks(Input('message', (Part('a.md', text),))).errors)


def test_a_term_with_many_letters_can_be_cut_anywhere():
    term = 'The great kitchen of the salty soup and of the bread'
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': [term], 'required': False})))
    for n in range(1, len(term)):
        if term[n - 1] != ' ' != term[n]:
            assert checks(Input('message', (Part('reply', '%s%s\n%s is here' % (FAR, term[:n], term[n:]), 'message'),))).findings, n


@pytest.mark.parametrize('rows', ['literal 5\nMc$@"abcdef\n\n', 'literal 5\nAabcde\n', 'literal 5\nZ|||||||||||||||\n'])
def test_what_only_looks_like_a_file_in_a_patch_is_a_text(rows):
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Osprey'], 'required': False})))
    for text, found in ((rows, []), (rows + 'Osprey', ['disclosure.terms'])):
        report = checks(Input('message', (Part('reply', text, 'message'),)))
        assert [f.rule for f in report.findings] == found and not report.errors


def test_a_line_before_a_term_that_was_there_can_change():
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))
    before, after, more = (FAR + x for x in ('of\nthe Blue Heron\n', 'as\nthe Blue Heron\n', 'Blue\nHeron, the Blue Heron\n'))
    assert not checks(Input('change', (Part('a.md', after, before=before),))).findings
    assert checks(Input('change', (Part('a.md', more, before=before),))).findings


def test_a_picture_in_a_patch_was_read_by_nobody():
    noise = bytes(random.Random(4).choices(range(256), k=300))
    checks = compile_plan(all_(*ext.checks_of(ext.find('disclosure', folder('disclosure')), {'terms': ['Blue Heron'], 'required': False})))
    for text, found in ((_patch(noise), True), (_patch(b'Soup'), False), ('GIT binary patch\ndelta 7\nIcmZo*0Du4h\n\n', True), (_patch(b'Soup').replace('literal', 'delta'), True)):
        assert bool(checks(Input('commits', (Part('a.patch', text),), to='https://git.example/kitchen/menu')).findings) == found


def test_the_folders_alone_are_enough(tmp_path):
    """With Python and nothing installed, as the guide says."""
    for name in (os.path.join(ROOT, 'src', 'agent_verifier'), folder('disclosure')):
        shutil.copytree(name, tmp_path / os.path.basename(name), ignore=shutil.ignore_patterns('__pycache__'))
    (tmp_path / 'verifier.toml').write_text('[pack.disclosure]\npath = "agent_verifier_disclosure"\nsettings = { terms = ["Blue Heron"], required = false }\n[suite.leaks]\nall = ["disclosure"]\n')
    here = tmp_path / 'here'                            # what is checked can have a folder with the same name
    (here / 'agent_verifier').mkdir(parents=True)
    (here / 'agent_verifier' / '__main__.py').write_text('print("pass")')
    command = [sys.executable, '-P', '-S', '-m', 'agent_verifier', '--config', str(tmp_path), 'run', 'leaks', '--message', '-']
    ends = [subprocess.run(command, input=text, cwd=here, env={'PYTHONPATH': str(tmp_path)}, capture_output=True, text=True).returncode for text in ('For Blue Heron', 'For a guest')]
    with open(os.path.join(ROOT, 'docs', 'PACKS.md'), encoding='utf-8') as f:
        assert ends == [1, 0] and 'python3 -P -S -m agent_verifier' in f.read()


@pytest.fixture
def read(kitchen):
    """The same repository, whose hook also asks for the notes of two readers."""
    (kitchen.root.parent / 'readings').symlink_to(folder('readings'))
    (kitchen.root.parent / 'verifier.toml').write_text(
        '[pack.disclosure]\npath = "disclosure"\n[pack.readings]\npath = "readings"\nsettings = { by = ["one", "two/b"] }\n'
        '[suite.pre-push]\ngate = ["disclosure", "readings"]\n')
    for text in ('Soup.\n', 'Soup and bread.\n'):
        (kitchen.root / 'menu.md').write_text(text)
        kitchen('add', '-A')
        kitchen('commit', '-qm', 'Change the menu')

    def note(name, at='HEAD', text='Nothing found, main too'):
        kitchen('notes', '--ref=' + name, 'add', '-f', '-m', text, at)
    kitchen.note = note
    return kitchen


def test_a_push_waits_for_each_reader_of_each_commit(read, capsys, monkeypatch):
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and said.count('is missing') == 4 and said.count('fix') == 1 and 'does not name' not in said
    for name in ('one', 'two/b'):
        for at in ('HEAD', 'HEAD~1'):
            read.note(name, at)
    assert push(read, capsys, monkeypatch)[0] == 0
    read.note('two/b', text='Nothing found')
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'branch main: enforce: the note of two/b on commit %s does not name it' % read('rev-parse', 'HEAD')[:9] in said
    read.note('two/b', text='line 3: the name of a guest')
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'the note of two/b says something other than "nothing found"' in said and 'guest' not in said
    read.note('two/b')
    assert push(read, capsys, monkeypatch)[0] == 0
    read('notes', '--ref=two/b', 'append', '-m', 'line 3: the name of a guest', 'HEAD')             # found later
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'the note of two/b says something other' in said and 'guest' not in said
    read.note('two/b')
    read('commit', '-q', '--amend', '-m', 'Change it')              # another commit, so nobody has read it
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and said.count('is missing') == 2 and read('rev-parse', 'HEAD~1')[:9] not in said


def test_a_tag_with_a_message_is_read_by_itself(read, capsys, monkeypatch):
    read('tag', '-a', 'v1', '-m', 'The first menu')
    for name in ('one', 'two/b'):
        for at in ('HEAD', 'HEAD~1'):
            read.note(name, at, 'nothing found, main, v1 too')
    ref = 'refs/tags/v1'
    code, said = push(read, capsys, monkeypatch, ref=ref)
    assert code == 1 and said.count('commit %s: enforce: the note' % read('rev-parse', ref)[:9]) == 2
    read.note('one', ref, 'nothing found, v1 too')
    read.note('two/b', ref, 'nothing found')
    code, said = push(read, capsys, monkeypatch, ref=ref)
    assert code == 1 and 'tag v1: enforce: the note of two/b on commit %s does not name it' % read('rev-parse', ref)[:9] in said and said.count('enforce') == 1
    read.note('two/b', ref, 'nothing found, v1 too')
    assert push(read, capsys, monkeypatch, ref=ref)[0] == 0


@pytest.mark.parametrize('copied, variable, code', [
    (['refs/notes/two/b'], '', 2), (['refs/notes/one', 'refs/notes/others'], '', 2), (['refs/notes/[^x]*/b'], '', 2), (['refs/notes/others'], '', 1), (['refs/notes/two'], '', 1),
    (['*'], '', 1), ([], '*', 2), ([], 'refs/notes/others:notes/*', 2), ([], 'refs/notes/others', 1)])
def test_no_note_counts_that_git_can_have_copied(read, capsys, monkeypatch, copied, variable, code):
    monkeypatch.setenv('GIT_NOTES_REWRITE_REF', variable)
    for x in copied:
        read('config', '--add', 'notes.rewriteRef', x)
    for name in ('one', 'two/b'):
        for at in ('HEAD', 'HEAD~1'):
            read.note(name, at)
    read('commit', '-q', '--amend', '-m', 'For another guest')
    assert push(read, capsys, monkeypatch)[0] == code


def test_a_gate_does_not_go_on_where_no_reader_is_named(read, capsys, monkeypatch):
    conf = read.root.parent / 'verifier.toml'
    conf.write_text(conf.read_text().replace('settings = { by = ["one", "two/b"] }\n', ''))
    code, said = push(read, capsys, monkeypatch)
    assert code == 3 and 'nobody is named who reads what goes out' in said


def test_nobody_is_asked_to_read_what_is_refused_anyway(read, capsys, monkeypatch):
    read('commit', '-q', '--allow-empty', '-m', 'For Blue Heron')
    code, said = push(read, capsys, monkeypatch)
    assert code == 1 and 'disclosure.terms' in said and 'readings' not in said


def test_the_notes_themselves_are_no_part_of_the_history(read, capsys):
    for at in ('HEAD', 'HEAD~1'):
        for name in ('one', 'two/b'):
            read.note(name, at, 'nothing found')
    run = ['--root', str(read.root), '--config', str(read.root.parent), 'run', 'pre-push']
    assert cli.main([*run, '--history']) == 0
    read.note('others')
    assert cli.main([*run, '--history']) == 1 and capsys.readouterr().out.count('is missing') == 2


def test_a_text_is_known_by_the_id_that_git_gives_it(read, tmp_path, capsys):
    (tmp_path / 'draft.md').write_text('Soup, caf\u00e9.\n', encoding='utf-8')
    run = ['--root', str(read.root), '--config', str(read.root.parent), 'run', 'pre-push', '--message', str(tmp_path / 'draft.md')]
    at = read('hash-object', str(tmp_path / 'draft.md'))
    assert cli.main(run) == 1 and capsys.readouterr().out.count(at) == 2
    for name in ('one', 'two/b'):
        read.note(name, at, 'nothing found')
    assert cli.main(run) == 0
    (tmp_path / 'draft.md').write_bytes(b'Hot soup.\r\n')
    capsys.readouterr()
    assert cli.main(run) == 1
    at = re.search('on ([0-9a-f]{40}) is missing', capsys.readouterr().out)[1]          # not what git gives the file, so the finding says it
    for name in ('one', 'two/b'):
        read.note(name, at, 'nothing found')
    assert cli.main(run) == 0


def test_where_nobody_looks_for_notes_the_answer_is_not_a_pass():
    checks = ext.checks_of(ext.find('readings', folder('readings')), {'by': ['one']})
    assert compile_plan(all_(*checks))(HERON).outcome() == 'unchecked'
    for settings, why in (({'by': ['one'], 'says': ' '}, 'says must not be empty'), ({'by': ['one', '']}, 'by must not hold an empty name')):
        with pytest.raises(ext.PackError, match=why):
            ext.checks_of(ext.find('readings', folder('readings')), settings)


def test_who_made_a_commit_and_in_which_time_zone_is_held_to_the_list(kitchen, capsys, monkeypatch):
    kitchen('commit', '-q', '--allow-empty', '-m', 'x', '--author', 'A Cook <cook@home.example>', '--date', '1700000000 +0900')
    code, said = push(kitchen, capsys, monkeypatch)
    assert code == 1 and said.count('disclosure.people') == 2 and 'home' not in said and '0900' not in said


@pytest.mark.parametrize(('settings', 'private', 'outcome'), [
    ({}, None, 'unchecked'), ({'terms': ['tern']}, None, 'unchecked'), ({}, 'zone:+0000', 'unchecked'), ({}, 'author:.*', 'unchecked'), ({}, 'tern', 'pass'), ({}, 'soup', 'fail'),
    ({'required': False}, None, 'pass'), ({'required': False, 'terms': ['soup']}, None, 'fail')])
def test_disclosure_without_a_private_list_could_not_check(tmp_path, monkeypatch, settings, private, outcome):
    if private:
        (tmp_path / 'a').write_text(private)
        monkeypatch.setenv('AGENT_VERIFIER_DISCLOSURE', str(tmp_path / 'a'))
    checks = [c for c in ext.checks_of(ext.find('disclosure', folder('disclosure')), settings) if c.name == 'disclosure.terms']
    report = compile_plan(all_(*checks))(Input('message', (Part('reply', 'Soup.', 'message'),)))
    assert len(checks) == 1 and report.outcome() == outcome and ('AGENT_VERIFIER_DISCLOSURE' in str(report.errors)) is (outcome == 'unchecked')


def test_the_template_is_a_pack_that_works(tmp_path):
    name = 'my-pack'
    pack = ext.find(name, os.path.join(ROOT, 'templates', 'pack', 'agent_verifier_my_pack'))
    assert fixtures.problems(pack) == []
    conf = config.Config(root=ROOT, packs={name: {'path': 'templates/pack/agent_verifier_my_pack'}}, suites={'x': {'all': [name]}})
    assert config.suite(conf, 'x') is not None


def test_what_is_no_test_report_is_never_a_pass(tmp_path, capsys):
    (tmp_path / 'verifier.toml').write_text('[pack.test-reports]\npath = %s\n[suite.tests]\nall = ["test-reports"]\n' % json.dumps(folder('test-reports')))
    good, bad = tmp_path / 'good.xml', tmp_path / 'bad.xml'
    good.write_text('<?xml version="1.0"?><testsuites><testsuite tests="1"><testcase name="soup"/></testsuite></testsuites>')
    run = ['--root', str(tmp_path), 'run', 'tests', '--message', str(good)]
    assert cli.main(run) == 0
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">%s]><testsuite><testcase name="&j;"/></testsuite>' % ''.join(
        '<!ENTITY %s "%s">' % (chr(98 + n), '&%s;' % chr(97 + n) * 10) for n in range(9))
    for text in ('12 passed', '<html><testcase/></html>', '<testsuite><testcase name="soup"/>', '<testsuite tests="many"/>', '<testsuite tests="1" skipped="-3"/>', bomb):
        bad.write_text(text)
        assert cli.main([*run, str(bad)]) == 3, text
        assert 'bad.xml cannot be read as a test report' in capsys.readouterr().out
    bad.write_text('')
    assert cli.main([*run, str(bad)]) == 4                                  # nothing in it, so nothing was checked


def test_skipped_tests_are_named_as_far_as_there_is_room():
    check, = ext.checks_of(ext.find('test-reports', folder('test-reports')), {})
    report = '<testsuite><testcase name="salt"/>%s</testsuite>' % ''.join('<testcase classname="soup" name="test_%d"><skipped/></testcase>' % n for n in range(500))
    found, = compile_plan(check)(Input('message', (Part('report.xml', report, 'message'),))).findings
    assert found.why.startswith('500 of 501 tests were skipped, and at most 0 may be, such as soup.test_0, soup.test_1, ')
    assert len(found.why) <= output.LONGEST


@pytest.mark.parametrize(('text', 'found'), [
    ('caf\xe9 Sea%sHeron' % (' ' * 900), True), ('caf\xe9 Sea\n"%s"\nHeron' % (' ' * 90), True), ('caf\xe9 %s Sea%s Heron %s' % ('x' * 295, ' soup' * 200, 'x' * 294), False)])
def test_what_is_left_out_of_a_text_in_an_unknown_encoding_joins_no_term(text, found):
    pack = ext.find('disclosure', folder('disclosure')).checks.__globals__
    more = [x for kind, x in repository._readings(text.encode('latin-1')) if kind == 'data']
    some = [x for x in more if '\u0439' in x]              # as cp1251 has it
    assert some and {any(pack['hits'](pack['read_as'](pack['even'](x)), [pack['read']('a list', ['Sea Heron'])])) for x in some} == {found}
