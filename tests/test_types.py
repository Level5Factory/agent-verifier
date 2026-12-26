"""Types: declared by packs, never by the core; a refinement keeps every field of its parent."""
import pytest

from agent_verifier import Pack
from agent_verifier.ext import types_of
from agent_verifier.kinds import Item
from agent_verifier.types import Field, Type, Types, TypesError

DOCUMENT = Type('document', (Field('title', r'^## \S'),))
NOTE = Type('release-note', (Field('version', r'\bVersion \d+(\.\d+)*'), Field('date', r'\b\d{1,2} [A-Z][a-z]+ \d{4}\b'),
                             Field('link', r'https://', required=False)), refines='document')
BOOKING = Type('booking', (Field('date', r'^Date: '), Field('place', r'^Place: ')))


def test_the_core_alone_declares_no_type():
    assert Types().kinds() == ()
    assert types_of([]).kinds() == ()


def test_a_refinement_holds_its_parents_fields_first_then_its_own():
    t = Types([NOTE, DOCUMENT])
    assert [f.name for f in t.fields('release-note')] == ['title', 'version', 'date', 'link']
    assert t.parents('release-note') == ('document',)


def test_every_duty_of_a_parent_is_a_duty_of_its_refinements():
    t = Types([DOCUMENT, NOTE, Type('patch-note', (Field('fix', r'fixes'),), refines='release-note')])
    for kind in t.kinds():
        for parent in t.parents(kind):
            assert set(t.fields(parent)) <= set(t.fields(kind))
    assert t.missing('patch-note', 'Version 2.1, 4 May 2027, fixes it') == ('title',)


def test_what_a_text_lacks():
    t = Types([BOOKING])
    assert t.missing('booking', '## Train\nDate: 3 May 2027\nPlace: Lyon\n') == ()
    assert t.missing('booking', '## Hotel\nDate: 3 May 2027\n') == ('place',)
    assert t.missing('release-note', 'anything') == ()                  # a kind no type declares asks for nothing


def test_an_optional_field_may_be_missing():
    assert Types([DOCUMENT, NOTE]).missing('release-note', '## Release\nVersion 2.1, 4 May 2027.') == ()


def test_items_that_declare_a_kind_no_type_declares():
    found = [Item('text', 'A', 'booking', '', 0, 0), Item('text', 'B', 'menu', '', 0, 0), Item('text', 'C', '', '', 0, 0)]
    assert [i.heading for i in Types([BOOKING]).unknown(found)] == ['B']


@pytest.mark.parametrize('declared, says', [
    ([BOOKING, Type('booking', by='other')], "the kind 'booking' is declared twice"),
    ([NOTE], "'release-note' refines 'document', which no type declares"),
    ([Type('a', refines='b'), Type('b', refines='a')], 'in a cycle'),
    ([DOCUMENT, Type('page', (Field('title', r'x'),), refines='document')], "declares the field 'title' again"),
    ([Type('a', (Field('x', r'('),))], 'is no pattern'),
    ([Type('', by='p')], 'a type with no kind'),
])
def test_types_that_do_not_hold_together_are_refused(declared, says):
    with pytest.raises(TypesError) as e:
        Types(declared)
    assert says in str(e.value)


def test_packs_declare_the_types_and_each_is_named_by_its_pack():
    a = Pack('travel', (1, 3), lambda s: [], types=(BOOKING,))
    b = Pack('docs', (1, 3), lambda s: [], types=(DOCUMENT, NOTE))
    t = types_of([a, b])
    assert t.kinds() == ('booking', 'document', 'release-note')
    assert t.get('booking').by == 'travel'
    with pytest.raises(TypesError, match='by travel and other'):
        types_of([a, Pack('other', (1, 3), lambda s: [], types=(BOOKING,))])
