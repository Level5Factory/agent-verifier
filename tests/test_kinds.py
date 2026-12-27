"""Kinds: a message cut into items, each with the kind its tag declares, in a syntax that is a setting."""
import pytest

from agent_verifier.kinds import MOST, ItemsError, Tagging, TaggingError, compiled, items, of_input
from agent_verifier.model import Input, Part

BRACKETS = Tagging(tag=r'\[(?P<kind>[a-z-]+)\]')
COMMENT = Tagging(tag=r'<!-- kind: (?P<kind>[a-z-]+) -->')


def message(text):
    return Part('text', text, 'message')


def test_with_no_tag_syntax_no_item_declares_a_kind():
    found = items(message('## Booking [booking]\nDate: 3 May\n'))
    assert [(i.heading, i.kind) for i in found] == [('Booking [booking]', '')]


def test_each_heading_starts_an_item_with_the_kind_its_tag_declares():
    text = 'Hello\n## Train [booking]\nDate: 3 May\n## Next\nmore\n'
    found = items(message(text), BRACKETS)
    assert [(i.heading, i.kind) for i in found] == [('', ''), ('Train', 'booking'), ('Next', '')]
    assert ''.join(i.text for i in found) == text
    assert all(text[i.start:i.end] == i.text for i in found)


def test_the_tag_syntax_is_a_setting():
    text = '## Train <!-- kind: booking -->\nDate: 3 May\n'
    assert items(message(text), BRACKETS)[0].kind == ''
    assert items(message(text), COMMENT)[0].kind == 'booking'
    assert items(message('Train ::booking\nx\n'), Tagging(tag=r'::(?P<kind>\w+)', heading=r'(?P<heading>.+::\w+)'))[0].kind == 'booking'


def test_text_before_the_first_heading_may_declare_its_kind_on_its_first_line():
    found = items(message('The table has 1,204 rows. [figure]\nmore\n## Next\n'), BRACKETS)
    assert [(i.heading, i.kind) for i in found] == [('', 'figure'), ('Next', '')]


def test_a_heading_inside_fenced_code_starts_no_item():
    text = '## Hotel [booking]\n```text\n## not one [booking]\n```\n~~~\n# nor this\n~~~\n'
    assert len(items(message(text), BRACKETS)) == 1
    assert len(items(message(text.replace('```text', 'text')), BRACKETS)) == 2      # planted: no fence, so it counts


def test_only_message_parts_are_cut_unless_asked():
    i = Input('tool', (Part('tool/input/text', '## A [x]\n', 'input'), Part('text', '## B [y]\n', 'message')))
    assert [x.kind for x in of_input(i, BRACKETS)] == ['y']
    assert [x.kind for x in of_input(i, BRACKETS, kinds=('input',))] == ['x']


def test_an_empty_message_has_no_items():
    assert items(message(''), BRACKETS) == ()
    assert items(message('\n\n'), BRACKETS) == ()


@pytest.mark.parametrize('tagging, says', [
    (Tagging(tag=r'['), 'is no pattern'),
    (Tagging(tag=r'\[\w+\]'), 'has no group (?P<kind>'),
    (Tagging(heading=r'#+ .*'), 'has no group (?P<heading>'),
])
def test_a_syntax_that_cannot_be_used_is_refused(tagging, says):
    with pytest.raises(TaggingError, match=None) as e:
        compiled(tagging)
    assert says in str(e.value)


def test_the_same_text_gives_the_same_items():
    text = '## A [x]\n1\n## B [y]\n2\n'
    assert items(message(text), BRACKETS) == items(message(text), BRACKETS)


def test_a_part_with_more_items_than_the_most_is_refused():
    assert len(items(message('## a\n' * MOST))) == MOST
    with pytest.raises(ItemsError) as e:
        items(message('## filler\n' * MOST + '## Train [booking]\nno place\n'), BRACKETS)
    assert 'more than %d items' % MOST in str(e.value)
    with pytest.raises(ItemsError):                  # the text before the first heading is an item too
        items(message('opening words\n' + '## a\n' * MOST))
    assert len(items(message('\n' + '## a\n' * MOST))) == MOST      # blank text before it is none


def test_a_closing_run_of_hashes_goes_only_after_a_space():
    found = items(message('## Learn C#\ntext\n## Notes ##\nmore\n'))
    assert [i.heading for i in found] == ['Learn C#', 'Notes']


def test_a_backtick_line_with_a_backtick_in_its_words_opens_no_fence():
    found = items(message('```x``` is the command\n## Train [booking]\nDate: 3 May\n'), BRACKETS)
    assert [(i.heading, i.kind) for i in found] == [('', ''), ('Train', 'booking')]


def test_a_form_feed_or_a_line_separator_starts_no_heading():
    text = 'Hello\x0c## not a heading\u2028## nor this\n## Next\nmore\n'
    found = items(message(text))
    assert [i.heading for i in found] == ['', 'Next']
    assert ''.join(i.text for i in found) == text


def test_a_heading_may_start_after_up_to_three_spaces():
    found = items(message('   ## Hotel [booking]\nPlace: Kandy\n    ## code, not a heading\n'), BRACKETS)
    assert [(i.heading, i.kind) for i in found] == [('Hotel', 'booking')]


def test_a_long_run_of_spaces_in_a_heading_is_read_at_once():
    import time
    t = time.perf_counter()
    found = items(message('## a' + ' ' * 50_000 + 'b ##\n'))
    assert time.perf_counter() - t < 1.0 and found[0].heading == 'a' + ' ' * 50_000 + 'b'
