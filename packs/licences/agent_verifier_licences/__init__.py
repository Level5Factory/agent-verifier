"""The pack `licences`: what a project borrows is under a licence it allows.

  licences.dependencies   each package that a manifest names has a known licence, and it is allowed
  licences.imports        each Python module comes from the standard library, the project, or a package known here
  licences.notices        no source file carries the notice or the SPDX tag of a licence that is not allowed. Where the words name
                          a licence and do not tell which, it could not check
  licences.versions       with the setting `versions`: each package in a lock file, too, has a known licence that is allowed, and
                          each licence was read at the version that is in use, so a new version asks for a new reading

A package's licence is an SPDX expression that someone read at its source and wrote under `packages`: soup = "MIT", or with
the version that they read, soup = { licence = "MIT", version = "1.2.0" }. A version can be a range, such as ">=1.2, <2", for
which that person decided, and a list of versions and ranges. "*" stands for any.
The version in use is the one in a lock file (uv.lock, poetry.lock, Cargo.lock, package-lock.json), or in a pin of Python's
(soup==1.2.0). Nothing is looked up on the network, so an unknown package is a finding, not a guess. Manifests read:
pyproject.toml, requirements files (*requirements*.txt, or a .txt in a folder `requirements`), package.json and Cargo.toml.
Packages outside Python are named `npm:NAME` and `cargo:NAME`. A package that a manifest takes from an address is named by
that address, up to a `#`, because the licence of another package of its name says nothing about it."""
import ast
import json
import operator
import posixpath
import re
import sys
import tomllib
import warnings

from agent_verifier import ENFORCE, Check, Finding, Fixture, Input, Pack, Part
from agent_verifier.match import idle, matches, there

PERMISSIVE = ['0BSD', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'BSL-1.0', 'CC0-1.0', 'ISC', 'MIT', 'MIT-0', 'NCSA',
              'PSF-2.0', 'Python-2.0', 'Unlicense', 'Zlib']
SOURCES = ['**/*.%s' % x for x in ('c cc cpp cs go h hpp java jl js kt mjs mojo php py pyi pyx r rb rs scala sh swift '
                                   'ts tsx').split()]
# The start of each licence's SPDX identifiers, and the words of its notice in prose, which a comment may wrap.
GAP = r'[\s#*/;%!\'-]+'
NOTICES = [(ids, re.compile(GAP.join(words.split()), re.I)) for ids, words in (
    ('AGPL', 'GNU Affero General Public Licen[sc]e'),
    ('LGPL', 'GNU (?:Lesser|Library) General Public Licen[sc]e'),
    ('GPL', 'GNU General Public Licen[sc]e'),
    ('MPL', 'Mozilla Public Licen[sc]e'),
    ('EPL', 'Eclipse Public Licen[sc]e'),
    ('CDDL', 'Common Development and Distribution Licen[sc]e'),
    ('SSPL', 'Server Side Public Licen[sc]e'),
    ('BUSL', 'Business Source Licen[sc]e'),
    ('Elastic', 'Elastic Licen[sc]e,? (?:2|v)'),
    ('EUPL', 'European Union Public Licen[sc]e'),
    ('GFDL', 'GNU Free Documentation Licen[sc]e'),
    ('FSL', 'Functional Source Licen[sc]e'),
    ('LicenseRef-Commons', '(?-i:Commons (?:Clause)|COMMONS (?:CLAUSE))'),
)]
# PolyForm has several, and each permits something else. Creative Commons names its own by their parts, in full or in short and in any order.
POLYFORM = re.compile(r'PolyForm((?:%s(?!Licen[sc]e|Version)[A-Za-z]+){1,2})(?:%sLicen[sc]e|\s+v?\d)' % (GAP, GAP), re.I)
CREATIVE = re.compile(r'Creative%sCommons' % GAP, re.I)
BETWEEN = r'(?:(?!\*/)(?:[^\w.]|_))'                                 # not the end of a comment, so that no word of the code is a part
PART = re.compile(r'%s*(?:(?:and|CC|v?\d\.\d)\b%s+)*(?:%s)' % (BETWEEN, BETWEEN, '|'.join('(?P<%s>%s)' % x for x in (
    ('CC0', 'Zero|CC0'), ('BY', 'Attribution|(?:(?-i:BY)|(?<=cc-)by|by(?=-(?:nc|nd|sa)))(?![a-z])'),
    *((k, r'%s|(?:(?-i:%s)|(?<=-)%s)(?![a-z])' % (x.replace('~', GAP[:-1] + '*'), k, k)) for k, x in (
        ('NC', 'Non~Commercial'), ('ND', 'No~Deriv(?:ative)?s?(?:~Works?)?'), ('SA', 'Share~Alike')))))), re.I)
GOES_ON = re.compile(r'[^\W\d_]|[_\u2010-\u2015-](?!v?\d|licen[sc]ed\b|only\b|_)\w', re.I)    # a word that is cut, or one more after a hyphen: no whole name
# Words that name a licence and do not tell which: a part of a name above, or a name of the same family that is not above. They
# are read in capitals, as names are written, where in small letters they can say something else. No other licence stands between them.
WORDS = r'(?:(?!(?:MIT|BSD|ISC|Apache|Boost|Zlib)\b)(?:Gen\.|Pub\.|[A-Z0-9]\w*(?:\.\w+)*) ){0,6}?(?:Licen[sc]es?|LICEN[SC]ES?)\b'
PARTLY = re.compile('|'.join(x.replace(' ', GAP) for x in (
    '(?i:GNU) ' + WORDS, r'(?i:GNU (?:Affero |Lesser |Library |General ){0,3}Public Licen[sc]es?)\b', r'(?:Affero |Lesser |Library )?General Public Licen[sc]es?\b',
    r'(?:AFFERO |LESSER |LIBRARY )?GENERAL PUBLIC LICEN[SC]ES?\b', r'Elastic Licen[sc]es?\b', r'ELASTIC LICEN[SC]ES?\b',
    r'(?i:PolyForm) (?:%s|(?i:version |v)?\d)' % WORDS,
    r'(?i:\b(?:under|licen[sc]e[ds]?)(?:(?![,;])%s)+(?:(?:an?|the|as|by|with|is|under)\b%s+){0,3}(?P<only>Creative Commons|PolyForm))\b' % (BETWEEN, BETWEEN),
    r'(?i:Creative Commons)%s+(?:CC )?(?:%s|(?i:v?\d\.\d|(?:licen[sc]e[ds]?|Sampling)\b))' % (BETWEEN, WORDS))))
TAG = 'SPDX-License-Identifier' + ':'
TAGGED = re.compile(r'[ \t]*["\'`]?([A-Za-z0-9(].*)', re.S)
CLOSES = re.compile(r'\*/|\*\)|-->|--%>|\}|\]\]|=#|["\'`\\<]')       # what ends a comment or a string
EXCEPTION = re.compile(r'(?i)linux-syscall-note|gpl-cc-1\.0|shl-2\.[01]|(?=.*exception).+')   # as SPDX names them
NAME = re.compile(r'([A-Za-z0-9][A-Za-z0-9._-]*)')
# git+https://..., file:..., git@host:..., each also after a name: soup @ https://...
ADDRESS = re.compile(r'(?:[\w.-]+\s*(?:\[[^\]]*\]\s*)?@\s*)?((?:[\w+.-]+://|file:)\S+|[\w-]+@[^@\s/:]+:(?!//)\S+)')
ARCHIVE = re.compile(r'\.(?:whl|zip|tgz|tar\.\w+)$')
MODULE = re.compile(r'(?:^|[;:])[ \t]*(?:from[ \t]+([A-Za-z_]\w*)(?:\.[\w.]*)?[ \t]+import\b|import[ \t]+((?:[^\n;#\\]|\\\n)+))', re.M)
DOT = re.compile(r'(?<![ \t\f\n])(?:[ \t\f]|\\\r?\n)*\.(?:[ \t\f]|\\\r?\n)*')        # with the blanks that Python allows around it
ENDLESS = re.compile(r'(?<![\w.])(?:from)?\.*(?:\w+\.){1000}')       # Python itself takes time with the square of the parts of such a name
# soup[hot]==1.2 ; python_version > "3", or soup (==1.2)
PIN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*\s*(?:\[[^\]]*\]\s*)?\(?={2,3}\s*([^\s;,*()|]+)\s*(?:\)\s*)?(?:(?:;|--).*)?', re.S)
SIGNS = {'<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge}
BOUND = re.compile(r'\s*([<>]=?)\s*([0-9]\S*)\s*')
FIX = 'read the licence at the package\'s own source, and add the package under [pack.licences] settings.packages'
LOCK = 'keep a lock file, or pin the version. For a package of any version, write version = "*" beside its licence'
PIN_IT = 'pin the version, as pip reads no lock file. For a package of any version, write version = "*" beside its licence'
AGAIN = 'read the licence of this version at its own source, then write it down under settings.packages: NAME = { licence = "...", version = "..." }'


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


def _lists(table, bare=''):
    """The requirements in every list and table of dependencies, however deep: each tool has places of its own for them. `bare`
    is what a version without a sign means in a table. An entry of a table that gives no version comes as `soup @`."""
    for key, value in table.items():
        if not re.search('(?<!constraint-)dependencies$', key):
            for x in value if isinstance(value, list) else [value]:
                yield from _lists(x, bare) if isinstance(x, dict) else ()
        elif isinstance(value, list):                   # hatch may write {value = "soup", if = [...]}
            yield from (x.get('value', '') if isinstance(x, dict) else x for x in value)
        elif isinstance(value, dict):                   # names and versions, as in poetry, or groups of requirements
            for name, x in value.items():
                if isinstance(x, list) and all(isinstance(y, str) for y in x):
                    yield from x
                elif name != 'python':
                    for y in x if isinstance(x, list) else [x]:
                        at, version = next(_from(y, name)), str(y.get('version', '@') if isinstance(y, dict) else y)
                        yield '%s %s%s' % (name, bare * version[:1].isdigit(), version) if at == name and NAME.match(name) else at


def _project(text):
    d = tomllib.loads(text)
    tools = {k: v for k, v in d.get('tool', {}).items() if k != 'setuptools'}       # its lists are of files: see _built
    poetry = tools.pop('poetry', {})
    specs = [*d.get('build-system', {}).get('requires', []), *_lists(d.get('project', {})), *_lists(tools), *_lists(poetry, '=='),
             *(x for group in d.get('dependency-groups', {}).values() for x in group if isinstance(x, str)),
             *(x for source in tools.get('uv', {}).get('sources', {}).values() for x in _from(source))]
    return [x for x in specs if x]


def _pyproject(text):
    return list(_python(_project(text)))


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


def _required(text):
    specs = []
    for line in _lines(text):
        line = re.sub(r'^(?:-e|--editable)[\s=]*', '', line)
        if line and not line.startswith('-') and (ARCHIVE.search(line) or not re.match(r'\.\.?(?:[/\[]|$)', line)):
            specs.append('file:' * line.startswith(('.', '/')) + line)      # and not an option, or a folder of the project's own
    return specs


def _requirements(text):
    return list(_python(_required(text)))


def _npm(d):
    """(name, what it is judged as) for each package that a package.json, or an entry of package-lock.json, depends on."""
    def judged(name, spec):
        if spec.startswith('npm:'):                     # the registry's package of another name
            return 'npm:' + re.sub(r'(?<=.)@.*', '', spec[4:])
        spec = 'file:' * bool(re.match(r'(?:\.\.?|~)?/', spec)) + spec
        if not re.search('[:/]', spec) or re.match('(?:workspace|catalog|file|link|portal):', spec) and not ARCHIVE.search(spec):
            return 'npm:' + name
        return (spec if ':' in spec else 'github:' + spec).split('#')[0]     # an address, or the short form of one on GitHub

    out = [(x[0], judged(*x)) for kind in ('dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies') for x in d.get(kind, {}).items()]
    swaps = [d.get('overrides', {}), d.get('resolutions', {}), d.get('pnpm', {}).get('overrides', {})]
    while swaps:                                        # a table in a table is for the packages below one package
        given = list(swaps.pop().values())
        swaps += [x for x in given if isinstance(x, dict)]
        out += [('', x) for x in (judged('', x) for x in given if isinstance(x, str)) if x != 'npm:']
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
    return {'pyproject.toml': _pyproject, 'package.json': lambda text: [x for _, x in _npm(json.loads(text))], 'Cargo.toml': _cargo}.get(base)


def pins(path, text):
    """The versions that a Python manifest pins each name to, with '' among them for a requirement that is no pin."""
    out = {}
    for spec in map(str.strip, {_requirements: _required, _pyproject: _project}.get(reader(path), lambda text: [])(text)):
        pin = PIN.fullmatch(spec)
        if not spec.endswith('@'):                      # a table that leaves the version to another requirement: see _lists
            out.setdefault(next(_python([spec])), set()).add(pin.group(1) if pin else '')
    return out


def _numbers(version):
    """A version of numbers and dots as something to compare, in which 1.2 and v1.2.0 are the same, as for
    Python's tools. None for any other, such as 2.0rc1 or 1.2+hot, because each language has rules of its own for the order of those."""
    if not re.fullmatch(r'v?[0-9]{1,999}(?:\.[0-9]{1,999})*', version):        # Python refuses to read much longer numbers
        return None
    parts = [int(x) for x in version.removeprefix('v').split('.')]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return tuple(parts)


def _range(entry):
    """The bounds, as (sign, numbers), of a range of versions such as ">=1.2, <2", or None for an entry that is one version.
    ValueError for one that is neither, and for a range with no version in it."""
    if entry == '*' or not re.search(r'[<>=~^*,|]|\S\s+\S|^\s*v?(?:[0-9]+\.)*[xX]?\s*(?:\.|$)', entry):
        return None
    bounds = [(m[1], _numbers(m[2])) if m else ('', None) for m in map(BOUND.fullmatch, entry.split(','))]
    if any(at is None for _, at in bounds):
        raise ValueError('is neither one version nor a range such as ">=1.2, <2", with numbers and dots alone after each sign')
    low = max([((0,), False), *((at, sign == '>') for sign, at in bounds if sign[0] == '>')])
    if any(at < low[0] or at == low[0] and (low[1] or sign == '<') for sign, at in bounds if sign[0] == '<'):
        raise ValueError('leaves no version in its range')
    return bounds


def _taken(address):
    """The address of a git repository in a lock file, without what follows it, and the commit that it names."""
    where, _, commit = address.partition('#')
    return where.split('?')[0], commit


def _bare(name):
    """An address without what a manifest or a lock file alone has in it: git+https://git.example/stew.git@main."""
    m = re.match(r'(?:git\+)?(\w+://[^/]*[^@?]*)', name)
    return (m[1] if m else name).removesuffix('.git')


# Each reader of a lock file gives (name, version, the name that a manifest can have for it) for each package. The third is empty
# for a folder, which can be the project itself: it is compared only if `packages` names it. Without a name and a version, the third is
# another name that a manifest has for one of them.

def _python_lock(text):
    for p in tomllib.loads(text).get('package', []):
        at = p.get('source', {})                        # {git = "..."} in uv.lock, {type = "git", url = "..."} in poetry.lock
        kind = at.get('type')
        if 'git' in at or kind == 'git':
            yield *_taken(at.get('git') or '%s#%s' % (at['url'], at['resolved_reference'])), plain(p['name'])
        elif 'url' in at and kind in (None, 'url'):
            yield at['url'].split('#')[0], p['version'], plain(p['name'])
        elif kind != 'directory' and not at.keys() & {'editable', 'virtual', 'directory'}:
            yield plain(p['name']), p['version'], plain(p['name'])
        elif 'version' in p:                            # a folder, whose version can be left to its build
            yield plain(p['name']), p['version'], ''


def _cargo_lock(text):
    for p in tomllib.loads(text).get('package', []):
        name, at = 'cargo:' + p['name'], p.get('source', '')                # a folder has none
        yield *(_taken(at[4:]) if at.startswith('git+') else (name, p['version'])), name if at else ''


def _npm_lock(text):
    d = json.loads(text)
    if 'packages' not in d:
        raise ValueError('it is of the first kind, so write it again with npm 7 or later')
    entries, found = d['packages'], {}                  # (folder, name) -> whether its version is compared
    asked = {path: _npm(p) for path, p in entries.items()}
    addresses = {x for given in asked.values() for _, x in given}
    for path, p in entries.items():
        folder, inside, key = path.rpartition('node_modules/')
        at = p.get('resolved', '')
        if not inside:                                  # the project's own: see below
            continue
        found[folder, key] = not (p.get('link') or at.startswith('file:') and not ARCHIVE.search(at))
        if found[folder, key]:
            name, version = _taken(at) if at.startswith('git') else (at.split('#')[0], p['version'])
            if not at.startswith(('git', 'file:')) and name not in addresses:        # only where a registry keeps the package
                name = 'npm:' + (p.get('name') or key)
            yield name, version, name
        else:                                           # a folder
            version = p.get('version') or entries.get(at, {}).get('version')
            if version:
                yield 'npm:' + key, version, ''
    for path, given in asked.items():
        here = path + '/' * bool(path)
        for key, name in given if 'node_modules/' not in path else ():
            there = next((found[x] for x in ((here, key), ('', key)) if x in found), None)
            if there or there is None and entries[path].get('peerDependenciesMeta', {}).get(key, {}).get('optional'):
                yield '', '', name                      # it is above, or it is a peer that may be missing, and is


MANIFESTS = ('pyproject.toml', '*requirements*.txt', 'requirements/*.txt', 'package.json', 'Cargo.toml')
LOCKS = {'uv.lock': _python_lock, 'poetry.lock': _python_lock, 'Cargo.lock': _cargo_lock, 'package-lock.json': _npm_lock,
         'npm-shrinkwrap.json': _npm_lock, **dict.fromkeys(('pdm.lock', 'Pipfile.lock', 'pylock.toml', 'pylock.*.toml', '*.py.lock', 'yarn.lock',
                                                            'pnpm-lock.yaml', 'bun.lock', 'bun.lockb'))}


def lock_of(path):
    """The name or pattern in LOCKS that a file has, or None."""
    return next((x for x in LOCKS if matches(posixpath.basename(path), [x])), None)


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


def _plainly(words):
    return re.sub(r'licen[cs]es?\b', 'license', re.sub('(?:,|%s)+' % GAP[:-1], ' ', words).lower())


def named(text):
    """(place, words, the start of its SPDX identifiers) of each licence that a text names in prose. The third is None where the
    words tell only that there is one, and are no short form of a name that the text has too."""
    out = [(m.span(), ids) for ids, notice in NOTICES for m in notice.finditer(text)]
    out += [(m.span(), 'PolyForm-%s-' % '-'.join(_plainly(m[1]).title().replace('Non Commercial', 'Noncommercial').split())) for m in POLYFORM.finditer(text)]
    for m in CREATIVE.finditer(text):
        has, end = set(), m.end()
        while part := PART.match(text, end):
            has, end = has | {part.lastgroup}, part.end()
        own, whole = [k for k in PART.groupindex if k in has and k != 'CC0'], not GOES_ON.match(text, end)
        out += [((m.start(), end), 'CC0-')] if 'CC0' in has else []  # beside it, for a part of the work, stands the rest
        out += [((m.start(), end), '-'.join(['CC', *own, '']) if 'BY' in own and whole else None)] if own or has and not whole else []
    rest, end = [], 0
    for start, stop in sorted({at for at, _ in out}):                                   # what is read is taken out, so that no other name goes over it
        rest += [text[end:start], '\0' * (stop - max(start, end))]
        end = max(end, stop)
    full = [_plainly(text[start:stop]).split() for (start, stop), ids in out if ids]
    begins = {' '.join(x[:n]) for x in full for n in range(1, 6)}
    for m in PARTLY.finditer(''.join([*rest, text[end:]])):
        short = ' '.join(x for x in _plainly(m['only'] or m[0]).split() if x not in ('license', 'licensed', 'licenced'))
        last = re.findall(r'\w+', m[0])[-2:]
        label = text.startswith(':', m.end()) and len(re.findall(r'\w+', m[0].rpartition('\n')[2])) == 1 and last[0] != 'Public'    # "License: MIT"
        if not label and short not in begins and 'gnu ' + short not in begins:
            out.append((m.span(), None))
    return sorted(((start, text[start:stop], ids) for (start, stop), ids in out), key=lambda x: x[0])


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
    """The top-level modules a Python file imports, with their lines. A file that does not parse is read by lines, and so is
    one with a name of a thousand parts."""
    out, close = [], DOT.sub('.', text) if text.count('.') >= 1000 else text
    try:
        if ENDLESS.search(close):
            text = close
            raise ValueError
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
    packages, at, ranges = {}, {}, {}   # name -> the licence, the versions that it was read at, and the ranges beside them, by their text
    for name, given in s['packages'].items():
        known = given if isinstance(given, dict) else {'licence': given}
        read = known.get('version', [])
        read = [read] if isinstance(read, str) else read
        if set(known) - {'licence', 'version'} or not isinstance(known.get('licence'), str) or not isinstance(read, list) or not all(isinstance(x, str) for x in read):
            raise ValueError('packages.%s must be an SPDX expression, or { licence = "...", version = "..." }' % name)
        name = name if ':' in name else plain(name)
        packages[name], at[name], ranges[name] = known['licence'], set(), {}
        allows(known['licence'], allowed)
        for x in read:
            try:
                bounds = _range(x)
            except ValueError as e:
                raise ValueError('packages.%s: the version "%s" %s' % (name, x, e)) from None
            if not bounds:
                at[name].add(x)
            elif re.match('(?!npm:|cargo:).*:', name):
                raise ValueError('packages.%s: the version "%s" is a range, and what comes from an address, such as a commit, has no order' % (name, x))
            else:
                ranges[name][re.sub(r'\s', '', x)] = bounds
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
                    yield Finding('licences.dependencies', p.name, 'the dependency ' + why, FIX, line(name), about=name)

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
                    yield Finding('licences.imports', p.name, 'the import %s: %s' % (module, why), FIX, line, about=module)

    def notices(i):
        if not set(SOURCES) <= set(s['sources']) and all(matches(x, s['exclude']) for x in there(i, s['sources'])):       # the default is meant for every project
            raise LookupError('no file is named %s, or `exclude` leaves out each one (see [pack.licences] settings.sources)' % ' or '.join(s['sources']))
        partly = []
        for p in i.parts:
            if p.kind != 'file' or not matches(p.name, s['sources']) or matches(p.name, s['exclude']):
                continue
            found, kinds = [], set()
            for start, words, ids in named(p.text):
                if ids not in kinds and not (ids and any(re.match(ids + r'\d' * ids.endswith('-'), a) for a in allowed)):
                    kinds.add(ids)
                    (found if ids else partly).append((p.text.count('\n', 0, start) + 1, words, '' if ids else p.name))
            for n, words in tags(p.text):
                try:
                    if not allows(words, allowed):
                        found.append((n, words, words))
                except (ValueError, RecursionError):
                    yield Finding('licences.notices', p.name, 'the tag of a licence cannot be read: "%s"' % words[:200],
                                  'let the tag hold one SPDX expression and nothing else', n)
            for n, words, about in found:               # a notice names the first of its kind, and says nothing of the others
                yield Finding('licences.notices', p.name, 'the file carries the notice of a licence that is not allowed: '
                              '"%s"' % ' '.join(words[:200].split()), 'remove what was copied, or allow its licence', n, about=about)
        if partly:                                      # it is neither under a known licence nor under none, so this is no pass
            n, words, name = partly[0]
            raise LookupError('%s names a licence in line %d, and "%s" does not tell which%s: write its full name, or let a person read the file and then `exclude` it, for every check of this pack' % (
                name, n, ' '.join(words[:200].split()), ' (nor in %d more)' % (len(partly) - 1) if partly[1:] else ''))

    def aged(name, version):
        """Why the licence of a package has to be read for this version, or None."""
        same, numbers = str if ':' in name else lambda x: _numbers(x) or x, _numbers(version)
        if '*' in at[name] or same(version) in map(same, at[name]) or numbers and any(all(SIGNS[sign](numbers, x) for sign, x in bounds) for bounds in ranges[name].values()):
            return None
        read = ', '.join(sorted([*at[name], *ranges[name]]))
        return '%s %s is in use, and its licence was read %s%s' % (
            name, version, 'at ' + read if read else 'for no version',
            '; a range holds only for versions of numbers and dots' if ranges[name] and not numbers else '')

    def versions(i):
        locked = {}                     # folder -> the names that its lock files cover
        for name in i.unread:
            kind = 'manifest' if reader(name) else 'lock file' if lock_of(name) else None
            if kind and not matches(name, s['exclude']):
                yield Finding('licences.versions', name, 'the %s cannot be read: it is a link, too large or no text' % kind)
        files = [p for p in i.parts if p.kind == 'file' and (p.text or p.name in i.tree) and not matches(p.name, s['exclude'])]     # and not deleted
        for p in (p for p in files if lock_of(p.name)):
            read, text = LOCKS[lock_of(p.name)], p.text.removeprefix('\ufeff')
            try:
                if not read or not text.strip():
                    raise ValueError('it is empty' if read else 'nothing here reads this kind')
                held = sorted({(name, str(version), known) for name, version, known in read(text) if name not in own and (known or name in packages)})
            except (ValueError, AttributeError, TypeError, KeyError) as e:
                yield Finding('licences.versions', p.name, 'the lock file cannot be read: %s' % (e if isinstance(e, ValueError) else repr(e)))
                continue
            line = _lines_of(p.text)
            for name, version, known in held:
                locked.setdefault(posixpath.dirname(p.name), set()).update((_bare(name), _bare(known)))
                for why in filter(None, (refused(name), name in packages and aged(name, version))) if name or version else ():
                    yield Finding('licences.versions', p.name, why, AGAIN, line(name), about=name)
        for p in (p for p in files if reader(p.name)):
            try:
                text = p.text.removeprefix('\ufeff')
                names, pinned = set(reader(p.name)(text)), pins(p.name, text)
            except (ValueError, AttributeError, TypeError) as e:
                yield Finding('licences.versions', p.name, 'the manifest cannot be read: %s' % e)
                continue
            line = _lines_of(text)
            alone = reader(p.name) is _requirements
            covered = [locked[x] for x in ('', *(p.name[:n] for n, c in enumerate(p.name) if c == '/')) if x in locked and not alone]
            for name in sorted((names - own) & set(packages)):          # licences.dependencies asks for the others
                there = pinned.get(name, {''})
                for why in filter(None, (aged(name, version) for version in sorted(there - {''}))):
                    yield Finding('licences.versions', p.name, why, AGAIN, line(name), about=name)
                if '' in there and '*' not in at[name] and not any(_bare(name) in x for x in covered):
                    yield Finding('licences.versions', p.name, 'no lock file and no pin says which version of %s is in use' % name, PIN_IT if alone else LOCK, line(name), about=name)

    reads = frozenset({'change'})
    made = [Check('licences.dependencies', dependencies, reads, ENFORCE), Check('licences.imports', imports, reads, ENFORCE)]
    if s['sources']:
        made.append(Check('licences.notices', notices, reads, ENFORCE))
    if s['versions']:
        made.append(Check('licences.versions', versions, reads, ENFORCE, needs=tuple('**/' + x for x in (*MANIFESTS, *LOCKS))))
    return made


def _change(name, text, *tree):
    return Input('change', (Part(name, text),), tree=frozenset((name, *tree)))


def _locked(name, text, *more):
    """A change to a lock file, and to other files, as (name, text) each."""
    return Input('change', tuple(Part(*x) for x in ((name, text), *more)))


def _asks(name, spec, entries):
    """A package.json with one dependency, and a package-lock.json with the same one and with these entries."""
    d = {'dependencies': {name: spec}}
    return _locked('package-lock.json', json.dumps({'packages': {'': d, **entries}}), ('package.json', json.dumps(d)))


UV = '[[package]]\nname = "left-pad-py"\nversion = "%s"\nsource = { registry = "https://pypi.org/simple" }\n\n'
OURS = '[[package]]\nname = "our-soup"\nversion = "0.1"\nsource = { editable = "." }\n\n'
GIT = '[[package]]\nname = "stew"\nversion = "3"\n%s\n'
NPM = '{"packages": {"": {"name": "ours"}, "node_modules/tidy": {"version": "%s"}, "node_modules/a/node_modules/x": {"name": "tidy", "version": "2.0.0"}}}'
PEER = '{"peerDependencies": {"leek": "3"}, "peerDependenciesMeta": {"leek": {"optional": %s}}}'
NEEDS = '[project]\ndependencies = ["%s"]\n'
POETRY = '[project]\ndependencies = [%s]\n[tool.poetry.group.dev.dependencies]\nleft-pad-py = %s\n'
TGZ = 'https://files.example/stew-2.0.0.tgz'
READ = {'versions': True, 'packages': {'left-pad-py': {'licence': 'MIT', 'version': '1.2'}, 'npm:tidy': {'licence': 'ISC', 'version': ['1.0.0', '2.0.0']},
                                       'any': {'licence': 'MIT', 'version': '*'}, 'cargo:soup': {'licence': 'MIT', 'version': '1.0.0'}, 'copyleaf': 'GPL-3.0-only',
                                       **dict.fromkeys(('stew', 'npm:leek'), {'licence': 'MIT', 'version': '3'}), 'npm:stew': {'licence': 'MIT', 'version': '*'},
                                       TGZ: {'licence': 'MIT', 'version': '2.0.0'},
                                       **dict.fromkeys(('basil', 'cargo:basil', 'npm:basil'), {'licence': 'MIT', 'version': ['1.0', '>=1.2, <2', '>3.1,<=4']}), 'mint': {'licence': 'MIT', 'version': '>=1.2'},
                                       'old': 'MIT', 'github:home/stew': 'MIT', 'git+https://git.example/stew.git@feature/x': 'MIT', 'git+https://git.example/salt.git@feature/x': 'MIT', **dict.fromkeys(('https://git.example/stew', 'git+ssh://git@git.example/stew.git'), {'licence': 'MIT', 'version': 'ab12'})}}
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
    *[Fixture('licences.notices', bad, _change('soup.c', '/* under the %s */\n' % x.replace('~', 'Commons')), {'allowed': [*PERMISSIVE, *more]}) for bad, more, texts in (
        (True, (), ('Creative ' + 'Commons Attribution-NonCommercial-ShareAlike 4.0', 'Creative ' + 'Commons Attribution\n * Non-Commercial', 'Creative ' + 'Commons BY-ND 4.0',
                    'Creative ' + 'Commons Attribution 4.0', 'MIT licence with the Commons ' + 'Clause', 'Elastic ' + 'License 2.0', 'PolyForm ' + 'Small Business License 1.0.0',
                    'Functional ' + 'Source License, Version 1.1', 'European ' + 'Union Public Licence v. 1.2', 'GNU ' + 'Free Documentation License',
                    'Creative ~ CC-BY-NC-4.0', 'Creative ~ CC BY-NC 4.0', 'Creative ~ (CC BY-NC-SA 4.0)', 'Creative ~: Attribution-NonCommercial 4.0', 'Creative ~ \u2014 Attribution 4.0',
                    'Creative ~ Attribution-NonCommercial, CC0 for the data', 'Creative ~ by-nc-sa 4.0', 'Creative ~ cc-by-4.0', 'Creative ~ [Attribution-NonCommercial 4.0]', 'Creative ~ _Attribution-NonCommercial_', 'Creative ~ "Attribution-NonCommercial 4.0"', 'Creative ~ \u201cAttribution\u201d', 'Creative ~ Zero, Attribution-NonCommercial 4.0', 'Creative ~ Attribution-NonCommercial */\nzero = 0; /*',
                    'Creative ~ Attribution-NonCommercial\n */\n// and\nZero::new(); /*', 'GNU General\n//! Public ' + 'License', "Mozilla\n#' Public " + 'License',
                    'COMMONS ' + 'CLAUSE', 'Elastic ' + 'License, Version 2.0', 'Elastic ' + 'License v2', 'PolyForm ' + 'Noncommercial License 1.0.0')),
        (True, ('PolyForm-Small-Business-1.0.0',), ('PolyForm ' + 'Noncommercial License 1.0.0', 'PolyForm ' + 'Strict License 1.0.0')),
        (True, ('CC-BY-4.0', 'CC-BY-NC-SA-4.0'), ('Creative ' + 'Commons Attribution, NonCommercial 4.0', 'Creative ' + 'Commons Attribution Share\n * Alike 4.0',
                                                   *('Creative ~ Attribution%s 4.0' % x for x in (' NoDerivatives', '\u2013NonCommercial', ' (NonCommercial)', ' & NonCommercial', ' and ShareAlike', '-\n//! NonCommercial')),
                                                   'Creative ~ Attribution 4.0. Creative ~ Attribution-NonCommercial-4.0', 'Creative ~ cc-by-nc-4.0',
                                                   *('Creative ~ Attribution%s' % x for x in (' NonCommercial-licensed', ' NonCommercial_4.0', ' NonCommercial-v4.0', ', ShareAlike-only', ' NonCommercialNoDerivs-only', ' 3.0, NoDerivatives')))),
        (True, ('CC-BY-ND-4.0',), ('Creative ~ Attribution, No Derivative Works, NonCommercial 4.0',)),
        (False, ('CC-BY-SA-4.0', 'PolyForm-Noncommercial-1.0.0', 'LicenseRef-Commons' + '-Clause'), (
            'CREATIVE ' + 'COMMONS ATTRIBUTION AND SHAREALIKE', 'PolyForm ' + 'Non-Commercial License', 'PolyForm ' + 'Noncommercial 1.0.0. See the PolyForm ' + 'License', 'the Commons ' + 'Clause',
            'Creative ~ Attribution-ShareAlike 4.0. The Creative ~ license', 'Creative ~ Attribution-ShareAlike 4.0. All of it is under the Creative ~')),
        (False, ('CC-BY-4.0', 'EUPL-1.2', 'FSL-1.1-MIT', 'PolyForm-Small-Business-1.0.0', 'GFDL-1.3-only', 'Elastic-2.0'), (
            'Creative ~ Attribution */\nSA = 1; /*', 'European ' + 'Union Public Licence', 'Functional ' + 'Source License', 'PolyForm ' + 'Small Business License', 'GNU ' + 'Free Documentation License',
            'Elastic ' + 'License, Version 2.0. See the ELASTIC ' + 'LICENSE')),
        (False, ('CC-BY-4.0', 'LGPL-3.0-only'), ('Creative ' + 'Commons Attribution 4.0', 'GNU Lesser General ' + 'Public License. See the Lesser General ' + 'Public Licence')),
        (False, (), ('Creative ' + 'Commons Zero v1.0', 'Creative ' + 'Commons CC0 1.0', 'rules of the kitchen, with a photo by Creative Commons search', 'apache commons ' + 'clause parser',
                     'care of an elastic ' + 'license server', 'GNU make, whose license.txt is not here', 'General Public Transport Licence', 'MIT ' + 'License, built with GNU Make. MIT ' + 'License.',
                     'rules of GNU Awk 5.0\n *\n * License: MIT', 'GNU\n * Licensed as the kitchen is', 'photo from Creative ~\n * License: MIT', 'photo from Creative ~. Attribution is below', 'work of Creative ~ by the cook', 'one of the names PolyForm-Strict-1.0.0', 'the value general-public-' + 'license', '["MIT ' + 'License", "Creative ~"]', 'MIT ' + 'License, built with GNU Make. Zlib ' + 'License.', 'GNU Make. Kitchen ' + 'License 1.0', 'GNU Make\n * Zlib ' + 'License', 'GNU Make\n * Boost Software ' + 'License',  'Elastic ' + 'LicenseServer'))) for x in texts],
    Fixture('licences.notices', True, _change('soup.c', '/* Creative ' + 'Commons Attribution, CC0 for the data */\n'), {'allowed': ['CC-BY-4.0']}),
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
    *[Fixture('licences.versions', False, _locked(name, text), READ) for name, text in (
        ('uv.lock', UV % '1.2.0'), ('uv.lock', 'version = 1\n'), ('stew.lock', 'x'),
        ('uv.lock', '\ufeffversion = 1\n' + UV % '1.2' + OURS), ('app/poetry.lock', '[[package]]\nname = "Left_Pad.py"\nversion = "1.2"\n'),
        ('uv.lock', GIT % 'source = { git = "https://git.example/stew?rev=main#ab12" }'), ('uv.lock', '[[package]]\nname = "any"\nversion = "7"\n'),
        ('poetry.lock', GIT % '[package.source]\ntype = "git"\nurl = "https://git.example/stew"\nreference = "main"\nresolved_reference = "ab12"'),
        ('poetry.lock', GIT % '[package.source]\ntype = "directory"\nurl = "stew"'), ('package-lock.json', NPM % '1.0.0'),
        ('package-lock.json', '{"packages": {"node_modules/ours": {"resolved": "ours", "link": true}, "ours": {"version": "1"}}}'),
        ('package-lock.json', '{"packages": {"node_modules/stew": {"version": "1", "resolved": "git+ssh://git@git.example/stew.git#ab12"}}}'))],
    *[Fixture('licences.versions', True, _locked(name, text), READ) for name, text in (
        ('uv.lock', UV % '1.3'), ('uv.lock', '[[package]]\nname = "old"\nversion = "1"\n'), ('uv.lock', '[[package]]\nname = "unheard-of"\nversion = "1"\n'),
        ('uv.lock', '[[package]]\nname = "copyleaf"\nversion = "1"\n'), ('uv.lock', GIT % 'source = { git = "https://git.example/stew#cd34" }'),
        ('uv.lock', GIT % 'source = { url = "https://files.example/stew.whl" }'), ('package-lock.json', NPM % '1.0.1'), ('package-lock.json', '{"dependencies": {}}'),
        ('Cargo.lock', '[[package]]\nname = "soup"\nversion = "1.0.1"\nsource = "registry+https://index.example"\n'), ('uv.lock', '[[package]]\nname = "x"\n'),
        ('Cargo.lock', '[[package]]\nname = "stew"\nversion = "1"\nsource = "git+https://git.example/stew?branch=main#cd34"\n'), ('uv.lock', '['),
        ('uv.lock', '\ufeff\n'), ('uv.lock', GIT % 'source = { url = "" }'), ('npm-shrinkwrap.json', NPM % '1.0.1'), ('package-lock.json', NPM % '1.0'),
        ('poetry.lock', (GIT % '[package.source]\ntype = "directory"\nurl = "stew"').replace('3', '4')), ('Cargo.lock', '[[package]]\nname = "soup"\nversion = "2"\n'),
        *((x, 'x') for x in ('pdm.lock', 'Pipfile.lock', 'pylock.toml', 'pylock.dev.toml', 'stew.py.lock', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lock', 'bun.lockb')))],
    *[Fixture('licences.versions', bad, _asks('stew', spec, {'node_modules/stew': {'version': version, 'resolved': at}}), READ) for bad, spec, version, at in (
        (False, TGZ + '#x', '2.0.0', TGZ + '#x'), (True, TGZ, '2.0.1', TGZ + '#x'), (False, '1', '1', 'https://files.example/1.tgz'), (True, './stew.tgz', '1', 'file:stew.tgz'),
        (False, 'github:home/stew#v1', '1', 'git+ssh://git@git.example/stew.git#ab12'))],
    Fixture('licences.versions', True, _asks('tidy', '1', {'node_modules/tidy': {'version': '1.0.0', 'dependencies': {'stew': 'https://files.example/1.tgz'}},
                                                           'node_modules/stew': {'version': '1', 'resolved': 'https://files.example/1.tgz'}}), READ),
    *[Fixture('licences.versions', bad, _asks('leek', 'file:leek', x), READ) for bad, x in (
        *((bad, {'node_modules/leek': {'resolved': 'leek', 'link': True}, 'leek': x}) for bad, x in ((False, {'version': '3'}), (True, {'version': '4'}), (True, {}))),
        *((bad, {'node_modules/leek': {'resolved': 'file:leek', 'version': x}}) for bad, x in ((False, '3'), (True, '4'))), (True, {}))],
    *[Fixture('licences.versions', bad, _locked('package-lock.json', '{"packages": {"": %s}}' % PEER % x, ('package.json', PEER % x)), READ)
      for bad, x in ((False, 'true'), (True, 'false'))],
    Fixture('licences.versions', False, _locked('Cargo.lock', '[[package]]\nname = "ours"\nversion = "1"\n\n[[package]]\nname = "soup"\nversion = "1.0.0"\n'
                                                'source = "registry+https://index.example"\n'), READ),
    *[Fixture('licences.versions', True, Input('change', (), unread=(x,)), READ) for x in ('package-lock.json', 'requirements.txt')],
    Fixture('licences.versions', False, Input('change', (Part('old/uv.lock', UV % '1.3'),), unread=('old/yarn.lock', 'old/requirements.txt', 'photo.png')), {**READ, 'exclude': ['old/**']}),
    *[Fixture('licences.versions', False, _change('requirements.txt', x), READ) for x in (
        'left_pad.py===1.2\n', 'left_pad.py==v1.2.0\n', 'left_pad.py (==1.2)\n',
        'left_pad.py[hot] == 1.2 ; python_version > "3"\n', 'left_pad.py==1.2 --hash=x\n', 'any>=1\n', 'unheard-of\n')],
    *[Fixture('licences.versions', True, _change('requirements.txt', x), READ) for x in (
        'left_pad.py==1.2.10\n', 'left_pad.py (==1.2,<2)\n', 'left_pad.py==1.2 ; python_version < "3"\nleft_pad.py>=1.2 ; python_version >= "3"\n',
        'left_pad.py==1.3\n', 'left_pad.py>=1.2\n', 'left_pad.py==1.*\n', 'left_pad.py==1.2,<2\n', 'old==1\n', 'left_pad.py==1.2\nleft_pad.py==1.3; python_version < "3"\n')],
    Fixture('licences.versions', True, _change('pyproject.toml', '[build-system]\nrequires = ["left-pad-py==1.3"]\n'), READ),
    *[Fixture('licences.versions', bad, _change('requirements.txt', 'basil==%s\n' % x), READ) for bad, versions in (
        (False, ('1', '1.0.0', '1.2', '1.2.0', '1.10', '1.99.7', '1.5.0.0.1', '1.7.1735312345678901234', '3.1.0.1', '4.0')),
        (True, ('1.1.9', '2', '2.0.0', '3.1', '4.0.1', '20', '1.5rc1', '1.5.post1', '1.5+hot', '1.5-1', '1.\u0665', '1!1.5', 'ab12'))) for x in versions],
    *[Fixture('licences.versions', bad, _locked('Cargo.lock', '[[package]]\nname = "basil"\nversion = "%s"\nsource = "registry+https://index.example"\n' % x), READ)
      for bad, x in ((False, '1.2.0'), (False, '1.10.3'), (True, '2.0.0'), (True, '1.5.0-rc.1'), (True, '1.5.0-0'), (True, '1.5.0+hot'))],
    *[Fixture('licences.versions', bad, _locked('package-lock.json', '{"packages": {"node_modules/basil": {"version": "%s"}}}\n' % x), READ)
      for bad, x in ((False, '1.5.0'), (True, '2.0.0'), (True, '1.5.0-0'))],
    *[Fixture('licences.versions', True, x, READ) for x in (                # the text of a range is no version
        _change('requirements.txt', 'basil>=1.2,<2\n'), _change('requirements.txt', 'mint==>=1.2\n'), _change('pyproject.toml', POETRY % ('', '"1.2"\nmint = ">=1.2"')),
        _locked('uv.lock', '[[package]]\nname = "mint"\nversion = ">=1.2"\n'))],
    *[Fixture('licences.versions', bad, _locked('uv.lock', GIT % 'source = { git = "https://git.example/stew?rev=main#ab12" }', (
        'pyproject.toml', NEEDS % ('stew @ git+https://git.example/%s.git@feature/x' % x))), READ) for x, bad in (('stew', False), ('salt', True))],
    *[Fixture('licences.versions', bad, _change('pyproject.toml', POETRY % x), READ) for bad, x in (
        (False, ('"left-pad-py==1.2"', '{source = "kitchen"}')), (True, ('"left-pad-py==1.2"', '">=1"')), (True, ('', '{source = "kitchen"}')),
        *((False, ('', x)) for x in ('"1.2"', '"==1.2"', '{version = "1.2"}')), *((True, ('', x)) for x in ('"1.3"', '"^1.2"', '"1.2 || 1.3"')))],
    Fixture('licences.versions', True, _change('pyproject.toml', POETRY.replace('poetry', 'kitchen') % ('', '"1.2"')), READ),
    Fixture('licences.versions', True, Input('change', (Part('uv.lock', '', before=UV % '1.2'), Part('pyproject.toml', NEEDS % 'left_pad.py>=1', before=NEEDS % 'left_pad.py>=1'))), READ),
    *[Fixture('licences.versions', True, Input('change', (Part('package.json', '{', before=x),)), READ) for x in ('{', '{}')],
    Fixture('licences.versions', False, Input('change', (Part('uv.lock', '', before='['),)), READ), Fixture('licences.versions', True, _change('uv.lock', ''), READ),
    *[Fixture('licences.versions', bad, _locked(lock, UV % '1.2', (name, NEEDS % 'left_pad.py==1.*", "left_pad.py==1.2,<2')), READ) for bad, lock, name in (
        (False, 'uv.lock', 'pyproject.toml'), (False, 'uv.lock', 'a/pyproject.toml'), (False, 'a/uv.lock', 'a/b/c/pyproject.toml'),
        (True, 'a/uv.lock', 'b/pyproject.toml'), (True, 'a/uv.lock', 'ab/pyproject.toml'), (True, 'a/uv.lock', 'pyproject.toml'))],
    Fixture('licences.versions', True, _locked('uv.lock', UV % '1.2', ('requirements.txt', 'left_pad.py>=1\n')), READ),
    Fixture('licences.versions', False, _locked('uv.lock', UV % '1.2', ('pyproject.toml', POETRY % ('', '"1.2||1.3"'))), READ),
    Fixture('licences.versions', False, _locked('uv.lock', UV % '1.3', ('requirements.txt', 'left_pad.py==1.4\n')), {**READ, 'own': ['left-pad-py']}),
    *[Fixture('licences.versions', bad, _locked('uv.lock', '[[package]]\nname = "stew"\nversion = "%s"\nsource = { directory = "stew" }\n' % x, ('pyproject.toml', NEEDS % 'stew')), READ)
      for bad, x in ((False, '3'), (True, '4'))],
]

pack = Pack('licences', (1, 4), checks, {
    'allowed': PERMISSIVE,              # the SPDX identifiers a project may borrow under
    'packages': {},                     # each package it depends on, with its SPDX expression, or that and the version it was read at
    'versions': False,                  # ask for the version of each licence, and for the packages that only a lock file names
    'modules': {},                      # an importable module whose package has another name: yaml = "PyYAML"
    'own': [],                          # the project's own packages
    'roots': ['.', 'src'],              # where its own modules are, seen from each folder above the file that imports them
    'sources': SOURCES,                 # the files searched for notices
    'exclude': [],                      # files that none of the checks looks at
}, FIXTURES)
