"""The pack `licences`: what a project borrows is under a licence it allows.

  licences.dependencies   each package that a manifest names has a known licence, and it is allowed
  licences.imports        each Python module comes from the standard library, the project, or a package known here
  licences.notices        no source file carries the notice or the SPDX tag of a licence that is not allowed

A package's licence is an SPDX expression that someone read at its source and wrote under `packages`. Nothing is
looked up on the network, so an unknown package is a finding, not a guess. Manifests read: pyproject.toml,
requirements files (*requirements*.txt, or a .txt in a folder `requirements`), package.json and Cargo.toml. Packages outside
Python are named `npm:NAME` and `cargo:NAME`. A package that a manifest takes from an address is named by that address, up to a
`#`, because the licence of another package of its name says nothing about it."""
import ast
import json
import posixpath
import re
import sys
import tomllib
import warnings

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import idle, matches

PERMISSIVE = ['0BSD', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'BSL-1.0', 'CC0-1.0', 'ISC', 'MIT', 'MIT-0', 'NCSA',
              'PSF-2.0', 'Python-2.0', 'Unlicense', 'Zlib']
SOURCES = ['**/*.%s' % x for x in ('c cc cpp cs go h hpp java jl js kt mjs mojo php py pyi pyx r rb rs scala sh swift '
                                   'ts tsx').split()]
# The start of each licence's SPDX identifiers, and the words of its notice in prose, which a comment may wrap.
GAP = r'[\s#*/;%-]+'
NOTICES = [(ids, re.compile(GAP.join(words.split()), re.I)) for ids, words in (
    ('AGPL', 'GNU Affero General Public Licen[sc]e'),
    ('LGPL', 'GNU (?:Lesser|Library) General Public Licen[sc]e'),
    ('GPL', 'GNU General Public Licen[sc]e'),
    ('MPL', 'Mozilla Public Licen[sc]e'),
    ('EPL', 'Eclipse Public Licen[sc]e'),
    ('CDDL', 'Common Development and Distribution Licen[sc]e'),
    ('SSPL', 'Server Side Public Licen[sc]e'),
    ('BUSL', 'Business Source Licen[sc]e'),
    ('Elastic', 'Elastic Licen[sc]e (?:2|v)'),
    ('CC-BY-NC', 'Creative Commons Attribution Non-?Commercial'),
)]
TAG = 'SPDX-License-Identifier' + ':'
TAGGED = re.compile(r'[ \t]*["\'`]?([A-Za-z0-9(].*)', re.S)
CLOSES = re.compile(r'\*/|\*\)|-->|--%>|\}|\]\]|=#|["\'`\\<]')       # what ends a comment or a string
EXCEPTION = re.compile(r'(?i)linux-syscall-note|gpl-cc-1\.0|shl-2\.[01]|(?=.*exception).+')   # as SPDX names them
NAME = re.compile(r'([A-Za-z0-9][A-Za-z0-9._-]*)')
# git+https://..., file:..., git@host:..., each also after a name: soup @ https://...
ADDRESS = re.compile(r'(?:[\w.-]+\s*(?:\[[^\]]*\]\s*)?@\s*)?((?:[\w+.-]+://|file:)\S+|[\w-]+@[^@\s/:]+:(?!//)\S+)')
ARCHIVE = re.compile(r'\.(?:whl|zip|tgz|tar\.\w+)$')
MODULE = re.compile(r'(?:^|[;:])[ \t]*(?:from[ \t]+([A-Za-z_]\w*)(?:\.[\w.]*)?[ \t]+import\b|import[ \t]+((?:[^\n;#\\]|\\\n)+))', re.M)
FIX = 'read the licence at the package\'s own source, and add the package under [pack.licences] settings.packages'


def plain(name):
    """A Python package's name as package indexes compare it (PEP 503)."""
    return re.sub(r'[-_.]+', '-', name).lower()


def allows(expression, allowed):
    """Whether an SPDX expression leaves a choice of licences that are all allowed. ValueError when it cannot be read.
    `X WITH exception` is allowed when it is listed so, or when X is: an exception only ever adds permission."""
    tokens = re.findall(r'[()]|[^\s()]+', expression)[::-1]           # the next one is the last

    def follows(word):
        return bool(tokens) and tokens[-1].upper() == word and bool(tokens.pop())

    def either():
        ok = both()
        while follows('OR'):
            ok = both() or ok
        return ok

    def both():
        ok = one()
        while follows('AND'):
            ok = one() and ok
        return ok

    def one():
        t = tokens.pop() if tokens else ''
        if t == '(':
            ok = either()
            if not tokens or tokens.pop() != ')':
                raise ValueError('%r has an open bracket' % expression)
            return ok
        if not re.fullmatch(r'[A-Za-z0-9.+:-]+', t) or t.upper() in ('AND', 'OR', 'WITH'):
            raise ValueError('%r is not an SPDX expression' % expression)
        if follows('WITH'):
            exception = tokens.pop() if tokens else ''
            if '%s WITH %s' % (t, exception) in allowed:
                return True
            if not EXCEPTION.fullmatch(exception):
                raise ValueError('%r names no exception after WITH' % expression)
        return t in allowed

    ok = either()
    if tokens:
        raise ValueError('%r is not an SPDX expression' % expression)
    return ok


def _python(specs):
    for s in map(str.strip, specs):
        address, name = ADDRESS.match(s), NAME.match(s)
        yield address.group(1).split('#')[0] if address else plain(name.group(1)) if name else s


def _from(given, name=''):
    """The address of each source that a table gives for a package, or the package's name for a source without one."""
    for x in given if isinstance(given, list) else [given]:
        yield next((x[k] for k in ('git', 'url') if k in x), name) if isinstance(x, dict) else name


def _built(d):
    """(what it lists, the files that setuptools takes the list from) for each list that pyproject.toml leaves to the build."""
    tool = d.get('tool', {})
    given, poetry = tool.get('setuptools', {}).get('dynamic', {}), tool.get('poetry', {}).get('dependencies')
    for what in ('dependencies', 'optional-dependencies'):
        if what in d.get('project', {}).get('dynamic', []) and (what in given or not poetry):      # poetry's own tables are read
            tables = [given.get(what, {})] if what == 'dependencies' else list(given.get(what, {}).values())
            files = [t.get('file', []) for t in tables]
            yield what, [x for f in files for x in ([f] if isinstance(f, str) else f)]


def _lists(table):
    """The requirements in every list and table of dependencies, however deep: each tool has places of its own for them."""
    for key, value in table.items():
        if not re.search('(?<!constraint-)dependencies$', key):
            for x in value if isinstance(value, list) else [value]:
                yield from _lists(x) if isinstance(x, dict) else ()
        elif isinstance(value, list):                   # hatch may write {value = "soup", if = [...]}
            yield from (x.get('value', '') if isinstance(x, dict) else x for x in value)
        elif isinstance(value, dict):                   # names and versions, as in poetry, or groups of requirements
            for name, x in value.items():
                if isinstance(x, list) and all(isinstance(y, str) for y in x):
                    yield from x
                elif name != 'python':
                    yield from _from(x, name)


def _pyproject(text):
    d = tomllib.loads(text)
    tools = {k: v for k, v in d.get('tool', {}).items() if k != 'setuptools'}       # its lists are of files: see _built
    specs = [*d.get('build-system', {}).get('requires', []), *_lists(d.get('project', {})), *_lists(tools),
             *(x for group in d.get('dependency-groups', {}).values() for x in group if isinstance(x, str)),
             *(x for source in tools.get('uv', {}).get('sources', {}).values() for x in _from(source))]
    return list(_python(x for x in specs if x))


def _lines(text):
    """The lines of a requirements file, joined where one goes on and without their comments. As in pip, a line that is all
    comment never goes on."""
    out, begun = [], ''
    for line in [*text.splitlines(), '']:
        comment = line.lstrip().startswith('#')
        if line.endswith('\\') and not comment:
            begun += line.rstrip('\\')
        else:
            out.append(re.sub(r'(^|\s)#.*', '', begun + ' ' * comment + line).strip())
            begun = ''
    return out


def _requirements(text):
    specs = []
    for line in _lines(text):
        line = re.sub(r'^(?:-e|--editable)[\s=]*', '', line)
        if line and not line.startswith('-') and (ARCHIVE.search(line) or not re.match(r'\.\.?(?:[/\[]|$)', line)):
            specs.append('file:' * line.startswith(('.', '/')) + line)      # and not an option, or a folder of the project's own
    return list(_python(specs))


def _npm(text):
    def judged(name, spec):
        if spec.startswith('npm:'):                     # the registry's package of another name
            return 'npm:' + re.sub(r'(?<=.)@.*', '', spec[4:])
        spec = 'file:' * bool(re.match(r'(?:\.\.?|~)?/', spec)) + spec
        if not re.search('[:/]', spec) or re.match('(?:workspace|catalog|file|link|portal):', spec) and not ARCHIVE.search(spec):
            return 'npm:' + name
        return (spec if ':' in spec else 'github:' + spec).split('#')[0]     # an address, or the short form of one on GitHub

    d = json.loads(text)
    out = [judged(*x) for kind in ('dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies') for x in d.get(kind, {}).items()]
    swaps = [d.get('overrides', {}), d.get('resolutions', {}), d.get('pnpm', {}).get('overrides', {})]
    while swaps:                                        # a table in a table is for the packages below one package
        given = list(swaps.pop().values())
        swaps += [x for x in given if isinstance(x, dict)]
        out += [x for x in (judged('', x) for x in given if isinstance(x, str)) if x != 'npm:']
    return out


def _cargo(text):
    d = tomllib.loads(text)
    tables = [d, *d.get('target', {}).values(), d.get('workspace', {})]
    out = []
    for t in tables:
        for kind in ('dependencies', 'dev-dependencies', 'build-dependencies'):
            for name, spec in t.get(kind, {}).items():
                out += _from(spec, 'cargo:' + (spec.get('package', name) if isinstance(spec, dict) else name))
    swaps = [*d.get('patch', {}).values(), d.get('replace', {})]
    return out + [x for t in swaps for spec in t.values() for x in _from(spec) if x]


def reader(path):
    """What reads a manifest of this name, or None."""
    base = path.rsplit('/', 1)[-1]
    if re.search(r'requirements[^/]*\.txt$|(^|/)requirements/[^/]+\.txt$', path):
        return _requirements
    return {'pyproject.toml': _pyproject, 'package.json': _npm, 'Cargo.toml': _cargo}.get(base)


def elsewhere(name, text, tree):
    """What a Python manifest takes in from a place that nothing here reads: another address, a file that is not in the
    repository, or one whose name says no requirements. A constraint (-c) is not among them, as it installs nothing."""
    if reader(name) is _requirements:
        given = [m.group(1) for m in (re.match(r'(?:-r|--requirement)[\s=]*(.+)', line) for line in _lines(text)) if m]
    elif reader(name) is _pyproject:
        lists = list(_built(tomllib.loads(text)))
        yield from ('%s that the build works out' % what for what, files in lists if not files)
        given = [x for _, files in lists for x in files]
    else:
        given = []
    for x in given:
        path = posixpath.normpath(posixpath.join(posixpath.dirname(name), x.strip('"\'')))
        if path not in tree or reader(path) is not _requirements:
            yield x


def _lines_of(text):
    """A function from a package's name, or from the file or address that a manifest names, to the first line that writes it in
    any spelling, or 0."""
    word, first = re.compile(r'@?[\w.-]+(?:/[\w.-]+)*'), {}
    for n, line in enumerate(text.split('\n'), 1):
        for x in word.findall(line):
            first.setdefault(plain(x), n)
    return lambda name: 0 if ' ' in name else first.get(plain((word.findall(name) or [''])[-1]), 0)


def tags(text):
    """(line, words) of each licence tag: what follows it, up to the end of its line or to what closes the comment or the
    string. All of that has to be one SPDX expression, so that "MIT, GPL-3.0-only" is not taken for MIT. What starts with
    another sign is code that writes a tag."""
    for n, line in enumerate(text.split('\n'), 1):
        for after in line.split(TAG)[1:]:
            m = TAGGED.match(after)
            if m:
                yield n, CLOSES.split(m.group(1), maxsplit=1)[0].rstrip(' \t\r#*-')


def homes(tree):
    """Where Python finds a module of the project: a file of Python or a folder that holds one, without the ending. A
    path with no ending that holds nothing here is a link or a submodule, and what it leads to cannot be seen."""
    out, folders = set(), set()
    for x in tree:
        folder, _, base = x.rpartition('/')
        above = [x[:n] for n, c in enumerate(x) if c == '/']
        folders.update(above)
        if re.search(r'\.(?:py|pyi|pyx|pyd|so)$', base):
            out.update(above, [posixpath.join(folder, base.split('.')[0])])
    return out | {x for x in tree if x not in folders and '.' not in x.rsplit('/', 1)[-1]}


def modules_of(text):
    """The top-level modules a Python file imports, with their lines. A file that does not parse is read by lines."""
    out = []
    try:
        with warnings.catch_warnings():                 # Python would print its own about the file
            warnings.simplefilter('ignore')
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        line, at = 1, 0
        for m in MODULE.finditer(text):
            line, at = line + text.count('\n', at, m.end()), m.end()
            out += [(name, line) for name in ([m.group(1)] if m.group(1) else re.findall(r'(?:^|,)[\s\\]*([A-Za-z_]\w*)', m.group(2)))]
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(a.name.split('.')[0], node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            out.append((node.module.split('.')[0], node.lineno))
    return out


def checks(s):
    allowed = set(s['allowed'])
    packages = {k if ':' in k else plain(k): v for k, v in s['packages'].items()}
    for name, expression in packages.items():
        if not isinstance(expression, str):
            raise ValueError('packages.%s must be an SPDX expression' % name)
        allows(expression, allowed)
    own = {x if ':' in x else plain(x) for x in s['own']}
    if idle(s['sources']):              # the check would look at nothing, and pass
        raise ValueError('sources: %s matches no file' % ', '.join(idle(s['sources'])))
    modules = {m: plain(p) for m, p in s['modules'].items()}
    modules = {**{p.replace('-', '_'): p for p in packages if ':' not in p}, **modules}

    def refused(name):
        """Why a package may not be used, or None."""
        if name not in packages:
            return '%s has no known licence' % name
        if not allows(packages[name], allowed):
            return '%s is under %s, which is not allowed' % (name, packages[name])
        return None

    def dependencies(i):
        for name in i.unread:
            if reader(name) and not matches(name, s['exclude']):
                yield Finding('licences.dependencies', name, 'the manifest cannot be read: it is a link, too large or no text')
        for p in i.parts:
            read = reader(p.name) if p.kind == 'file' and not matches(p.name, s['exclude']) else None
            if read is None or not p.text:
                continue
            try:
                text = p.text.removeprefix('\ufeff')
                names, others = read(text), list(elsewhere(p.name, text, i.tree))
            except (ValueError, AttributeError, TypeError) as e:
                yield Finding('licences.dependencies', p.name, 'the manifest cannot be read: %s' % e)
                continue
            line = _lines_of(p.text)
            for x in others:
                yield Finding('licences.dependencies', p.name, 'it takes in %s, which nothing here reads' % x,
                              'keep what it names in the repository, in a file whose name says requirements', line(x))
            for name in sorted(set(names) - own):
                why = refused(name)
                if why:
                    yield Finding('licences.dependencies', p.name, 'the dependency ' + why, FIX, line(name))

    def imports(i):
        local = homes(i.tree)
        for p in i.parts:
            if p.kind != 'file' or not p.name.endswith(('.py', '.pyi')) or matches(p.name, s['exclude']):
                continue
            seen, above = set(), ['', *(p.name[:n] for n, c in enumerate(p.name) if c == '/')]
            roots = {posixpath.normpath(posixpath.join(folder, r)) for folder in above for r in s['roots']}
            for module, line in sorted(modules_of(p.text.removeprefix('\ufeff')), key=lambda x: x[1]):
                if module in seen or module in sys.stdlib_module_names or module == '__future__':
                    continue
                seen.add(module)
                if any(posixpath.normpath(posixpath.join(r, module)) in local for r in roots):
                    continue
                name = modules.get(module, plain(module))
                why = None if name in own else refused(name)
                if why:
                    yield Finding('licences.imports', p.name, 'the import %s: %s' % (module, why), FIX, line)

    def notices(i):
        for p in i.parts:
            if p.kind != 'file' or not matches(p.name, s['sources']) or matches(p.name, s['exclude']):
                continue
            found = [(p.text.count('\n', 0, m.start()) + 1, m.group(0)) for ids, notice in NOTICES
                     if not any(a.startswith(ids) for a in allowed) for m in [notice.search(p.text)] if m]
            for n, words in tags(p.text):
                try:
                    if not allows(words, allowed):
                        found.append((n, words))
                except (ValueError, RecursionError):
                    yield Finding('licences.notices', p.name, 'the tag of a licence cannot be read: "%s"' % words[:200],
                                  'let the tag hold one SPDX expression and nothing else', n)
            for n, words in found:
                yield Finding('licences.notices', p.name, 'the file carries the notice of a licence that is not allowed: '
                              '"%s"' % ' '.join(words[:200].split()), 'remove what was copied, or allow its licence', n)

    reads = frozenset({'change'})
    made = [Check('licences.dependencies', dependencies, reads, ENFORCE), Check('licences.imports', imports, reads, ENFORCE)]
    return [*made, Check('licences.notices', notices, reads, ENFORCE)] if s['sources'] else made


def _change(name, text, *tree):
    return Input('change', (Part(name, text),), tree=frozenset((name, *tree)))


KNOWN = {'packages': {'left-pad-py': 'MIT OR GPL-3.0-only', 'copyleaf': 'GPL-3.0-only', 'npm:tidy': 'ISC'}}
FIXTURES = [
    Fixture('licences.dependencies', True, _change('requirements.txt', 'left_pad.py>=1\nunheard-of\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[project]\ndependencies = ["copyleaf>=2"]\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('package.json', '{"dependencies": {"untidy": "1"}}'), KNOWN),
    Fixture('licences.dependencies', True, _change('Cargo.toml', '[dependencies]\nserde = "1"\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('package.json', '{'), KNOWN),
    Fixture('licences.dependencies', True, _change('dev-requirements.txt', 'git+https://git.example/soup\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('requirements/dev.txt', '-e git@git.example:kitchen/soup\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('requirements.txt', '-r more.txt\n', 'more.txt'), KNOWN),
    Fixture('licences.dependencies', True, _change('requirements.txt', '-r https://files.example/requirements.txt\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('requirements/dev.txt', '-r ../base.txt\n', 'base.txt'), KNOWN),
    Fixture('licences.dependencies', True, _change('requirements/dev.txt', '-r base.txt\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[project]\ndynamic = ["dependencies"]\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[project]\ndynamic = ["dependencies"]\n[tool.setuptools.dynamic]\n'
                                                   'dependencies = {file = ["needs.txt"]}\n', 'needs.txt'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[project]\ndynamic = ["dependencies"]\n[tool.setuptools.dynamic]\n'
                                                   'dependencies = {file = ["needs.txt"]}\n[tool.poetry.dependencies]\nleft-pad-py = "1"\n',
                                                   'needs.txt'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[tool.poetry.group.dev.dependencies]\nunheard-of = "1"\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[tool.hatch.envs.dev]\ndependencies = ["unheard-of"]\n'), KNOWN),
    Fixture('licences.dependencies', False, _change('pyproject.toml', '[project]\ndynamic = ["dependencies"]\n[tool.poetry.dependencies]\n'
                                                    'left-pad-py = "1"\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('package.json', '{"dependencies": {"tidy": "npm:@big/untidy@1"}}'), KNOWN),
    *[Fixture('licences.dependencies', True, _change('package.json', '{"dependencies": {"tidy": "%s"}}' % x), KNOWN)
      for x in ('github:big/untidy', 'big/untidy#v1', 'git+https://git.example/untidy.git', 'https://files.example/untidy.tgz')],
    *[Fixture('licences.dependencies', True, _change(name, text % 'git = "https://git.example/soup"'), {**KNOWN, 'own': ['cargo:soup']})
      for name, text in (('Cargo.toml', '[dependencies]\nsoup = {%s}\n'), ('pyproject.toml', '[tool.uv.sources]\nleft-pad-py = {%s}\n'),
                         ('pyproject.toml', '[tool.poetry.dependencies]\nleft-pad-py = [{%s}]\n'))],
    Fixture('licences.dependencies', True, Input('change', (), unread=('requirements.txt',)), KNOWN),
    Fixture('licences.dependencies', False, _change('requirements.txt', '-r requirements-more.txt\n-e .\n--no-index\n'
                                                    'left_pad.py>=1 \\\n  --hash=x  # MIT\n', 'requirements-more.txt'), KNOWN),
    Fixture('licences.dependencies', False, _change('requirements/dev.txt', '-r base.txt\n-c https://files.example/pins.txt\n',
                                                    'requirements/base.txt'), KNOWN),
    Fixture('licences.dependencies', False, _change('pyproject.toml', '[project]\ndynamic = ["version", "dependencies"]\n[tool.setuptools'
                                                    '.dynamic]\ndependencies = {file = "requirements.txt"}\n', 'requirements.txt'), KNOWN),
    *[Fixture('licences.dependencies', True, _change('requirements.txt', x), KNOWN) for x in (
        'left_pad.py @ https://files.example/x.whl\n', 'left_pad.py@git+https://git.example/soup\n', '# for tests \\\ncopyleaf\n',
        'left_pad.py \\\n# old\ncopyleaf\n', 'copy\\\nleaf\n', './wheels/left_pad_py-1-py3-none-any.whl\n')],
    Fixture('licences.dependencies', False, _change('requirements.txt', 'soup[hot] @ https://files.example/x.whl#sha256=1 ; python_version > "3"\n'
                                                    './soup\n-e .[dev]\n..\n'), {'packages': {'https://files.example/x.whl': 'MIT'}}),
    Fixture('licences.dependencies', False, _change('pyproject.toml', '[tool.poetry.dependencies]\npython = "^3.11"\n'), KNOWN),
    Fixture('licences.dependencies', False, _change('package.json', '{"dependencies": {"x": "npm:tidy@1"}}'), KNOWN),
    *[Fixture('licences.dependencies', True, _change('requirements.txt', x), {**KNOWN, 'own': ['git']}) for x in (
        'git+https://git.example/soup\n', 'git@git.example:kitchen/soup\n')],
    Fixture('licences.dependencies', False, _change('pyproject.toml', '[project]\ndynamic = ["dependencies", "optional-dependencies"]\n'
                                                    '[tool.setuptools.dynamic]\ndependencies = {file = ["requirements.txt"]}\n'
                                                    'optional-dependencies.dev = {file = ["requirements.txt"]}\n', 'requirements.txt'), KNOWN),
    Fixture('licences.dependencies', False, _change('pyproject.toml', '[dependency-groups]\ndev = ["left-pad-py", {include-group = "x"}]\n'
                                                    '[tool.poetry.dependencies]\nleft-pad-py = {version = "1"}\n'
                                                    '[tool.uv.sources]\nour-soup = {workspace = true}\n'), KNOWN),
    Fixture('licences.dependencies', False, Input('change', (Part('package.json', '', before='{}'),), unread=(
        'photo.png', 'old/requirements.txt')), {'exclude': ['old/**']}),
    Fixture('licences.dependencies', False, _change('package.json', '{"dependencies": {"a_b": "1", "c_d": "1"}}'), {
        'packages': {'npm:a_b': 'MIT', 'Left_Pad': 'MIT'}, 'own': ['npm:c_d']}),
    *[Fixture('licences.dependencies', False, _change('package.json', '{"dependencies": {"tidy": "%s"}}' % x), KNOWN)
      for x in ('1', '^1.0 || >2', 'workspace:*', 'npm:tidy')],
    Fixture('licences.dependencies', False, _change('requirements.txt', '\ufeffleft-pad-py\n\nour_soup\n'), {**KNOWN, 'own': ['our-soup']}),
    Fixture('licences.dependencies', False, _change('old/requirements.txt', 'unheard-of\n'), {**KNOWN, 'exclude': ['old/**']}),
    Fixture('licences.imports', True, _change('menu.py', '\ufeffimport copyleaf\n'), KNOWN),
    Fixture('licences.imports', True, _change('menu.py', 'import leaf\n'), {**KNOWN, 'modules': {'leaf': 'copyleaf'}}),
    Fixture('licences.imports', False, _change('menu.py', 'import pad\n'), {**KNOWN, 'modules': {'pad': 'left_pad.py'}}),
    Fixture('licences.imports', False, _change('old/menu.py', 'import unheard\n'), {**KNOWN, 'exclude': ['old/**']}),
    Fixture('licences.notices', False, _change('old/soup.c', '// SPDX-License-Identifier: ' + 'GPL-2.0-only\n'), {'exclude': ['old/**']}),
    Fixture('licences.imports', True, _change('menu.py', 'import os\nimport copyleaf.text\n'), KNOWN),
    Fixture('licences.imports', True, _change('menu.py', 'def f():\n    from unheard import of\n'), KNOWN),
    *[Fixture('licences.imports', True, _change('menu.py', 'print "old"\n' + x), KNOWN) for x in (
        'import unheard\n', 'from unheard import x\n', 'import os, copyleaf\n', 'import os as o, \\\n  copyleaf\n', 'try: import copyleaf\nexcept: pass\n')],
    Fixture('licences.imports', False, _change('menu.py', 'print "old"\nimport os.path as copyleaf, left_pad_py\n'), KNOWN),
    Fixture('licences.imports', True, _change('menu.py', 'import recipes\n', 'examples/recipes.py', 'recipes', 'recipes/soup.md', 'recipes.md',
                                              'recipes_old.py'), KNOWN),
    Fixture('licences.imports', False, _change('menu.py', 'from __future__ import annotations\nimport os\nimport recipes\nfrom . import x\n'
                                               'from .soup import y\nimport left_pad_py\nimport our_soup\n', 'recipes/soup.py'), {
                                                   **KNOWN, 'own': ['our-soup']}),
    Fixture('licences.imports', True, _change('kitchen/menu.py', 'import recipes\n', 'kit/recipes.py'), KNOWN),
    Fixture('licences.imports', False, _change('menu.md', 'import unheard\n'), KNOWN),
    Fixture('licences.imports', False, _change('kitchen/tests/test_menu.py', 'import recipes\nimport menu\nimport shared\n',
                                               'kitchen/src/recipes.py', 'kitchen/menu.pyi', 'shared'), KNOWN),
    Fixture('licences.imports', False, _change('menu.py', 'import recipes\n', 'kitchen/recipes.py'), {**KNOWN, 'roots': ['kitchen']}),
    Fixture('licences.notices', True, _change('soup.c', '/* SPDX-License-Identifier: ' + 'GPL-2.0-only */\n')),
    Fixture('licences.notices', True, _change('soup.py', '# under the GNU Lesser\n# General ' + 'Public License\n')),
    Fixture('licences.notices', True, _change('soup.c', '/* SPDX-License-Identifier: ' + 'MIT AND EPL-2.0 */\n')),
    Fixture('licences.notices', True, _change('soup.c', '// SPDX-License-Identifier: ' + 'GPL-3.0-only (see COPYING)\n')),
    Fixture('licences.notices', True, _change('soup.py', '# SPDX-License-Identifier: ' + '"GPL-2.0-only" Copyright 2020 A. Cook\n')),
    *[Fixture('licences.notices', True, _change('soup.c', '// SPDX-License-Identifier: ' + 'MIT%sGPL-3.0-only\n' % x))
      for x in (', ', ' / ', ' & ', ' ; ', ' | ', ' ', ' and/or ', ' WITH ', ' */ // ' + TAG + ' ')],
    Fixture('licences.notices', True, _change('soup.c', '// SPDX-License-Identifier: ' + 'MIT WITH\n')),
    Fixture('licences.notices', False, _change('soup.c', '// SPDX-License-Identifier: ' + 'Apache-2.0 WITH LLVM-exception\n')),
    Fixture('licences.notices', False, _change('soup.c', '/* SPDX-License-Identifier: MIT */\n')),
    Fixture('licences.notices', False, _change('soup.md', '# SPDX-License-Identifier: ' + 'GPL-3.0-only\n')),
    Fixture('licences.notices', False, _change('soup.py', '# under the GNU General ' + 'Public License\n'), {'allowed': [*PERMISSIVE, 'GPL-3.0-only']}),
    Fixture('licences.notices', False, _change('soup.html', '<!-- SPDX-License-Identifier: MIT -->\n'), {'sources': ['*.html']}),
    *[Fixture('licences.notices', False, _change('soup.py', '%sSPDX-License-Identifier: ' % x[0] + 'MIT%s\n' % x[1])) for x in (
        ('# ', ''), ('# ', '\r'), ('{# ', ' #}'), ('(* ', ' *)'), ('# ', '   #'), ('TAG = "', '"'), ('{/* ', ' */}'), ('{- ', ' -}'))],
    Fixture('licences.notices', False, _change('soup.py', 'print("SPDX-License-Identifier: " + licence)\n')),
    Fixture('licences.notices', False, _change('soup.c', '/* SPDX-License-Identifier: ' + 'GPL-2.0-only OR MIT */\n')),
    Fixture('licences.notices', False, _change('soup.c', '/* SPDX-License-Identifier: ' + 'MPL-2.0 */\n'),
            {'allowed': [*PERMISSIVE, 'MPL-2.0']}),
]

pack = Pack('licences', (1, 0), checks, {
    'allowed': PERMISSIVE,              # the SPDX identifiers a project may borrow under
    'packages': {},                     # each package it depends on, with its SPDX expression
    'modules': {},                      # an importable module whose package has another name: yaml = "PyYAML"
    'own': [],                          # the project's own packages
    'roots': ['.', 'src'],              # where its own modules are, seen from each folder above the file that imports them
    'sources': SOURCES,                 # the files searched for notices
    'exclude': [],                      # files that none of the checks looks at
}, FIXTURES)
