"""The core reads a corpus of recorded inputs into the model, with no team's rules (V3).

The corpus is invented (tests/corpus/README.md). Its events come in through the harness protocol, its diff through the
reader of diffs; then the messages are cut into items, and the items held to types that a test pack declares."""
import os

from agent_verifier import Pack
from agent_verifier.ext import types_of
from agent_verifier.kinds import Tagging, of_input
from agent_verifier.protocol import read
from agent_verifier.read import change
from agent_verifier.types import Field, Type

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'corpus')
TAG = Tagging(tag=r'<!-- kind: (?P<kind>[a-z-]+) -->')
DESK = Pack('desk', (1, 3), lambda s: [], types=(
    Type('answer', (Field('ticket', r'\bT-\d+'),)),
    Type('booking', (Field('date', r'^Date: '), Field('place', r'^Place: '))),
    Type('summary'),
    Type('next-steps', (Field('a step', r'^- '),)),
    Type('document', (Field('title', r'^## \S'),)),
    Type('release-note', (Field('version', r'\bVersion \d'), Field('date', r'\b\d{1,2} [A-Z][a-z]+ \d{4}')), refines='document'),
))


def events():
    with open(os.path.join(HERE, 'events.jsonl'), encoding='utf-8') as f:
        return [read(line)[0] for line in f if line.strip()]


def test_every_recorded_event_is_read_and_nothing_is_ignored():
    with open(os.path.join(HERE, 'events.jsonl'), encoding='utf-8') as f:
        assert all(read(line)[1] == () for line in f if line.strip())
    assert [i.surface for i in events()] == ['message', 'message', 'tool', 'tool', 'message', 'message', 'message']


def test_the_messages_items_and_their_kinds():
    found = [(i.heading, i.kind) for e in events() for i in of_input(e, TAG)]
    assert found == [
        ('', ''),
        ('', ''), ('About your parcel', 'answer'), ('What happens next', 'next-steps'),
        ('Your trip', 'summary'), ('Train', 'booking'), ('Hotel', 'booking'),
        ('Release 2.1', 'release-note'),
        ('', 'figure'),
    ]


def test_the_items_held_to_the_types_that_a_pack_declares():
    types = types_of([DESK])
    items = [i for e in events() for i in of_input(e, TAG)]
    lacking = [(i.heading, types.missing(i.kind, i.text)) for i in items if i.kind in types]
    assert ('Hotel', ('place',)) in lacking
    assert ('Release 2.1', ('title',)) not in lacking                # the heading is its title, a duty of `document`
    assert all(not m for h, m in lacking if h != 'Hotel')
    assert [i.kind for i in types.unknown(items)] == ['figure']


def test_with_no_configuration_no_kind_is_declared_and_no_type_is_known():
    assert {i.kind for e in events() for i in of_input(e)} == {''}
    assert types_of([]).kinds() == ()


def test_the_recorded_diff():
    with open(os.path.join(HERE, 'change.diff'), encoding='utf-8') as f:
        i = change(f.read())
    assert [p.name for p in i.parts] == ['docs/guide.md', 'notes/new.md', 'old.txt', 'café menu.txt']
    assert i.unread == ('logo.png',)
    guide = i.parts[0].text.split('\n')
    assert guide[4:6] == ['The search page shows twenty results.', 'Each result links to its page.']
    assert i.parts[1].before is None and i.parts[2].text == ''
    assert i.tree == frozenset({'docs/guide.md', 'notes/new.md', 'café menu.txt', 'logo.png'})     # old.txt is deleted
