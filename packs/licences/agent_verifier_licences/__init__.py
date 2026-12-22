"""The pack `licences`: what a project borrows is under a licence it allows.

  licences.dependencies   each package that a manifest names has a known licence, and it is allowed
  licences.imports        each Python module comes from the standard library, the project, or a package known here
  licences.notices        no source file carries the notice of a licence that is not allowed

A package's licence is an SPDX expression that someone read at its source and wrote under `packages`. Nothing is
looked up on the network, so an unknown package is a finding, not a guess. Manifests read: pyproject.toml,
requirements files (*requirements*.txt, or a .txt in a folder `requirements`), package.json and Cargo.toml. Packages outside
Python are named `npm:NAME` and `cargo:NAME`. A dependency given by its address alone is named by that address."""
import ast
import json
import posixpath
import re
import sys
import tomllib

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import matches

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
IDENTIFIER = re.compile(r'SPDX-License-Identifier:[ \t]*([A-Za-z0-9(][A-Za-z0-9.+():\- ]*)')
NAME = re.compile(r'\s*([A-Za-z0-9][A-Za-z0-9._-]*)')
MODULE = re.compile(r'^[ \t]*(?:from[ \t]+([A-Za-z_]\w*)[\w.]*[ \t]+import\b|import[ \t]+([A-Za-z_]\w*))', re.M)
FIX = 'read the licence at the package\'s own source, and add the package under [pack.licences] settings.packages'


def plain(name):
    """A Python package's name as package indexes compare it (PEP 503)."""
    return re.sub(r'[-_.]+', '-', name).lower()


def allows(expression, allowed):
    """Whether an SPDX expression leaves a choice of licences that are all allowed. ValueError when it cannot be read.
    `X WITH exception` is allowed when it is listed so, or when X is: an exception only ever adds permission."""
    tokens = re.findall(r'[()]|[^\s()]+', expression)

    def either():
        ok = both()
        while tokens and tokens[0].upper() == 'OR':
            tokens.pop(0)
            ok = both() or ok
        return ok

    def both():
        ok = one()
        while tokens and tokens[0].upper() == 'AND':
            tokens.pop(0)
            ok = one() and ok
        return ok

    def one():
        t = tokens.pop(0) if tokens else ''
        if t == '(':
            ok = either()
            if not tokens or tokens.pop(0) != ')':
                raise ValueError('%r has an open bracket' % expression)
            return ok
        if not re.fullmatch(r'[A-Za-z0-9.+:-]+', t) or t.upper() in ('AND', 'OR', 'WITH'):
            raise ValueError('%r is not an SPDX expression' % expression)
        if tokens and tokens[0].upper() == 'WITH':
            whole = ' '.join([t, tokens.pop(0), tokens.pop(0) if tokens else ''])
            return t in allowed or whole in allowed
        return t in allowed

    ok = either()
    if tokens:
        raise ValueError('%r is not an SPDX expression' % expression)
    return ok


def _python(specs):
    for s in specs:
        m = NAME.match(s)
        address = re.match(r'[^@\s]*://|[\w-]+@[^@\s/:]+:', s)         # git+https://..., git@host:...
        yield plain(m.group(1)) if m and not address else s.split('#egg=')[0].strip()


def _pyproject(text):
    d = tomllib.loads(text)
    project = d.get('project', {})
    specs = list(project.get('dependencies', [])) + list(d.get('build-system', {}).get('requires', []))
    tool = d.get('tool', {})
    poetry = tool.get('poetry', {})
    groups = [*project.get('optional-dependencies', {}).values(), *d.get('dependency-groups', {}).values(),
              *tool.get('pdm', {}).get('dev-dependencies', {}).values(), tool.get('uv', {}).get('dev-dependencies', []),
              *(t.get('dependencies', {}) for t in [poetry, *poetry.get('group', {}).values()]), poetry.get('dev-dependencies', {})]
    for group in groups:                                # a list of requirements, or poetry's table from names to versions
        specs += [x for x in group if not isinstance(x, dict) and not (isinstance(group, dict) and x == 'python')]
    return list(_python(specs))


def _requirements(text):
    specs = []
    for line in text.replace('\\\n', ' ').splitlines():
        line = re.sub(r'(^|\s)#.*', '', line).strip()
        line = re.sub(r'^(?:-e|--editable)[\s=]*', '', line)
        other = re.match(r'(?:-r|-c|--requirement|--constraint)[\s=]*(.+)', line)
        if other and reader(posixpath.normpath(other.group(1))) is None:
            raise ValueError('it takes in %s, whose name says no requirements, so nothing reads that' % other.group(1))
        if line and not line.startswith(('-', '.', '/', 'file:')):       # an option, or a folder of the project's own
            specs.append(line)
    return list(_python(specs))


def _npm(text):
    d = json.loads(text)
    kinds = ('dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies')
    return ['npm:' + (re.sub(r'(?<=.)@.*', '', spec[4:]) if isinstance(spec, str) and spec.startswith('npm:') else name)
            for k in kinds for name, spec in d.get(k, {}).items()]


def _cargo(text):
    d = tomllib.loads(text)
    tables = [d, *d.get('target', {}).values(), d.get('workspace', {})]
    out = []
    for t in tables:
        for kind in ('dependencies', 'dev-dependencies', 'build-dependencies'):
            for name, spec in t.get(kind, {}).items():
                out.append('cargo:' + (spec.get('package', name) if isinstance(spec, dict) else name))
    return out


def reader(path):
    """What reads a manifest of this name, or None."""
    base = path.rsplit('/', 1)[-1]
    if re.search(r'requirements[^/]*\.txt$|(^|/)requirements/[^/]+\.txt$', path):
        return _requirements
    return {'pyproject.toml': _pyproject, 'package.json': _npm, 'Cargo.toml': _cargo}.get(base)


def _line(text, name):
    """The first line that writes a package's name, in any spelling, or 0."""
    word = re.compile(r'(?<![\w.-])%s(?![\w-])' % re.escape(name.split(':')[-1]).replace(r'\-', '[-_.]'), re.I)
    return next((n for n, line in enumerate(text.splitlines(), 1) if word.search(line)), 0)


def modules_of(text):
    """The top-level modules a Python file imports, with their lines. A file that does not parse is read by lines."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [(m.group(1) or m.group(2), text.count('\n', 0, m.start()) + 1) for m in MODULE.finditer(text)]
    out = []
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
                names = read(p.text)
            except (ValueError, AttributeError, TypeError) as e:
                yield Finding('licences.dependencies', p.name, 'the manifest cannot be read: %s' % e)
                continue
            for name in sorted(set(names) - own):
                why = refused(name)
                if why:
                    yield Finding('licences.dependencies', p.name, 'the dependency ' + why, FIX, _line(p.text, name))

    def imports(i):
        local = {x.rsplit('/', 1)[-1].removesuffix('.py') for x in i.tree | {p.name for p in i.parts}}
        for p in i.parts:
            if p.kind != 'file' or not p.name.endswith(('.py', '.pyi')) or matches(p.name, s['exclude']):
                continue
            seen = set()
            for module, line in sorted(modules_of(p.text), key=lambda x: x[1]):
                if module in seen or module in local or module in sys.stdlib_module_names or module == '__future__':
                    continue
                seen.add(module)
                name = modules.get(module, plain(module))
                why = None if name in own else refused(name)
                if why:
                    yield Finding('licences.imports', p.name, 'the import %s: %s' % (module, why), FIX, line)

    def notices(i):
        for p in i.parts:
            if p.kind != 'file' or not matches(p.name, s['sources']) or matches(p.name, s['exclude']):
                continue
            found = [(m, m.group(0)) for ids, notice in NOTICES if not any(a.startswith(ids) for a in allowed)
                     for m in [notice.search(p.text)] if m]
            for m in IDENTIFIER.finditer(p.text):
                try:
                    if not allows(m.group(1).strip(), allowed):
                        found.append((m, m.group(1).strip()))
                except ValueError:              # not an expression: prose that quotes the tag
                    continue
            for m, words in found:
                yield Finding('licences.notices', p.name, 'the file carries the notice of a licence that is not allowed: '
                              '"%s"' % ' '.join(words.split()), 'remove what was copied, or allow its licence',
                              p.text.count('\n', 0, m.start()) + 1)

    reads = frozenset({'change'})
    return [Check('licences.dependencies', dependencies, reads, ENFORCE),
            Check('licences.imports', imports, reads, ENFORCE),
            Check('licences.notices', notices, reads, ENFORCE)]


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
    Fixture('licences.dependencies', True, _change('requirements.txt', '-r more.txt\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('pyproject.toml', '[tool.poetry.group.dev.dependencies]\nunheard-of = "1"\n'), KNOWN),
    Fixture('licences.dependencies', True, _change('package.json', '{"dependencies": {"tidy": "npm:@big/untidy@1"}}'), KNOWN),
    Fixture('licences.dependencies', True, Input('change', (), unread=('requirements.txt',)), KNOWN),
    Fixture('licences.dependencies', False, _change('requirements.txt', '-r requirements-more.txt\n-e .\n--no-index\n'
                                                    'left_pad.py>=1 \\\n  --hash=x  # MIT\n'), KNOWN),
    Fixture('licences.dependencies', False, _change('requirements.txt', 'left_pad.py @ https://files.example/x.whl\n'), KNOWN),
    Fixture('licences.dependencies', False, _change('pyproject.toml', '[tool.poetry.dependencies]\npython = "^3.11"\n'), KNOWN),
    Fixture('licences.dependencies', False, _change('package.json', '{"dependencies": {"x": "npm:tidy@1"}}'), KNOWN),
    Fixture('licences.dependencies', False, _change('package.json', '{"dependencies": {"tidy": "1"}}'), KNOWN),
    Fixture('licences.imports', True, _change('menu.py', 'import os\nimport copyleaf.text\n'), KNOWN),
    Fixture('licences.imports', True, _change('menu.py', 'def f():\n    from unheard import of\n'), KNOWN),
    Fixture('licences.imports', True, _change('menu.py', 'print "old"\nimport unheard\n'), KNOWN),
    Fixture('licences.imports', False, _change('menu.py', 'import os\nimport recipes\nfrom . import x\nimport left_pad_py\n',
                                               'kitchen/recipes.py'), KNOWN),
    Fixture('licences.notices', True, _change('soup.c', '/* SPDX-License-Identifier: ' + 'GPL-2.0-only */\n')),
    Fixture('licences.notices', True, _change('soup.py', '# under the GNU Lesser\n# General ' + 'Public License\n')),
    Fixture('licences.notices', True, _change('soup.c', '/* SPDX-License-Identifier: MIT AND ' + 'EPL-2.0 */\n')),
    Fixture('licences.notices', False, _change('soup.c', '/* SPDX-License-Identifier: MIT */\n')),
    Fixture('licences.notices', False, _change('soup.c', '/* SPDX-License-Identifier: ' + 'GPL-2.0-only OR MIT */\n')),
    Fixture('licences.notices', False, _change('soup.c', '/* SPDX-License-Identifier: ' + 'MPL-2.0 */\n'),
            {'allowed': [*PERMISSIVE, 'MPL-2.0']}),
]

pack = Pack('licences', (1, 0), checks, {
    'allowed': PERMISSIVE,              # the SPDX identifiers a project may borrow under
    'packages': {},                     # each package it depends on, with its SPDX expression
    'modules': {},                      # an importable module whose package has another name: yaml = "PyYAML"
    'own': [],                          # the project's own packages
    'sources': SOURCES,                 # the files searched for notices
    'exclude': [],                      # files that none of the checks looks at
}, FIXTURES)
