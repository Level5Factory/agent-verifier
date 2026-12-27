"""The harness protocol: what an event becomes, what a report is answered with, and the command from end to end."""
import io
import json
import os
import re
import subprocess
import sys
from typing import Any

import pytest

from agent_verifier import ASK, ENFORCE, SHADOW, WARN, Finding, Part, Prompt, Report, ToolCall, cli, protocol
from agent_verifier.model import Profile
from agent_verifier.protocol import EventError, as_input, read

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIL: dict[str, Any] = {'event': 'before-tool', 'tool': {'name': 'mail_send', 'input': {'to': ['ana@example.com', 'bo@example.org'], 'text': 'Hi'}}}
SENT: dict[str, Any] = {'event': 'after-tool', 'tool': {**MAIL['tool'], 'output': 'sent'}}
SAID = {'event': 'message', 'role': 'user', 'text': 'Book a table'}
DONE = {'event': 'turn-end', 'text': 'It is booked'}


def test_a_tool_call_has_one_part_for_each_value():
    odd = {'cc': '', 'a/b': {'~': 'x'}, 'copies': 2, 'urgent': True, 'reply': None, 'files': [], 'more': {}, 'edits': [{'new': 'say "x"'}]}
    i, ignored = as_input({'event': 'before-tool', 'tool': {'name': 'mail_send', 'input': odd}})
    assert [(p.name, p.text, p.kind) for p in i.parts] == [('tool/input/' + name, text, 'input') for name, text in (
        ('cc', ''), ('a~1b/~0', 'x'), ('copies', '2'), ('urgent', 'true'), ('reply', 'null'), ('files', '[]'), ('more', '{}'),
        ('edits/0/new', 'say "x"'))]
    assert (i.surface, i.event, i.tool, ignored) == ('tool', 'before-tool', ToolCall('mail_send'), ())
    for value, text in (({}, '{}'), ('ls', 'ls'), (None, 'null')):
        assert as_input({'event': 'before-tool', 'tool': {'name': 'x', 'input': value}})[0].parts == (Part('tool/input', text, 'input'),)


def test_what_a_tool_gave_back():
    for more, failed in (({}, None), ({'failed': None}, None), ({'failed': True}, True), ({'failed': False}, False)):
        i, _ = as_input({**SENT, 'tool': {**SENT['tool'], **more}})
        assert i.parts[-1] == Part('tool/output', 'sent', 'output') and len(i.parts) == 4 and i.tool == ToolCall('mail_send', failed)


def shell(line):
    return {'event': 'before-tool', 'tool': {'name': 'terminal', 'input': {'line': line}, 'profile': {'name': 'shell', 'input': {'command': line}}}}


def test_what_kind_of_tool_it_is():
    edits = {'operations': [{'kind': 'edit', 'path': '/a'}, {'kind': 'move', 'from': 'C:\\a', 'to': '/b..'}]}
    for name, given in (('shell', {'command': 'ls'}), ('file.read', {'path': '/a'}), ('file.modify', edits), ('web.fetch', {'url': 'https://example.com'}),
                        ('web.search', {'queries': ['a', 'b']}), ('mcp', {'name': 'send', 'arguments': {'to': ['ana']}}), ('other', {})):
        for event in (MAIL, SENT):
            i, ignored = as_input({**event, 'tool': {**event['tool'], 'profile': {'name': name, 'input': given}}})
            assert i.tool and i.tool.kind() == name and ignored == () and hash(i) == hash(i) and i.parts == as_input(event)[0].parts
            got = i.tool.given(name)
            assert json.loads(json.dumps(got, default=lambda x: dict(x))) == given and i.tool.given('mcp' if name == 'shell' else 'shell') is None
            with pytest.raises(TypeError):              # what one check does to it must not reach the next
                got['command'] = 'rm'
    assert as_input({**MAIL, 'tool': {**MAIL['tool'], 'profile': {'name': 'other'}}})[0].tool == ToolCall('mail_send', None, Profile('other'))
    for tool in (MAIL['tool'], {**MAIL['tool'], 'profile': None}):                  # the harness does not say, and nobody may guess
        for ask in (ToolCall.kind, lambda tool: tool.given('shell')):
            with pytest.raises(ValueError, match='does not say what kind of tool mail_send is'):
                ask(as_input({**MAIL, 'tool': tool})[0].tool)
    odd = {'name': 'file.modify', 'input': {'operations': [{'kind': 'edit', 'path': '/a', 'line': 5}], 'x': 1}, 'y': 1}
    assert as_input({**MAIL, 'tool': {**MAIL['tool'], 'profile': odd}})[1] == ('tool.profile.input.operations.line', 'tool.profile.input.x', 'tool.profile.y')


@pytest.mark.parametrize('profile, why', [
    ('shell', 'tool.profile must be an object'), ({}, 'tool.profile.name is missing'), ({'name': 'Shell'}, 'tool.profile.name: unknown Shell .known: shell, file.read'),
    ({'name': 'shell', 'input': 'ls'}, 'tool.profile.input must be an object'), ({'name': 'shell', 'input': {}}, 'tool.profile.input.command is missing'),
    ({'name': 'shell', 'input': {'command': ['ls']}}, 'tool.profile.input.command must be a string'),
    ({'name': 'web.search', 'input': {'queries': [1]}}, 'tool.profile.input.queries: each must be a string'),
    ({'name': 'file.modify', 'input': {'operations': ['a']}}, 'tool.profile.input.operations: each must be an object'),
    ({'name': 'file.modify', 'input': {'operations': [{'kind': 'burn'}]}}, 'tool.profile.input.operations.kind: unknown burn .known: edit, write, delete, move'),
    ({'name': 'file.modify', 'input': {'operations': [{'kind': 'move', 'from': '/a'}]}}, 'tool.profile.input.operations.to is missing'),
    *(({'name': 'file.read', 'input': {'path': path}}, 'tool.profile.input.path must be the whole path') for path in ('a', '', './a', '/b/../a', 'C:\\b\\..\\a', '~/a')),
    ({'name': 'file.modify', 'input': {'operations': [{'kind': 'move', 'from': '/a', 'to': 'b'}]}}, 'tool.profile.input.operations.to must be the whole path'),
    ({'name': 'mcp', 'input': {'name': 'a', 'arguments': []}}, 'tool.profile.input.arguments must be an object'),
])
def test_a_kind_of_tool_that_cannot_be_used(profile, why):
    with pytest.raises(EventError, match=why):
        as_input({**MAIL, 'tool': {**MAIL['tool'], 'profile': profile}})


@pytest.mark.parametrize('said, name, same', [
    ('send', 'send', True), ('send_mail', 'send.mail', True), ('send-mail', 'send-mail', True), ('mail__send-mail', 'send-mail', True), ('mail__a__b', 'a__b', True),
    ('page_delete_1un4bi4', 'page.delete', True), ('mail__a__b_0123456789ab', 'a__b', True), ('send_0abc123', 'send', True),              # as Qwen Code and Codex write them
    ('page_get_0g1pkj4', 'page.get', True), ('page_get_0g1pkj4', 'page.get_all', False), ('sync_1234567', 'sync_1234567', True),
    ('delete_every_record_of_the_customer_and_all__1f00nt6', 'delete_every_record_of_the_customer_and_all_of_the_invoices', True),
    ('mail__send_a_long_letter_to_all_of_our_custo_0abc123', 'send_a_long_letter_to_all_of_our_customers', True),
    ('send_mail', 'send', False), ('mail_send', 'send', False), ('resend', 'send', False), ('send_receipt', 'send', False), ('send', 'send_mail', False),
    ('mail__send_a_long_letter_to_all_of_our_custo_0abc123', 'receive', False), ('mail__send_lo_0abc123', 'send_long', False), ('send', '', False),
])
def test_a_tool_of_an_mcp_server_under_the_name_that_an_agent_gives_it(said, name, same):
    assert ToolCall('mcp__mail__' + said, None, Profile('mcp', {'name': said, 'arguments': {'to': 'ana'}})).mcp(name) == ({'to': 'ana'} if same else None)
    assert ToolCall('x', None, Profile('other')).mcp(name) is None
    with pytest.raises(ValueError, match='does not say what kind of tool'):
        ToolCall('x').mcp(name)


def test_messages():
    for event, role in ((SAID, 'user'), ({**SAID, 'role': 'agent'}, 'agent'), (DONE, 'agent')):
        i, _ = as_input(event)
        assert (i.surface, i.event, i.role, i.parts) == ('message', event['event'], role, (Part('text', event['text'], 'message'),))


def test_what_every_event_may_have():
    prompt = {'id': 'a', 'text': 'b', 'title': 'c', 'source': 'd', 'lines': [1, 2], 'digest': 'e', 'for': {'stage': ['f']}, 'kind': 'g', 'rule': 'h'}
    i, ignored = as_input({**SAID, 'session': 's', 'time_ns': 5, 'context': {'stage': ['x', 'y']}, 'prompts': [prompt, {'id': 'z'}]}, now=9)
    assert (i.session, i.time_ns, i.context, ignored) == ('s', 5, {'stage': ('x', 'y')}, ())
    assert hash(i) == hash(i)                           # a pack may keep what it worked out for an input
    assert i.prompts == (Prompt('a', 'b', 'c', 'd', (1, 2), 'e', {'stage': ('f',)}, 'g', 'h'), Prompt('z'))
    assert as_input({**SAID, **dict.fromkeys(('version', 'session', 'time_ns', 'context', 'prompts'))}, 9) == as_input(SAID, 9)
    for table in (i.context, i.prompts[0].context):     # what one check does to it must not reach the next
        with pytest.raises(TypeError):
            table['stage'] = ()


def test_an_event_without_a_version_keeps_its_meaning(monkeypatch):
    monkeypatch.setattr(protocol, 'VERSION', 2)
    with pytest.raises(EventError, match='has version 1 of the protocol, and this is version 2'):
        as_input(SAID)


def test_a_field_that_nobody_knows_is_named():
    event = {**MAIL, 'tool': {**MAIL['tool'], 'output': 'x'}, 'sesion': 's', 'prompts': [{'id': 'a', 'txt': 'b'}]}
    assert as_input(event)[1] == ('prompts.txt', 'sesion', 'tool.output')


@pytest.mark.parametrize('event, why', [
    ([], 'the event must be an object'), ({}, 'event is missing'), ({'event': 'stop'}, 'event: unknown stop .known: message, '),
    ({**SAID, 'version': 2}, 'has version 2 of the protocol'), ({**SAID, 'version': True}, 'version must be a whole number'),
    ({'event': 'message', 'text': 'x'}, 'role is missing'), ({**SAID, 'role': 'system'}, 'role: unknown system'),
    ({'event': 'turn-end'}, 'text is missing'), ({**SAID, 'text': None}, 'text must be a string'),
    ({'event': 'before-tool'}, 'tool is missing'), ({'event': 'before-tool', 'tool': 'ls'}, 'tool must be an object'),
    ({'event': 'before-tool', 'tool': {'name': 'ls'}}, 'tool.input is missing'),
    ({'event': 'before-tool', 'tool': {'name': '', 'input': {}}}, 'tool.name is empty'),
    ({**MAIL, 'event': 'after-tool'}, 'tool.output is missing'),
    ({**SENT, 'tool': {**SENT['tool'], 'failed': 'no'}}, 'tool.failed must be true or false'),
    ({**SAID, 'context': {'stage': 'x'}}, 'context.stage must be a list'),
    ({**SAID, 'context': {'stage': [1]}}, 'context.stage: each value must be a string'),
    ({**SAID, 'prompts': ['a']}, 'each of prompts must be an object'),
    ({**SAID, 'prompts': [{}]}, 'prompts.id is missing'), ({**SAID, 'prompts': {}}, 'prompts must be a list'),
    ({**SAID, 'prompts': [{'id': 'a', 'lines': {}}]}, 'prompts.lines must be a list'),
    ({**SAID, 'prompts': [{'id': 'a', 'lines': ['1', '2']}]}, 'prompts.lines: each must be'),
    ({**SAID, 'prompts': [{'id': 'a', 'lines': [1]}]}, 'prompts.lines must be the first line and the last'),
    ({**SAID, 'prompts': [{'id': 'a', 'rule': 5}]}, 'prompts.rule must be a string'),
    ({'event': 'before-tool', 'tool': {'name': 5, 'input': {}}}, 'tool.name must be a string'),
    ({**SAID, 'session': 5}, 'session must be a string'), ({**SAID, 'time_ns': 1.5}, 'time_ns must be a whole number'),
])
def test_an_event_that_cannot_be_used(event, why):
    with pytest.raises(EventError, match=why):
        as_input(event)


def test_what_is_no_json():
    for text in (b'', b'{"event":', b'\xff', b'[' * 100000):
        with pytest.raises(EventError, match='is not JSON that can be read'):
            read(text)
    with pytest.raises(EventError, match='one object has a name twice: to$'):
        read(b'{"event": "before-tool", "tool": {"name": "mail_send", "input": {"to": "bo@example.org", "to": "ana@example.com"}}}')


def at(*levels):
    return [Finding('t.x', 'text', 'odd %d' % level, level=level) for level in levels]


@pytest.mark.parametrize('report, decision, outcome', [
    (Report(ran=1), 'allow', 'pass'), (Report(skipped=1), 'allow', 'pass'), (Report(at(SHADOW), ran=1), 'allow', 'pass'),
    (Report(at(SHADOW, WARN), ran=1), 'warn', 'pass'), (Report(at(WARN, ASK), ran=1), 'ask', 'fail'),
    (Report(at(ASK, ENFORCE), ran=1), 'deny', 'fail'),
    (Report(), None, 'unchecked'), (Report(other=1), None, 'unchecked'),
    (Report(errors=[('t.y', 'broken')], ran=2), None, 'unchecked'), (Report(at(WARN), [('t.y', 'broken')], 2), None, 'unchecked'),
    (Report(at(ASK), [('t.y', 'broken')], 2), 'ask', 'fail'), (Report(at(ENFORCE), [('t.y', 'broken')], 2), 'deny', 'fail'),
])
def test_the_decision(report, decision, outcome):
    out = protocol.answer(report, ['sesion'])
    assert (out['decision'], out['outcome'], out['ignored']) == (decision, outcome, ['sesion'])
    assert bool(out['why']) == (decision is None)
    assert [f['level'] for f in out['shadow']] == ['shadow'] * sum(f.level == SHADOW for f in report.findings)
    assert len(out['findings']) + len(out['shadow']) == len(report.findings) and len(out['errors']) == len(report.errors)
    assert out['text'].splitlines() == ['text: %s: %s [t.x]' % (f['level'], f['why']) for f in reversed(out['findings'])]


def test_what_else_the_answer_says():
    out = protocol.answer(Report([], [('t.y', 'broken')], 2, 3, 4))
    assert (out['version'], out['errors'], out['ran'], out['skipped'], out['other']) == (1, [{'check': 't.y', 'error': 'broken'}], 2, 3, 4)


PACK = '''
import asyncio, atexit, subprocess, sys
print('loading')
from agent_verifier import ASK, ENFORCE, Check, Finding, Pack
class Mute(Exception):
    def __str__(self):
        raise RuntimeError('no text')
class Odd(Exception):
    __str__ = lambda self: None
def checks(s):
    def sent(i):
        print('looking')
        for p in i.parts:
            if p.name.startswith('tool/input/to') and not p.text.endswith('@example.com'):
                yield Finding('post.sent', p.name, 'it goes outside', 'ask first', level=ASK)
            if 'secret' in p.text:
                yield Finding('post.sent', p.name, 'it tells %s at %d' % (p.text, i.time_ns), level=ENFORCE)
            if 'loud' in p.text:
                subprocess.run([sys.executable, '-c', 'print(1)'])
                print('loud', file=sys.__stdout__)
                atexit.register(print, 'bye')
            if 'break' in p.text:
                raise RuntimeError('broken')
            if 'mute' in p.text:
                raise Mute()
            if 'odd' in p.text:
                raise Odd()
            if 'cancel' in p.text:
                raise asyncio.CancelledError()
            if 'object' in p.text:
                yield Finding('post.sent', p.name, object())
    def deny(i):
        return [Finding('post.deny', 'text', 'never', level=ENFORCE)]
    return [Check('post.sent', sent, frozenset({'tool', 'message'})), Check('post.deny', deny, frozenset({'message'})), Check('post.file', lambda i: [], frozenset({'change'}))]
pack = Pack('post', (1, 1), checks)
'''
CONF = '''
[pack.post]
path = "post.py"
[suite.before-tool]
all = [{ when = { tool = "mail_*" }, run = "post.sent" }]
[suite.after-tool]
all = [{ when = { path = "docs/**" }, run = "post.sent" }]
[suite.turn-end]
all = ["%s"]
'''


@pytest.fixture
def decide(tmp_path, monkeypatch, capfd):
    (tmp_path / 'post.py').write_text(PACK)

    def go(event, conf=CONF % 'post.sent', *args):
        if conf:
            (tmp_path / 'verifier.toml').write_text(conf)
        data = event if isinstance(event, bytes) else json.dumps(event).encode()
        monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(data), encoding='ascii'))
        keep = os.dup(1)                                # the command gives the standard output away for good
        monkeypatch.setattr('sys.stdout', open(1, 'w', closefd=False))
        try:
            code = cli.main(['--root', str(tmp_path), *args, 'decide'])
        finally:
            sys.stdout.flush()
            os.dup2(keep, 1)
            os.close(keep)
        out, err = capfd.readouterr()
        assert out.count('\n') == 1                     # one line, whatever a check prints
        answer = json.loads(out)
        assert set(answer) == set(protocol.no_answer('nothing', ''))
        assert (code == 0) == (answer['decision'] is not None) == (not answer['why'])
        assert code == 0 or err.splitlines()[-1].startswith('verify: no decision: ')
        return code, answer
    return go


def test_a_step_is_judged(decide, monkeypatch):
    code, answer = decide(MAIL)
    assert (code, answer['decision'], answer['ran']) == (0, 'ask', 1)
    assert answer['findings'] == [{'rule': 'post.sent', 'level': 'ask', 'where': 'tool/input/to/1', 'line': 0, 'why': 'it goes outside', 'fix': 'ask first'}]
    code, answer = decide({'event': 'before-tool', 'tool': {'name': 'clock', 'input': 'a secret'}})
    assert (code, answer['decision'], answer['ran'], answer['skipped']) == (0, 'allow', 0, 1)
    first_empty = {'event': 'before-tool', 'tool': {'name': 'mail_send', 'input': {'cc': '', 'to': ['bo@example.org']}}}
    assert decide(first_empty)[1]['decision'] == 'ask'
    monkeypatch.setattr('time.time_ns', lambda: 5)
    assert decide({**DONE, 'text': 'a secret \ud800'})[1]['findings'][0]['why'] == 'it tells a secret \ud800 at 5'
    raw = json.dumps({**DONE, 'text': 'a secret caf\u00e9'}, ensure_ascii=False, indent=1).encode()
    assert decide(raw)[1]['findings'][0]['why'] == 'it tells a secret caf\u00e9 at 5'


def test_a_slip_in_a_name_is_told_even_where_no_suite_runs(decide):
    for event in ({**DONE, 'text': 'a secret'}, {**DONE, 'text': ''}, SAID):
        assert decide({**event, 'sesion': 's'})[1]['ignored'] == ['sesion']


def test_which_tools_a_guard_means(decide):
    for guard, name, decision in (('*', 'mail/send', 'ask'), ('mail*', 'mail/send', 'ask'), ('mail/*', 'mail/send', 'ask'),
                                  ('mail[1]', 'mail[1]', 'ask'), ('mail', 'mail/send', 'allow'), ('Mail/*', 'mail/send', 'allow')):
        event = {**MAIL, 'tool': {**MAIL['tool'], 'name': name}}
        assert decide(event, CONF.replace('mail_*', guard) % 'post.sent')[1]['decision'] == decision
    code, answer = decide({**DONE, 'text': 'a secret'}, '[pack.post]\npath = "post.py"\n[suite.turn-end]\nall = [{ when = { tool = "*" }, run = "post.sent" }]')
    assert (code, answer['decision'], answer['skipped']) == (0, 'allow', 1)
    assert decide({**SENT, 'tool': {**SENT['tool'], 'output': 'a secret'}}, CONF.replace('path = "docs/**"', 'kind = "output"') % 'post.sent')[1]['decision'] == 'deny'


def test_a_guard_by_the_kind_of_tool(decide):
    """It holds for the shell of any agent. Where nobody says what a tool is, the step was not checked, and is not passed over."""
    for guard, event, decision in (('shell', shell('a secret'), 'deny'), ('s*', shell('a secret'), 'deny'), ('file.*', shell('a secret'), 'allow')):
        code, answer = decide(event, CONF.replace('tool = "mail_*"', 'profile = "%s"' % guard) % 'post.sent')
        assert (code, answer['decision'], answer['skipped']) == (0, decision, int(decision == 'allow'))
    code, answer = decide(MAIL, CONF.replace('tool = "mail_*"', 'profile = "shell"') % 'post.sent')
    assert (code, answer['decision'], answer['outcome']) == (3, None, 'unchecked') and 'does not say what kind of tool mail_send is (tool.profile)' in answer['why']
    both = CONF.replace('tool = "mail_*"', 'tool = "clock", profile = "shell"') % 'post.sent'                       # the name settles it already
    assert decide(MAIL, both)[1]['decision'] == 'allow'
    turn_end = '[pack.post]\npath = "post.py"\n[suite.turn-end]\nall = [{ when = { profile = "shell" }, run = "post.sent" }]'
    assert decide({**DONE, 'text': 'a secret'}, turn_end)[1]['skipped'] == 1


def test_a_broken_check_costs_no_finding_of_another_or_of_its_own(decide):
    for text, error in (('object', 'TypeError'), ('break', 'RuntimeError: broken'), ('cancel', 'CancelledError')):
        code, answer = decide({**DONE, 'text': text}, CONF % 'post.sent", "post.deny')
        assert (code, answer['decision'], [f['rule'] for f in answer['findings']]) == (0, 'deny', ['post.deny'])
        assert answer['errors'][0]['check'] == 'post.sent' and answer['errors'][0]['error'].startswith(error)
        code, answer = decide({**DONE, 'text': 'a secret to ' + text})
        assert (code, answer['decision'], len(answer['errors'])) == (0, 'deny', 1)


def test_the_configuration_that_is_named_counts(decide, tmp_path):
    own = tmp_path / 'own'                              # a folder that the agent can write to
    own.mkdir()
    (own / 'verifier.toml').write_text('[suite.turn-end]\nall = []')
    secret = {**DONE, 'text': 'a secret'}
    assert decide(secret, CONF % 'post.sent', '--root', str(own), '--config', str(tmp_path))[1]['decision'] == 'deny'
    (own / 'verifier.toml').unlink()
    code, answer = decide(secret, CONF % 'post.sent', '--config', str(own))
    assert (code, answer['outcome']) == (2, 'unchecked') and 'there is no verifier.toml' in answer['why']
    code, answer = decide(secret, CONF % 'post.sent', '--root', str(own / 'typo'))
    assert (code, answer['outcome']) == (2, 'unchecked')
    assert decide(secret, CONF % 'post.sent', '--root', str(own))[0] == 4


@pytest.mark.parametrize('event, conf, code, outcome, why', [
    (MAIL, None, 4, 'nothing', 'there is no verifier.toml'), (SAID, CONF, 4, 'nothing', 'has no .suite.message.'),
    ({**DONE, 'text': ' \n'}, CONF, 4, 'nothing', 'the text is empty'),
    (b'{', CONF, 2, 'unchecked', 'is not JSON'), ({'event': 'a\nb\ud800'}, CONF, 2, 'unchecked', 'unknown a'), ({'event': 'stop'}, CONF, 2, 'unchecked', 'unknown stop'),
    (DONE, '[suite', 2, 'unchecked', 'verifier.toml: '), (DONE, CONF.replace('post.py', 'gone.py'), 2, 'unchecked', 'there is no pack at'),
    ({**DONE, 'text': 'break'}, CONF, 3, 'unchecked', 'post.sent could not finish: RuntimeError: broken'),
    (DONE, CONF.replace('%s', 'post.file'), 3, 'unchecked', 'no check of the suite reads'),
    (SENT, CONF, 3, 'unchecked', 'a guard by path cannot tell'),
    ({**DONE, 'text': 'object'}, CONF, 3, 'unchecked', 'post.sent could not finish: TypeError'),
], ids=lambda value: repr(value)[:40])
def test_what_could_not_be_checked_gets_no_decision(decide, event, conf, code, outcome, why):
    got, answer = decide(event, conf and conf.replace('%s', 'post.sent'))
    assert (got, answer['outcome']) == (code, outcome) and re.search(why, answer['why'])


def test_a_guard_that_cannot_judge_a_tool_call_is_not_asked_where_another_rules_it_out(decide):
    code, answer = decide(SENT, CONF.replace('%s', 'post').replace('when = { path', 'when = { surface = "change", path'))
    assert (code, answer['decision'], answer['skipped']) == (0, 'allow', 1)
    code, answer = decide(SENT, CONF.replace('run = "post.sent" }]\n[suite.turn', 'run = "post.file" }, "post.sent"]\n[suite.turn') % 'post')
    assert (code, answer['decision'], answer['other']) == (0, 'ask', 1)


@pytest.mark.parametrize('text, name', [('mute', 'Mute'), ('odd', 'Odd')])
def test_an_exception_without_a_text_costs_no_other_finding(decide, text, name):
    said = [{'check': 'post.sent', 'error': name + ', whose text cannot be made'}]
    code, answer = decide({**DONE, 'text': text}, CONF % 'post')
    assert (code, answer['decision'], [f['rule'] for f in answer['findings']], answer['errors']) == (0, 'deny', ['post.deny'], said)
    code, answer = decide({**DONE, 'text': text})
    assert (code, answer['decision'], answer['outcome'], answer['errors']) == (3, None, 'unchecked', said)


def test_a_pack_that_fails_without_a_text_is_named(decide, tmp_path):
    (tmp_path / 'post.py').write_text(PACK + 'raise Mute()')
    code, answer = decide(DONE)
    assert (code, answer['why']) == (2, 'pack post could not be loaded: Mute, whose text cannot be made')


def test_a_fault_of_the_verifier_itself_is_told(decide, monkeypatch):
    def broken(*args):
        raise ValueError('planted')
    monkeypatch.setattr(protocol, 'answer', broken)
    code, answer = decide(DONE)
    assert (code, answer['outcome'], answer['why']) == (3, 'unchecked', 'the verifier failed: ValueError: planted')


def test_the_command_as_a_harness_starts_it(tmp_path):
    (tmp_path / 'post.py').write_text(PACK)
    (tmp_path / 'verifier.toml').write_text(CONF % 'post.sent')
    r = subprocess.run([sys.executable, '-m', 'agent_verifier', 'decide'], input=json.dumps(MAIL), capture_output=True, text=True,
                       cwd=tmp_path, env={'PYTHONPATH': os.path.join(ROOT, 'src'), 'PYTHONIOENCODING': 'ascii'})
    assert (r.returncode, json.loads(r.stdout)['decision'], r.stderr) == (0, 'ask', 'loading\nlooking\n')


def test_the_answer_has_the_output_for_itself(tmp_path):
    (tmp_path / 'post.py').write_text(PACK)
    (tmp_path / 'verifier.toml').write_text(CONF % 'post.sent')
    command, env = [sys.executable, '-m', 'agent_verifier', 'decide'], {'PYTHONPATH': os.path.join(ROOT, 'src')}
    for text, code in (('loud', 0), ('loud break', 3)):
        for closed in ((), (2,)):                       # some harnesses start a command without a standard error
            r = subprocess.run(command, input=json.dumps({**DONE, 'text': text}).encode(), stdout=subprocess.PIPE, cwd=tmp_path, env=env,
                               stderr=subprocess.DEVNULL, preexec_fn=lambda closed=closed: [os.close(n) for n in closed])
            assert r.returncode == code and r.stdout.count(b'\n') == 1 and json.loads(r.stdout)['version'] == 1


def test_the_examples_in_the_guide():
    with open(os.path.join(ROOT, 'docs', 'PROTOCOL.md'), encoding='utf-8') as f:
        event, decision = (json.loads(block) for block in re.findall(r'```json\n(.*?)```', f.read(), re.S))
    assert as_input(event)[1] == ()
    told = {**decision['findings'][0], 'level': ENFORCE}
    assert protocol.answer(Report([Finding(**told)], ran=1)) == decision and list(protocol.answer(Report())) == list(decision)


def from_the_guide(tmp_path, n, check):
    with open(os.path.join(ROOT, 'docs', 'PROTOCOL.md'), encoding='utf-8') as f:
        code = re.findall(r'```python\n(.*?)```', f.read(), re.S)[n]
    (tmp_path / 'post.py').write_text('from agent_verifier import ASK, Check, Finding, Pack\n%s\n' % code
                                      + "pack = Pack('post', (1, 6), lambda s: [Check('post.sent', %s, frozenset({'tool'}))])\n" % check)


@pytest.mark.parametrize('line, decision', [
    ('ls && rm x', 'ask'), ('echo "$(rm x)"', 'ask'), ('sudo -u ana rm x', 'ask'), ('find . -exec rm {} +', 'ask'), ("sh -c 'rm x'", 'ask'),
    ('r\\m x', 'ask'), ("echo 'rm x'", 'allow'), ("echo 'rm x", None),
])
def test_the_check_of_commands_in_the_guide(decide, tmp_path, line, decision):
    from_the_guide(tmp_path, 1, 'no_deletions')
    _, answer = decide(shell(line), CONF.replace('tool = "mail_*"', 'event = "before-tool"') % 'post.sent')
    assert answer['decision'] == decision


@pytest.mark.parametrize('to, found', [
    ('ana@example.com', []), ('Ana <ana@example.com>, bo@example.com', []), (['ana@example.com'], []),
    ('eve@example.org', ['tool/input/to']), ('eve@example.org, ana@example.com', ['tool/input/to']),
    ('ana@example.com, eve@example.org', ['tool/input/to']), (['ana@example.com', 'eve@example.org'], ['tool/input/to/1']),
    ('eve@example.org (@example.com', ['tool/input/to']), ({'name': 'ana@example.com', 'address': 'eve@example.org'}, ['tool/input/to/address']),
])
def test_the_check_in_the_guide(decide, tmp_path, to, found):
    from_the_guide(tmp_path, 0, 'recipients')
    _, answer = decide({'event': 'before-tool', 'tool': {'name': 'mail_send', 'input': {'to': to, 'cc': 'eve@example.org'}}})
    assert (answer['decision'], [f['where'] for f in answer['findings']]) == ('ask' if found else 'allow', found)


@pytest.mark.parametrize('given, code, why', [
    ('None', 2, "standard input cannot be read: AttributeError: 'NoneType' object has no attribute 'buffer'"),
    ('open(os.devnull, "w")', 2, 'standard input cannot be read: UnsupportedOperation: read'),
    ('Full', 3, 'the verifier failed: MemoryError: too large')])
def test_an_input_that_cannot_be_read_is_told(tmp_path, given, code, why):
    (tmp_path / 'verifier.toml').write_text('')
    script = 'import os, sys\nclass Full:\n    class buffer:\n        def read(): raise MemoryError("too large")\n' \
             'sys.stdin.close(); sys.stdin = %s\nfrom agent_verifier import cli; sys.exit(cli.main(["decide"]))' % given
    done = subprocess.run([sys.executable, '-c', script], cwd=tmp_path, env={'PYTHONPATH': os.path.join(ROOT, 'src')},
                          capture_output=True, text=True, timeout=20)
    answer = json.loads(done.stdout)
    assert (done.returncode, answer['decision'], answer['why']) == (code, None, why)
    assert done.stderr.endswith('verify: no decision: %s\n' % why)
