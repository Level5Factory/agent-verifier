"""The pack `my-pack`: say in one line what it protects.

  my-pack.placeholders   no text still holds a placeholder"""
from agent_verifier import WARN, Check, Finding, Fixture, Input, Pack, Part, ToolCall


def checks(settings):
    def placeholders(i):
        for part in i.parts:
            for line, text in enumerate(part.text.splitlines(), 1):
                for word in settings['words']:
                    if word in text:
                        yield Finding('my-pack.placeholders', part.name, 'the placeholder %s is still here' % word,
                                      'fill it in', line, state=True)

    return [Check('my-pack.placeholders', placeholders, frozenset({'change', 'message', 'tool'}), WARN)]


def _message(text):
    return Input('message', (Part('reply', text, 'message'),))


def _tool_call(text):
    return Input('tool', (Part('tool/input/text', text, 'input'),), tool=ToolCall('mail_send'))


FIXTURES = [
    Fixture('my-pack.placeholders', True, _message('Dear NAME,')),
    Fixture('my-pack.placeholders', False, _message('Dear Ana,')),
    Fixture('my-pack.placeholders', True, _tool_call('Dear NAME,')),
    Fixture('my-pack.placeholders', False, _tool_call('Dear Ana,')),
]

pack = Pack('my-pack', (1, 4), checks, {'words': ['NAME', 'DATE']}, FIXTURES)
