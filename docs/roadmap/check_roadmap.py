"""The roadmap's probe: `docs/ROADMAP.md` against `docs/roadmap/packages.json`, and the issues on GitHub.

    python3 docs/roadmap/check_roadmap.py                       the checks; exit 1 on any failure
    python3 docs/roadmap/check_roadmap.py --write               rewrite the generated tables of docs/ROADMAP.md
    python3 docs/roadmap/check_roadmap.py --github OWNER/REPO   also each package's issue and the epic

It fails when the packages and the roadmap no longer hold together: a package without its fields, a need that names
no package, a cycle of needs, a goal that no package covers or that is not defined, or a table of the roadmap that
differs from what the packages give. With `--github`, issue #n must be package Vn under its title. The standard
library only."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SIZES = {'S', 'M', 'L'}
FIELDS = ('id', 'track', 'size', 'title', 'goals', 'needs', 'what', 'done', 'touches', 'tests')
MARKS = {'goals': ('<!-- goals:start -->', '<!-- goals:end -->'),
         'packages': ('<!-- packages:start -->', '<!-- packages:end -->')}


def load(root=ROOT):
    with open(os.path.join(root, 'docs', 'roadmap', 'packages.json'), encoding='utf-8') as f:
        return json.load(f)


def number(pid):
    return int(pid[1:])


def problems(doc):
    """Each way the packages fail to hold together, as a line."""
    out = []
    pk = doc.get('packages', [])
    ids = [p.get('id') for p in pk]
    if ids != ['V%d' % i for i in range(1, len(pk) + 1)]:
        out.append('the packages are not V1 to V%d in order: %s' % (len(pk), ', '.join(map(str, ids))))
    goals = doc.get('goals', {})
    known = set(ids)
    for p in pk:
        pid = p.get('id', '?')
        for k in FIELDS:
            if k not in p or p[k] in ('', None):
                out.append('%s has no %s' % (pid, k))
        if p.get('size') not in SIZES:
            out.append('%s has the size %r, not one of S, M, L' % (pid, p.get('size')))
        for k in ('what', 'done'):
            if not p.get(k):
                out.append('%s says nothing under %s' % (pid, k))
        for n in p.get('needs', []):
            if n not in known:
                out.append('%s needs %s, which is no package' % (pid, n))
            elif n == pid:
                out.append('%s needs itself' % pid)
        for g in p.get('goals', []):
            if g not in goals:
                out.append('%s covers %s, which is no goal' % (pid, g))
    covered = {g for p in pk for g in p.get('goals', [])}
    for g in goals:
        if g not in covered:
            out.append('the goal %s is covered by no package' % g)
    out += cycles(pk)
    return out


def cycles(pk):
    needs = {p.get('id'): [n for n in p.get('needs', []) if n != p.get('id')] for p in pk}
    state, out = {}, []

    def visit(v, path):
        if state.get(v) == 1:
            out.append('a cycle of needs: %s' % ' -> '.join(path[path.index(v):] + [v]))
            return
        if state.get(v) == 2 or v not in needs:
            return
        state[v] = 1
        for n in needs[v]:
            visit(n, path + [v])
        state[v] = 2

    for v in needs:
        visit(v, [])
    return out


def tables(doc):
    """The two generated tables, as the roadmap holds them between its marks."""
    pk = doc['packages']
    by_goal = {}
    for p in pk:
        for g in p['goals']:
            by_goal.setdefault(g, []).append(p['id'])
    goals = ['| Goal | What it means | Packages |', '| --- | --- | --- |']
    for g, text in doc['goals'].items():
        goals.append('| %s | %s | %s |' % (g, text, ', '.join(sorted(by_goal.get(g, []), key=number))))
    packages = ['| # | Package | Track | Size | Needs | Goals |', '| --- | --- | --- | --- | --- | --- |']
    for p in pk:
        packages.append('| %s | %s | %s | %s | %s | %s |' % (
            p['id'], p['title'], p['track'], p['size'], ', '.join(p['needs']) or 'none', ', '.join(p['goals'])))
    return {'goals': '\n'.join(goals), 'packages': '\n'.join(packages)}


def section(text, name):
    start, end = MARKS[name]
    if start not in text or end not in text:
        return None
    return text.split(start, 1)[1].split(end, 1)[0].strip('\n')


def check_file(root, doc):
    path = os.path.join(root, 'docs', 'ROADMAP.md')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    out = []
    for name, table in tables(doc).items():
        held = section(text, name)
        if held is None:
            out.append('docs/ROADMAP.md lacks the marks of its %s table' % name)
        elif held != table:
            out.append('docs/ROADMAP.md: the %s table differs from docs/roadmap/packages.json '
                       '(run check_roadmap.py --write)' % name)
    return out


def write(root, doc):
    path = os.path.join(root, 'docs', 'ROADMAP.md')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    for name, table in tables(doc).items():
        start, end = MARKS[name]
        head, rest = text.split(start, 1)
        text = head + start + '\n' + table + '\n' + end + rest.split(end, 1)[1]
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def issue_title(p):
    return '%s (%s): %s' % (p['id'], p['track'], p['title'])


def gh_issue(repo, n):
    r = subprocess.run(['gh', 'api', 'repos/%s/issues/%d' % (repo, n)], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def check_github(doc, repo, fetch=gh_issue):
    out = []
    for p in doc['packages']:
        n = number(p['id'])
        i = fetch(repo, n)
        if i is None:
            out.append('issue #%d, for %s, is missing' % (n, p['id']))
        elif i.get('pull_request'):
            out.append('#%d is a pull request, not the issue of %s' % (n, p['id']))
        elif i.get('title') != issue_title(p):
            out.append('issue #%d is titled %r, not %r' % (n, i.get('title'), issue_title(p)))
    e = fetch(repo, doc['epic'])
    if e is None or e.get('pull_request') or not (e.get('title') or '').startswith('The roadmap'):
        out.append('issue #%d is not the epic, the roadmap' % doc['epic'])
    return out


def main(argv, root=ROOT, fetch=gh_issue):
    doc = load(root)
    if '--write' in argv:
        write(root, doc)
    out = problems(doc) + check_file(root, doc)
    if '--github' in argv:
        out += check_github(doc, argv[argv.index('--github') + 1], fetch)
    for line in out:
        print(line)
    print('roadmap: %s' % ('%d failures' % len(out) if out else '%d packages and %d goals hold together'
                           % (len(doc['packages']), len(doc['goals']))))
    return 1 if out else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
