"""The rules of dependency between the layers, and what the core may not name."""
import ast
import os
import re
import sys

import pytest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src', 'agent_verifier')
# Lowest first. A module imports only from the lines above its own.
LAYERS = [['model', 'match', 'shell'], ['read.diff'], ['read'], ['kinds'], ['types'], ['check'], ['compose', 'ext'], ['config', 'fixtures', 'damage'], ['output'], ['protocol', 'edge', 'edge.archives', 'edge.command'], ['edge.repository'],
          ['__init__'], ['serve'], ['cli'], ['__main__']]
RANK = {m: n for n, line in enumerate(LAYERS) for m in line}
CORE = [m for m in RANK if m.split('.')[0] in ('model', 'match', 'shell', 'read', 'kinds', 'types', 'check', 'compose')]     # no input or output at all
IO = {'os', 'io', 'sys', 'pathlib', 'subprocess', 'socket', 'urllib', 'http', 'shutil', 'tempfile', 'importlib'}
CALLS = {'open', 'print', 'input', 'exec', 'eval', '__import__', 'breakpoint'}


def modules():
    out = {}
    for folder, _, files in os.walk(SRC):
        for f in files:
            if f.endswith('.py'):
                name = os.path.relpath(os.path.join(folder, f), SRC)[:-3].replace(os.sep, '.')
                with open(os.path.join(folder, f), encoding='utf-8') as fh:
                    out[name.removesuffix('.__init__')] = fh.read()
    return out


def imports(text):
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from ['%s.%s' % (node.module, a.name) for a in node.names]


def breaches(name, text):
    """Each import that its layer does not allow, and in the core each call that reads, writes or runs text."""
    for node in ast.walk(ast.parse(text)):
        if name in CORE and isinstance(node, ast.Name) and node.id in CALLS:
            yield node.id
    for full in imports(text):
        top, _, rest = full.partition('.')
        if top == 'agent_verifier':
            used = next((m for m in ('.'.join(rest.split('.')[:n]) for n in (2, 1)) if m in RANK), None)
            if used is None or RANK[used] >= RANK[name]:
                yield full
        elif top not in sys.stdlib_module_names or name in CORE and (top in IO):
            yield full


def test_every_module_has_a_layer():
    assert set(modules()) == set(RANK)


@pytest.mark.parametrize('name', RANK)
def test_layers(name):
    assert list(breaches(name, modules()[name])) == []


@pytest.mark.parametrize('name, text', [
    ('compose', 'from agent_verifier import config'), ('model', 'from agent_verifier.check import Check'),
    ('config', 'import agent_verifier_licences'), ('check', 'import os'), ('cli', 'import yaml'),
    ('compose', 'def f(i):\n    print(i)'), ('model', 'x = open'),
])
def test_a_planted_breach_is_caught(name, text):
    assert list(breaches(name, text))


WORDS = re.compile(r'level5|git(hub|lab)|bitbucket|claude|codex|gemini|qwen|grok|cursor|copilot|openai|anthropic|google|licen[cs]es?\b|secret', re.I)


def test_the_core_names_no_team_host_harness_or_area():
    assert [(n, m.group(0)) for n, text in modules().items() for m in WORDS.finditer(text)] == []
    assert WORDS.search('if host == "github.com"')
