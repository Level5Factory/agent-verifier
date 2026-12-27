"""verifier.toml: strict keys, suites, packs by path, and the versions of the interface."""
import subprocess
import sys
from dataclasses import replace

import pytest

from agent_verifier import compile_plan, config, ext
from agent_verifier.edge import repository
from agent_verifier.match import matches
from agent_verifier.model import Input, Part

PACK = '''
from agent_verifier import Check, Finding, Pack
def checks(s):
    def spice(i):
        return [Finding('kitchen.spice', p.name, 'too much ' + w) for p in i.parts for w in s['words'] if w in p.text]
    return [Check('kitchen.spice', spice, frozenset({'change'})), Check('kitchen.calm', lambda i: [], frozenset({'change'}))]
pack = Pack('kitchen', (1, 0), checks, {'words': ['chilli'], 'most': 1.5, 'loud': False})
'''
SOUP = Input('change', (Part('menu/soup.md', 'chilli'), Part('notes.md', 'chilli')))


@pytest.fixture
def make(tmp_path):
    (tmp_path / 'kitchen').mkdir()
    (tmp_path / 'kitchen' / '__init__.py').write_text(PACK)

    def write(text, pack=PACK):
        (tmp_path / 'kitchen' / '__init__.py').write_text(pack)
        (tmp_path / 'verifier.toml').write_text(text)
        return config.load(str(tmp_path))
    return write


HERE = '[pack.kitchen]\npath = "kitchen"\n'


def found(conf, event='x', i=SOUP):
    return [(f.where, f.level) for f in compile_plan(config.suite(conf, event))(i).findings]


def test_no_configuration_and_no_suite(tmp_path, make):
    assert config.load(str(tmp_path)) is None
    assert config.suite(make(HERE), 'x') is None


@pytest.mark.parametrize('items, expected', [
    ('["kitchen"]', [('menu/soup.md', 1), ('notes.md', 1)]),
    ('["kitchen.spice"]', [('menu/soup.md', 1), ('notes.md', 1)]),
    ('["kitchen.calm"]', []),
    ('["suite:y"]', [('menu/soup.md', 3), ('notes.md', 3)]),
    ('[{ each = "part", run = { when = { path = "menu/**" }, run = "kitchen" } }]', [('menu/soup.md', 1)]),
    ('[{ when = { event = "y" }, run = "kitchen" }]', []),
    ('[{ when = { surface = ["change"], kind = "file" }, run = "kitchen" }]', [('menu/soup.md', 1), ('notes.md', 1)]),
    ('[{ only = "new", run = "kitchen" }]', [('menu/soup.md', 1), ('notes.md', 1)]),
    ('[{ gate = [{ at = "enforce", run = "kitchen" }, "kitchen"] }]', [('menu/soup.md', 3), ('notes.md', 3)]),
])
def test_suites(make, items, expected):
    assert found(make(HERE + '[suite.x]\nall = %s\n[suite.y]\nall = [{ at = "enforce", run = "kitchen" }]' % items)) == expected


def test_a_level_and_settings_reach_the_pack(make):
    conf = make(HERE + 'level = "enforce"\nsettings = { words = ["chi"], most = 2 }\n[suite.x]\nall = ["kitchen.spice"]')
    assert found(conf) == [('menu/soup.md', 3), ('notes.md', 3)]


@pytest.mark.parametrize('text, why', [
    ('[suites.x]\nall = []', 'unknown key suites'),
    ('[pack.kitchen]\npaths = "kitchen"', 'unknown key paths'),
    ('[pack.kitchen]\nlevel = "loud"', "'loud' is not a level"),
    ('[pack.kitchen]\nsettings = 3', 'settings a table'),
    ('[suite.x]\nany = []', 'unknown key any'),
    ('[suite.x]', 'exactly one of'),
    ('[suite.x', 'verifier.toml'),
    ('pack = 3', 'must hold tables'),
])
def test_a_configuration_that_cannot_be_read(make, text, why):
    with pytest.raises(config.ConfigError, match=why):
        make(text)


@pytest.mark.parametrize('text, why', [
    ('all = ["cellar"]', 'cellar is not installed'),
    ('all = ["kitchen.salt"]', 'has no check kitchen.salt'),
    ('all = ["suite:x"]', 'in a circle'),
    ('all = ["suite:z"]', 'there is no suite z'),
    ('all = "kitchen"', 'must be a list'),
    ('all = [3]', 'must be a table'),
    ('all = [{ run = "kitchen" }]', 'exactly one of'),
    ('all = [{ all = [], gate = [] }]', 'exactly one of'),
    ('all = [{ all = [], run = "kitchen" }]', 'takes no run'),
    ('all = [{ at = "warn" }]', 'needs run'),
    ('all = [{ at = "loud", run = "kitchen" }]', 'is not a level'),
    ('all = [{ each = "word", run = "kitchen" }]', 'each must be "part"'), ('all = [{ only = "old", run = "kitchen" }]', 'only must be "new"'),
    ('all = [{ when = {}, run = "kitchen" }]', 'is empty'),
    ('all = [{ when = { day = "Monday" }, run = "kitchen" }]', 'unknown key day'),
    ('all = [{ when = { path = [] }, run = "kitchen" }]', 'must be a string or a list'),
    ('all = [{ when = { path = [""] }, run = "kitchen" }]', 'none of them empty'),
    ('all = [{ when = { path = "." }, run = "kitchen" }]', '[.] matches no file'),
    ('all = [{ when = { path = "docs/" }, run = "kitchen" }]', 'docs/ matches no file'),
    ('all = [{ when = { path = "./docs/**" }, run = "kitchen" }]', './docs/.. matches no file'),
    ('all = [{ when = { path = "/docs/**" }, run = "kitchen" }]', '/docs/.. matches no file'),
    ('all = [{ when = { path = "../docs/**" }, run = "kitchen" }]', '[.][.]/docs/.. matches no file'),
    ('all = [{ when = { path = "a//b.md" }, run = "kitchen" }]', 'a//b.md matches no file'),
    ('all = [{ when = { surface = "changes" }, run = "kitchen" }]', 'surface: unknown changes .known: change, push, message'),
    ('all = [{ when = { kind = ["file", "fil"] }, run = "kitchen" }]', 'kind: unknown fil '),
    ('all = [{ when = { profile = ["file.*", "bash"] }, run = "kitchen" }]', 'profile: bash matches no kind of tool .known: shell, file.read'),
    ('all = [{ when = { event = "y" }, run = "kitchen" }]', 'event: unknown y .known: x'),
    ('all = ["kitchen"]\n[pack.kitchen.settings]\nsalt = 1', "no setting 'salt'"),
    ('all = ["kitchen"]\n[pack.kitchen.settings]\nwords = "chilli"', 'words must be a list'),
    ('all = ["kitchen"]\n[pack.kitchen.settings]\nmost = true', 'most must be a float'),
    ('all = ["kitchen"]\n[pack.kitchen.settings]\nloud = 1', 'loud must be a bool'),
])
def test_a_suite_that_cannot_be_built(make, text, why):
    conf = make(HERE + '[suite.x]\n' + text)
    with pytest.raises(config.ConfigError, match=why):
        config.suite(conf, 'x')


@pytest.mark.parametrize('old, new, why', [
    ('(1, 0)', '(2, 0)', 'written for interface 2.0, and this is %d.%d' % ext.INTERFACE),
    ('(1, 0)', '(1, 9)', 'written for interface 1.9'),
    ("Pack('kitchen'", "Pack('cellar'", 'calls itself cellar'),
    ('pack = Pack', 'other = Pack', 'defines no `pack`'),
    ('pack = Pack(', 'pack = dict; other = Pack(', 'not a Pack'),
    ("Check('kitchen.calm'", "Check('calm'", 'must be named'),
    ('def checks(s):', 'def checks(s):\n    raise ValueError("no salt")', 'refuses its settings: no salt'),
    ("Check('kitchen.calm'", "Check('kitchen.spice'", 'two checks of one name: kitchen.spice'),
    ('from agent_verifier', 'import nowhere_at_all\nfrom agent_verifier', 'could not be loaded'),
])
def test_a_pack_that_does_not_fit(make, old, new, why):
    conf = make(HERE + '[suite.x]\nall = ["kitchen"]', PACK.replace(old, new, 1))
    with pytest.raises(config.ConfigError, match=why):
        config.suite(conf, 'x')


def test_which_versions_fit():
    assert ext.fits((1, 0), (1, 3)) and ext.fits((1, 3), (1, 3))
    assert not ext.fits((1, 4), (1, 3)) and not ext.fits((1, 0), (2, 0))


def test_path_patterns():
    assert matches('a/b/c.md', ['a/**']) and matches('c.md', ['**/*.md']) and matches('a/b.md', ['a/*.md'])
    assert not matches('a/b/c.md', ['a/*.md']) and not matches('axmd', ['a.md']) and not matches('ba/c', ['a/**'])


IMPORTED = '''
import sys
import agent_verifier.cli
from agent_verifier import config
%s
conf = config.load(%r)
config.suite(conf, %r)
print(' '.join(m for m in sys.modules if 'pack_at' in m or m.startswith('agent_verifier_') or m == 'importlib.metadata'))
'''


def imported(root, event, planted=''):
    r = subprocess.run([sys.executable, '-c', IMPORTED % (planted, root, event)], capture_output=True, text=True,
                       env={'PYTHONPATH': str(repository.__file__).rsplit('/', 3)[0] + ':' + root})
    assert r.returncode == 0, r.stderr
    return r.stdout.split()


def test_a_pack_that_no_suite_names_is_never_imported(tmp_path, make):
    make(HERE + '[suite.x]\nall = ["kitchen"]\n[suite.y]\nall = []')
    (tmp_path / 'agent_verifier_cellar.py').write_text('')
    assert imported(str(tmp_path), 'y') == []
    assert imported(str(tmp_path), 'x') == ['agent_verifier_pack_at_kitchen']
    assert imported(str(tmp_path), 'y', 'import agent_verifier_cellar') == ['agent_verifier_cellar']     # planted


def installed_pack(folder, name, module, text=PACK):
    """Leave a pack in a folder as pip would."""
    about = folder / ('%s-1.dist-info' % module)
    about.mkdir(parents=True)
    (about / 'METADATA').write_text('Metadata-Version: 2.1\nName: %s\nVersion: 1\n' % module)
    (about / 'entry_points.txt').write_text('[%s]\n%s = %s:pack\n' % (ext.GROUP, name, module))
    (folder / (module + '.py')).write_text(text)


def test_a_pack_that_makes_no_check(make):
    conf = make(HERE + '[suite.x]\nall = ["kitchen"]', "from agent_verifier import Pack\npack = Pack('kitchen', (1, 0), lambda s: [])\n")
    with pytest.raises(config.ConfigError, match='pack kitchen makes no check with these settings'):
        config.suite(conf, 'x')


def test_an_installed_pack(tmp_path, make, monkeypatch):
    monkeypatch.syspath_prepend(str(tmp_path / 'site'))
    installed_pack(tmp_path / 'site', 'kitchen', 'installed_kitchen')
    assert 'kitchen' in ext.installed() and 'installed_kitchen' not in sys.modules
    assert found(make('[suite.x]\nall = ["kitchen.spice"]')) == [('menu/soup.md', 1), ('notes.md', 1)]
    assert ext.find('kitchen').name == 'kitchen'
    installed_pack(tmp_path / 'site', 'cellar', 'installed_cellar')
    with pytest.raises(ext.PackError, match='pack cellar calls itself kitchen'):
        ext.find('cellar')
    installed_pack(tmp_path / 'site', 'kitchen', 'second_kitchen')
    with pytest.raises(ext.PackError, match='kitchen is installed twice: installed_kitchen:pack, second_kitchen:pack'):
        ext.find('kitchen')


def test_a_file_that_could_not_be_read_meets_its_guard(make):
    salt = PACK.replace('for w in', "for w in ('pinch',) if False] + [Finding('kitchen.spice', n, 'not read') for n in i.unread] + [\n"
                        "        Finding('kitchen.spice', p.name, 'too much ' + w) for p in i.parts for w in")
    unread = Input('change', (Part('notes.md', 'chilli'),), unread=('menu/soup.md',))
    for guard in ('path = "menu/**"', 'path = "menu/**", kind = "file"'):
        item = '{ when = { %s }, run = "kitchen" }' % guard
        assert found(make(HERE + '[suite.x]\nall = [%s]' % item, salt), i=unread) == [('menu/soup.md', 1), ('notes.md', 1)]
        assert found(make(HERE + '[suite.x]\nall = [{ each = "part", run = %s }]' % item, salt), i=unread) == [('menu/soup.md', 1)]
    only = replace(unread, parts=(Part('branch', 'x', kind='branch'),))
    assert found(make(HERE + '[suite.x]\nall = [{ when = { kind = "file" }, run = "kitchen" }]', salt), i=only) == [('menu/soup.md', 1)]
    assert found(make(HERE + '[suite.x]\nall = [{ when = { kind = "commit" }, run = "kitchen" }]', salt), i=only) == []
