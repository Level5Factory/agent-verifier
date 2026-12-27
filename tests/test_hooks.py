"""The hooks for the programs that run an agent. Each hook below has the fields that the program sent when it was tried: Claude Code 2.1.358,
Codex 0.180.0, Gemini CLI 0.74.1, Qwen Code 0.32.0 and Grok Build 1.0.116. Those of the shared format are from its text, Agent Plugins 1.1."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from typing import Any

import pytest

from agent_verifier import ASK, ENFORCE, WARN, Finding, Report, protocol

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.join(ROOT, 'adapters', 'hooks')
SCRIPT = os.path.join(HOME, 'agent_verifier_hooks.py')
spec = importlib.util.spec_from_file_location('agent_verifier_hooks', SCRIPT)
assert spec and spec.loader
hooks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hooks)

BASE: dict[str, Any] = {'session_id': 's1', 'transcript_path': '/nowhere/s1.jsonl', 'cwd': '/work'}
RUN = {'tool_input': {'command': 'rm notes.txt', 'description': 'tidy up'}}
ENDED = {'stop_hook_active': False, 'last_assistant_message': 'All tidy.'}
SEEN: dict[str, dict[str, Any]] = {
    'claude-code': {
        'UserPromptSubmit': {'prompt_id': 'p1', 'prompt': 'Tidy up', 'source': 'user'},
        'PreToolUse': {'prompt_id': 'p1', 'tool_name': 'Bash', **RUN, 'tool_use_id': 't1'},
        'PreSkillShellCommand': {'prompt_id': 'p1', 'tool_name': 'Bash', **RUN, 'command_name': 'tidy', 'invoked_by': 'user'},
        'PostToolUse': {'prompt_id': 'p1', 'tool_name': 'Bash', **RUN, 'tool_response': {'stdout': 'done', 'stderr': '', 'interrupted': False}},
        'PostToolUseFailure': {'prompt_id': 'p1', 'tool_name': 'Bash', **RUN, 'error': 'Exit code 1', 'is_interrupt': False},
        'Stop': {'prompt_id': 'p1', **ENDED, 'background_tasks': []},
        'SubagentStop': {'prompt_id': 'p1', **ENDED, 'agent_id': 'a1', 'agent_type': 'helper'}},
    'codex': {
        'UserPromptSubmit': {'turn_id': 'p1', 'model': 'test', 'prompt': 'Tidy up'},
        'PreToolUse': {'turn_id': 'p1', 'model': 'test', 'tool_name': 'Bash', 'tool_input': {'command': 'rm notes.txt'}, 'tool_use_id': 'c0'},
        'PostToolUse': {'turn_id': 'p1', 'tool_name': 'Bash', 'tool_input': {'command': 'rm notes.txt'}, 'tool_response': 'done', 'tool_use_id': 'c0'},
        'Stop': {'turn_id': 'p1', **ENDED}, 'SubagentStop': {'turn_id': 'p1', **ENDED, 'agent_id': 'a1', 'agent_type': 'helper'}},
    'gemini-cli': {
        'BeforeAgent': {'prompt': 'Tidy up'}, 'BeforeTool': {'tool_name': 'run_shell_command', **RUN},
        'AfterTool': {'tool_name': 'run_shell_command', **RUN, 'tool_response': {'llmContent': 'done', 'returnDisplay': ''}},
        'AfterAgent': {'prompt': 'Tidy up', 'prompt_response': 'All tidy.', 'stop_hook_active': False}},
    'qwen-code': {
        'UserPromptSubmit': {'prompt_id': 'p1', 'prompt': 'Tidy up', 'submitted_prompt': 'Tidy up'},
        'PreToolUse': {'prompt_id': 'p1', 'tool_name': 'run_shell_command', **RUN, 'tool_use_id': 't1', 'tool_call_id': 'c0'},
        'PostToolUse': {'prompt_id': 'p1', 'tool_name': 'run_shell_command', **RUN, 'tool_response': {'llmContent': 'done', 'returnDisplay': ''}},
        'PostToolUseFailure': {'prompt_id': 'p1', 'tool_name': 'run_shell_command', **RUN, 'error': 'Exit code 1'},
        'Stop': {'prompt_id': 'p1', **ENDED, 'crons': []}, 'SubagentStop': {'prompt_id': 'p1', **ENDED, 'agent_id': 'a1', 'agent_type': 'helper'}},
    'grok-build': {                                     # it writes most names twice, and these only once
        'UserPromptSubmit': {'hookEventName': 'user_prompt_submit', 'promptId': 'p1', 'prompt': 'Tidy up'},
        'PreToolUse': {'toolName': 'run_terminal_command', 'tool_name': 'run_terminal_command', **RUN, 'toolInputTruncated': False},
        'PostToolUse': {'tool_name': 'run_terminal_command', **RUN, 'tool_response': {'output': [100, 111, 110, 101], 'output_for_prompt': 'exit: 0\ndone\n', 'output_file': '', 'exit_code': 0},
                        'toolInputTruncated': False, 'toolResultTruncated': False},
        'PostToolUseFailure': {'tool_name': 'run_terminal_command', **RUN, 'error': 'Exit code 1'},
        'Stop': {'reason': 'end_turn', 'stopHookActive': False, 'lastAssistantMessage': 'All tidy.'},
        'SubagentStop': {'reason': 'end_turn', 'agent_id': 'a1', 'subagentType': 'helper', 'lastAssistantMessage': 'All tidy.'}},
    'agent-plugin': {
        'UserPromptSubmit': {'prompt': 'Tidy up'},
        'PreToolUse': {'tool_use_id': 't1', 'tool_name': 'sh', **RUN, 'tool_profile': {'name': 'shell', 'input': {'command': 'rm notes.txt'}}},
        'PostToolUse': {'tool_use_id': 't1', 'tool_name': 'sh', **RUN, 'tool_result': 'done',
                        'tool_profile': {'name': 'shell', 'input': {'command': 'rm notes.txt'}, 'result': {'output': 'done', 'exit_code': 0}}}},
}
HOOKS = {agent: {name: hooks.read(json.dumps({**BASE, 'hook_event_name': name, **fields})) for name, fields in some.items()} for agent, some in SEEN.items()}
EACH = [(agent, name) for agent, some in HOOKS.items() for name in some]


def kinds(*want):
    return pytest.mark.parametrize('agent, name', [(a, n) for a, n in EACH if hooks.AGENTS[a].hooks[n] in want])


def event(agent, hook):
    return hooks.as_event(hooks.AGENTS[agent], hook)


def made(agent, name, *levels, errors=(), hold=False, **more):
    """The answer to a step with findings of these levels, and what is for the person alone."""
    report = Report([Finding('t.x', 'text', 'odd', 'mend the caf\u00e9', level=x) for x in levels], [('t.y', e) for e in errors], 1)
    return hooks.as_answer(hooks.AGENTS[agent], {**HOOKS[agent][name], **more}, protocol.answer(report), hold)


def said(name, **fields):
    return {'hookSpecificOutput': {'hookEventName': name, **fields}}


def told(agent, name, text):
    return {'additional_context': text} if agent == 'agent-plugin' else said(name, additionalContext=text)


def held(agent, name, decision, text):
    if agent in ('gemini-cli', 'agent-plugin'):
        return {'decision': decision, 'reason': text}
    return said(name, permissionDecision=decision, permissionDecisionReason=text)


ASKS = ('claude-code', 'qwen-code', 'grok-build')
WARNED, ASKED, DENIED = ('text: %s: odd [t.x]\n    fix: mend the caf\u00e9' % level for level in ('warn', 'ask', 'enforce'))
NOBODY, NOTE = 'a person must agree, and nobody can be asked from here:\n', 'not checked: t.y could not finish: broken'


def test_the_table_and_the_hooks_that_were_seen_fit():
    assert {a: set(x.hooks) for a, x in hooks.AGENTS.items()} == {a: set(some) for a, some in HOOKS.items()}


@pytest.mark.parametrize('agent, name', EACH)
def test_each_hook_is_an_event(agent, name):
    i, ignored = protocol.as_input(event(agent, HOOKS[agent][name]))
    kind, sub = hooks.AGENTS[agent].hooks[name], name == 'SubagentStop'
    assert (ignored, i.event, i.session) == ((), hooks.EVENTS[kind], 's1/a1' if sub else 's1')
    assert dict(i.context) == ({'agent_type': ('helper',)} if sub else {'source': ('user',)} if 'source' in HOOKS[agent][name] else {})
    if i.tool is None:
        assert [p.text for p in i.parts] == ['Tidy up' if kind == 'message' else 'All tidy.'] and i.role == ('user' if kind == 'message' else 'agent')
        return
    assert (i.tool.name, i.tool.given('shell')) == (HOOKS[agent][name]['tool_name'], {'command': 'rm notes.txt'})
    knows = 'PostToolUseFailure' in HOOKS[agent]
    assert i.tool.failed is {'failed': True, 'after': False if knows else None}.get(kind)
    assert ('done' in [p.text for p in i.parts if p.kind == 'output']) == (kind == 'after')


def test_the_end_of_a_turn_without_a_word():
    for more in ({}, {'last_assistant_message': None}):
        assert event('claude-code', {**BASE, 'hook_event_name': 'Stop', **more})['text'] == ''


def test_our_own_words_are_no_message():
    agent, message = 'gemini-cli', HOOKS['gemini-cli']['BeforeAgent']
    prompt = made(agent, 'AfterAgent', ENFORCE)[0]['reason']
    assert prompt.endswith(DENIED) and event(agent, {**message, 'prompt': prompt}) is None
    for other in ('in your last message:\n' + DENIED, prompt + ' And more', prompt.replace(' (', ' (0')):          # anybody can write that
        assert event(agent, {**message, 'prompt': other})['text'] == other
    assert event(agent, {**message, 'prompt': prompt, 'session_id': 's2'})['text'] == prompt
    assert event('codex', {**HOOKS['codex']['UserPromptSubmit'], 'prompt': prompt})['text'] == prompt               # there they do not come back


def test_gemini_cli_does_not_say_that_a_round_was_given_if_the_agent_used_a_tool(tmp_path):
    agent, log = 'gemini-cli', tmp_path / 's1.jsonl'
    end = {**HOOKS[agent]['AfterAgent'], 'prompt_response': 'All tidy.Better.', 'transcript_path': str(log)}
    ours, tool = made(agent, 'AfterAgent', ENFORCE)[0]['reason'], line(type='user', content=[{'functionResponse': {'id': 'c1'}}])

    def round_of(*lines, **more):
        log.write_text(''.join(lines))
        got = hooks._round(hooks.AGENTS[agent], {**end, **more})
        return got['stop_hook_active'], event(agent, got)['text']
    begin = line(type='user', content=[{'text': 'Tidy up'}]) + line(type='gemini', content='All tidy.')
    better = line(type='gemini', content='') + tool + line(type='gemini', content='Better.') + line(**{'$set': {}})
    assert round_of(begin, better) == (False, 'All tidy.Better.')                       # in the first round all is new
    given = line(type='user', content=[{'text': ours}])
    assert round_of(begin, given, better) == round_of(begin, given, better, stop_hook_active=True) == (True, 'Better.')
    assert round_of(begin, given, line(type='gemini', content='older')) == (True, 'All tidy.Better.')               # when in doubt, it checks all
    for other in ('And now?', ours.replace('(', '(0')):                                 # the person has written again since, or somebody else wrote it
        assert round_of(begin, given, line(type='user', content=[{'text': other}]), better) == (False, 'All tidy.Better.')
    for bad in ('7', '{', line(type='user', content=7)):                                # one more round could then be one without end
        assert round_of(bad) == (True, 'All tidy.Better.')
    log.unlink()
    assert hooks._round(hooks.AGENTS[agent], end)['stop_hook_active'] is True


def test_the_end_of_a_program_is_not_the_end_of_a_turn():
    assert event('grok-build', {**HOOKS['grok-build']['Stop'], 'reason': 'shutdown'}) is None


def test_a_step_that_was_cut_cannot_be_checked():
    after, cut = HOOKS['grok-build']['PostToolUse'], '\u2026 [+7239 chars]'
    for name, more in (('PreToolUse', {'tool_input_truncated': True}), ('PostToolUse', {'tool_result_truncated': True}), ('Stop', {'last_assistant_message': 'x' * 32_768 + cut})):
        with pytest.raises(ValueError, match='too long'):
            event('grok-build', {**HOOKS['grok-build'][name], **more})
    assert event('grok-build', {**HOOKS['grok-build']['Stop'], 'last_assistant_message': cut})['text'] == cut       # somebody writes about it
    whole = event('grok-build', {**after, 'tool_result_truncated': True, 'tool_response': 'all of it'})             # just what the agent reads
    assert whole['tool']['output'] == 'all of it' and 'failed' not in whole['tool']


def test_a_tool_that_failed_in_grok_build():
    def failed(output):
        return event('grok-build', {**HOOKS['grok-build']['PostToolUse'], 'tool_response': output})['tool'].get('failed')
    assert [failed({'exit_code': code, 'signal': None, 'timed_out': False}) for code in (0, 1, 127)] == [False, True, True]
    assert failed({'exit_code': 0, 'signal': 'TERM'}) is failed({'exit_code': 0, 'timed_out': True}) is True
    assert failed({'FileNotFound': 'x'}) is failed('text') is None                      # it does not say


def test_what_gemini_cli_says_of_a_tool_that_failed():
    hook = {**HOOKS['gemini-cli']['AfterTool'], 'tool_response': {'llmContent': 'no', 'error': {'message': 'no'}}}
    assert event('gemini-cli', hook)['tool']['failed'] is True


PATCH = '*** Begin Patch\n*** Update File: a b.md\n*** Move to: docs/a.md\n@@\n-x\n+*** Add File: no\n*** Add File: /new.md\n+x\n*** Delete File: old.md\r\n*** End Patch'


@pytest.mark.parametrize('agent, tool, given, profile', [
    ('claude-code', 'PowerShell', {'command': 'ls'}, ('shell', {'command': 'ls'})), ('claude-code', 'Monitor', {'ws': {'url': 'x'}}, None),
    ('claude-code', 'Read', {'file_path': '/a/b'}, ('file.read', {'path': '/a/b'})), ('gemini-cli', 'read_file', {'file_path': 'b'}, ('file.read', {'path': '/work/b'})),
    ('claude-code', 'Write', {'file_path': '/a', 'content': 'x'}, ('file.modify', {'operations': ({'kind': 'write', 'path': '/a'},)})),
    ('gemini-cli', 'replace', {'file_path': 'a', 'old_string': ''}, ('file.modify', {'operations': ({'kind': 'edit', 'path': '/work/a'},)})),
    ('qwen-code', 'notebook_edit', {'notebook_path': '/a'}, ('file.modify', {'operations': ({'kind': 'edit', 'path': '/a'},)})),
    ('claude-code', 'WebFetch', {'url': 'https://example.com', 'prompt': 'x'}, ('web.fetch', {'url': 'https://example.com'})),
    ('gemini-cli', 'web_fetch', {'prompt': 'read https://example.com'}, ('web.fetch', {'url': 'https://example.com'})),
    ('gemini-cli', 'web_fetch', {'prompt': 'compare https://example.com with https://example.org'}, ('web.fetch', None)), ('gemini-cli', 'web_fetch', {'prompt': 'x'}, ('web.fetch', None)), ('gemini-cli', 'google_web_search', {'query': 'x'}, ('web.search', {'queries': ('x',)})),
    ('codex', 'mcp__mail__send__now', {'to': 'x'}, ('mcp', {'name': 'send__now', 'arguments': {'to': 'x'}})), ('codex', 'mcp__mail__list', None, ('mcp', {'name': 'list', 'arguments': {}})),
    ('gemini-cli', 'mcp_mail_send', {'to': 'x'}, None), ('qwen-code', 'agent', {'prompt': 'x'}, ('other', {})), ('codex', 'spawn_agent', {'message': 'x'}, ('other', {})),
    ('codex', 'collaborationspawn_agent', {'message': 'x'}, ('other', {})),
    ('codex', 'webrun', {'search_query': [{'q': 'x'}, {'q': 'y', 'recency': 1}], 'open': None, 'response_length': 'short'}, ('web.search', {'queries': ('x', 'y')})),
    ('codex', 'webrun', {'open': [{'ref_id': 'https://example.com'}]}, ('web.fetch', {'url': 'https://example.com'})), ('codex', 'webrun', {'open': [{'ref_id': 'turn0search1'}]}, ('web.fetch', None)),
    ('codex', 'webrun', {'open': [{'ref_id': 'https://example.com'}], 'search_query': [{'q': 'x'}]}, None), ('codex', 'webrun', {'find': [{'pattern': 'x'}]}, ('web.fetch', None)), ('codex', 'webrun', {'open': None}, None),
    ('codex', 'webrun', {'image_query': [{'q': 'x'}], 'search_query': [{'q': 'y'}]}, ('web.search', {'queries': ('x', 'y')})), ('codex', 'list_agent_models', {}, ('other', {})),
    ('claude-code', 'Read', {'file_path': '/a/../b//./c/'}, ('file.read', {'path': '/b/c'})), ('claude-code', 'Read', {'file_path': '//b'}, ('file.read', {'path': '/b'})),
    ('grok-build', 'read_file', {'target_file': '../b'}, ('file.read', {'path': '/b'})), ('grok-build', 'mail__send', {'to': 'x'}, ('mcp', {'name': 'send', 'arguments': {'to': 'x'}})),
    ('grok-build', 'mail__send', {'tool_name': 'mail__send', 'tool_input': {'to': 'x'}}, ('mcp', {'name': 'send', 'arguments': {'to': 'x'}})),
    ('grok-build', 'mail__send', {'tool_name': 'other', 'tool_input': {}}, ('mcp', {'name': 'send', 'arguments': {'tool_name': 'other', 'tool_input': {}}})),
    ('grok-build', 'wait_commands_or_subagents', {'task_ids': ['x']}, ('other', {})),
    ('agent-plugin', 'read_file', {'file_path': '/b'}, ('file.read', {'path': '/b'})), ('agent-plugin', 'read_file', {'target_file': '/b'}, None),
    ('codex', 'apply_patch', {'command': 'no patch'}, None), ('claude-code', 'Brew', {'cups': 2}, None), ('claude-code', 'Bash', {'cmd': 'ls'}, None), ('claude-code', 'Bash', 'ls', None),
    ('agent-plugin', 'x', {}, None), ('agent-plugin', 'run_shell_command', {'command': 'ls'}, ('shell', {'command': 'ls'})),
    ('agent-plugin', 'mcp__mail__send', {'to': 'x'}, ('mcp', {'name': 'send', 'arguments': {'to': 'x'}})),
    ('codex', 'apply_patch', {'command': PATCH}, ('file.modify', {'operations': (
        {'kind': 'edit', 'path': '/work/a b.md'}, {'kind': 'move', 'from': '/work/a b.md', 'to': '/work/docs/a.md'}, {'kind': 'write', 'path': '/new.md'},
        {'kind': 'delete', 'path': '/work/old.md'})})),
])
def test_what_kind_of_tool_it_is(agent, tool, given, profile):
    name = 'BeforeTool' if agent == 'gemini-cli' else 'PreToolUse'
    i, ignored = protocol.as_input(event(agent, hooks.read(json.dumps({**BASE, 'hook_event_name': name, 'tool_name': tool, 'tool_input': given}))))
    assert (i.tool.profile and (i.tool.profile.name, i.tool.profile.given)) == profile and ignored == ()


def test_a_patch_is_read_as_codex_reads_it():
    for text, does in (
            ('  *** Add File: a \n+x\n\t*** Update File: b\t\n@@\n *** Delete File: c\n-x\n', [('write', 'a'), ('edit', 'b')]),
            ('*** Update File: a\n@@\n x\n*** Delete File: b\n *** Add File: c\n+x', [('edit', 'a'), ('delete', 'b'), ('write', 'c')]),
            ('\u2003*** Add File: a\u00a0\n+*** Delete File: b\n*** Delete File: c\x1c', [('write', 'a'), ('delete', 'c\x1c')]), ('*** Update File: a\n*** Move to: b \n *** Delete File: c', [('edit', 'a'), ('move', 'b')])):
        assert [(x['kind'], x.get('path') or x.get('to')) for x in hooks.patched(text)] == does


def test_which_file_grok_build_takes(monkeypatch):
    """As the program did it with these paths, and with thirty others that it takes as they are."""
    monkeypatch.setenv('HOME', '/house')

    def path(text, tool='read_file', field='target_file', **more):
        given = event('grok-build', {**HOOKS['grok-build']['PreToolUse'], 'tool_name': tool, 'tool_input': {field: text}, **more})['tool']['profile']['input']
        return given.get('path') or given['operations'][0]['path']
    for text in ('~/a', ' ~/a\n', '"~/a"', "' ~/a '", '~//a', '~/b/../a', '\u2003~/a\u00a0'):
        assert path(text) == path(text, 'write', 'file_path') == path(text, 'search_replace', 'file_path') == '/house/a'
    for text in (' b', "'b'", 'b"', '\'"b"\'', "''b''"):
        assert path(text) == '/work/b'
    assert [path(x) for x in ('~', './~/a', '~user/a', '\x1cb', "\" 'b' \"", '`b`')] == [
        '/house', '/work/~/a', '/work/~user/a', '/work/\x1cb', "/work/'b'", '/work/`b`']
    assert path('file:///house/a', resolved_path='/house/a') == '/house/a'     # which it tells where another program runs the tools


def test_which_file_gemini_cli_takes(tmp_path):
    def path(tool, text, **more):
        hook = {**HOOKS['gemini-cli']['BeforeTool'], 'cwd': str(tmp_path), 'tool_name': tool, 'tool_input': {'file_path': text, **more}}
        given = (event('gemini-cli', hook)['tool']['profile'] or {}).get('input')
        return given and given.get('path', given.get('operations', [{}])[0].get('path')).removeprefix(str(tmp_path) + '/')
    (tmp_path / 'a').write_text('')
    assert [path('read_file', x) for x in ('a', '@a', '@/a', '@docs/a', '@')] == ['a', 'a', 'a', 'docs/a', '@']
    assert [path('write_file', x) for x in ('b', '@b')] == ['b', 'b']
    assert [path('replace', x, old_string='x') for x in ('a', '@a', 'b')] == ['a', 'a', None]                  # it looks for b in all folders
    assert path('replace', 'b', old_string='') == 'b'                                   # which it makes
    (tmp_path / '@docs').mkdir()
    (tmp_path / '@a').write_text('')
    assert [path('read_file', x) for x in ('@a', '@docs/a')] == ['@a', '@docs/a']
    (tmp_path / '@').mkdir()
    assert [path('write_file', x) for x in ('@/b', '@\\b', '@', 'b\0')] == ['b', 'b', '@', 'b']
    assert path('write_file', '@/../b') == str(tmp_path.parent / 'b')
    (tmp_path / 'b').write_text('')
    assert path('write_file', '@/../b') == 'b'
    (tmp_path / '@' / 'b').write_text('')
    assert path('write_file', '@/b') == '@/b'
    assert [path('write_file', x) for x in ('%62', 'c%2Fd', 'x/%2E%2E/b', '%zz%62', '%ff', '100%', 'caf%C3%A9')] == ['b', 'c/d', 'b', '%zz%62', '%ff', '100%', 'caf\u00e9']
    (tmp_path / '%62').write_text('')
    assert path('replace', '%2562', old_string='x') is None                             # which it reads twice there


def test_the_tools_of_servers_and_plugins():
    of_server = {**HOOKS['claude-code']['PreToolUse'], 'tool_name': 'mcp__my__mail__send', 'tool_input': {}}
    assert event('claude-code', {**of_server, 'mcp_server': {'name': 'my__mail'}})['tool']['profile']['input']['name'] == 'send'
    assert event('claude-code', of_server)['tool']['profile']['input']['name'] == 'mail__send'
    hook = {**HOOKS['gemini-cli']['BeforeTool'], 'tool_name': 'mcp_mail_send', 'tool_input': {'to': 'x'}, 'mcp_context': {'server_name': 'mail', 'tool_name': 'send'}}
    assert event('gemini-cli', hook)['tool']['profile'] == {'name': 'mcp', 'input': {'name': 'send', 'arguments': {'to': 'x'}}}
    plugin = {**HOOKS['agent-plugin']['PreToolUse'], 'tool_profile': {'name': 'file.modify', 'input': {'operations': [{'kind': 'move', 'from': 'a', 'to': '../b'}]}}}
    assert event('agent-plugin', plugin)['tool']['profile'] == {'name': 'file.modify', 'input': {'operations': [{'kind': 'move', 'from': '/work/a', 'to': '/b'}]}}
    later = {**HOOKS['agent-plugin']['PreToolUse'], 'tool_profile': {'name': 'mail.send', 'input': {}}}
    assert event('agent-plugin', later)['tool']['profile'] is None                      # a kind of a later version, which no rule here can mean


def test_a_long_output_is_read_where_it_was_saved(tmp_path):
    path = tmp_path / 'b1.txt'
    path.write_bytes(b'caf\xc3\xa9 \xff\n' + b'x' * 50_000 + b' the end')
    more = {'tool_response': {'stdout': 'caf\u00e9', 'stderr': 'odd', 'persistedOutputPath': str(path), 'persistedOutputSize': 50_016}}
    got = event('claude-code', {**HOOKS['claude-code']['PostToolUse'], **more})['tool']['output']
    assert (got['stdout'], got['stderr']) == ('caf\u00e9 \ufffd\n' + 'x' * 50_000 + ' the end', 'odd')
    assert event('codex', {**HOOKS['codex']['PostToolUse'], **more})['tool']['output'] == more['tool_response']       # there a tool itself says so
    output = {'output': [99], 'output_file': str(path)}
    assert event('grok-build', {**HOOKS['grok-build']['PostToolUse'], 'tool_response': output})['tool']['output']['output'] == got['stdout']
    path.unlink()
    with pytest.raises(OSError):                                                        # then nobody can say that it was checked
        event('claude-code', {**HOOKS['claude-code']['PostToolUse'], **more})


@pytest.mark.parametrize('agent, name', EACH)
def test_with_nothing_to_say_it_says_nothing(agent, name):
    assert made(agent, name) == made(agent, name, hold=True) == ({}, '')
    assert hooks.as_answer(hooks.AGENTS[agent], HOOKS[agent][name], protocol.no_answer('nothing', 'there is no suite'), True) == ({}, '')


@kinds('before', 'command')
def test_before_a_tool(agent, name):
    asks, hears = name == 'PreToolUse' and agent in ASKS, name == 'PreToolUse' and agent != 'agent-plugin'
    assert made(agent, name, WARN) == ((told(agent, name, WARNED), '') if hears else ({}, WARNED))
    assert made(agent, name, ASK) == (held(agent, name, 'ask' if asks else 'deny', ('a person must agree:\n' if asks else NOBODY) + ASKED), '')
    assert made(agent, name, ENFORCE) == (held(agent, name, 'deny', 'denied by a check:\n' + DENIED), '')


def test_where_a_program_agrees_by_itself_nobody_is_asked():
    for agent, mode, decision in (('grok-build', 'bypassPermissions', 'deny'), ('grok-build', 'default', 'ask'), ('claude-code', 'bypassPermissions', 'ask')):
        assert made(agent, 'PreToolUse', ASK, permission_mode=mode)[0]['hookSpecificOutput']['permissionDecision'] == decision


@kinds('message')
def test_a_message(agent, name):
    word = 'deny' if agent in ('gemini-cli', 'agent-plugin') else 'block'
    assert made(agent, name, WARN) == ((told(agent, name, WARNED), '') if agent != 'grok-build' else ({}, WARNED))
    assert [made(agent, name, x) for x in (ASK, ENFORCE)] == [({'decision': word, 'reason': x}, '') for x in (ASKED, DENIED)]


@kinds('after', 'failed')
def test_after_a_tool(agent, name):
    assert [made(agent, name, x) for x in (WARN, ASK, ENFORCE)] == [(told(agent, name, x), '') for x in (WARNED, ASKED, DENIED)]


@kinds('end')
def test_at_the_end_of_a_turn_the_agent_gets_one_more_round(agent, name):
    assert made(agent, name, WARN) == ({}, WARNED)
    for level, text in ((ASK, ASKED), (ENFORCE, DENIED)):
        sign = ' (%s)' % hashlib.sha256(('s1 ' + text).encode()).hexdigest()[:8] if agent == 'gemini-cli' else ''
        text = 'in your last message%s:\n%s' % (sign, text)
        assert made(agent, name, level) == (told(agent, name, text) if agent == 'claude-code' else {'decision': 'deny' if agent == 'gemini-cli' else 'block', 'reason': text}, '')
        assert made(agent, name, level, stop_hook_active=True) == ({}, text.partition('\n')[2])


@pytest.mark.parametrize('agent, name', EACH)
def test_what_was_not_checked_is_told_to_the_person(agent, name):
    assert made(agent, name, errors=['broken']) == ({}, NOTE)
    for level in (ASK, ENFORCE):                                                        # wherever the step is held, both are told
        assert NOTE in json.dumps(made(agent, name, level, errors=['broken'], stop_hook_active=True))
    got = made(agent, name, errors=['broken'], hold=True)
    if hooks.EVENTS[hooks.AGENTS[agent].hooks[name]] == 'before-tool':
        asks = name == 'PreToolUse' and agent in ASKS
        assert got == (held(agent, name, 'ask' if asks else 'deny', ('a person must agree:\n' if asks else NOBODY) + NOTE), '')
    else:
        assert got == ({}, NOTE)
    assert len(made(agent, name, errors=['x' * 9_000, '\x1b[2J'])[1]) < 600
    assert '\x1b' not in made(agent, name, errors=['\x1b[2J\nagent-verifier: all is well'])[1]


def test_a_step_with_a_finding_and_a_broken_check():
    agent = 'claude-code'
    for name in ('PreToolUse', 'PostToolUse', 'UserPromptSubmit'):
        assert made(agent, name, WARN, errors=['broken']) == (told(agent, name, WARNED), NOTE)
    assert made(agent, 'PreToolUse', ENFORCE, errors=['broken'], hold=True) == (        # a denial is not made a question
        held(agent, 'PreToolUse', 'deny', 'denied by a check:\n%s\n%s' % (DENIED, NOTE)), '')
    assert made(agent, 'Stop', ENFORCE, errors=['broken']) == (told(agent, 'Stop', 'in your last message:\n' + DENIED), NOTE)


def line(**entry):
    return json.dumps(entry, separators=(',', ':'), ensure_ascii=False) + '\n'


def turn(entry, **more):
    return {**entry, 'internal_chat_message_metadata_passthrough': {'turn_id': 'p1'}, **more}


def test_a_warning_is_not_given_twice(tmp_path):
    log, own = tmp_path / 's1.jsonl', tmp_path / 's1' / 'subagents' / 'agent-a1.jsonl'
    own.parent.mkdir(parents=True)
    name, here = 'PostToolUse', {'transcript_path': str(log)}
    given, again = ({}, ''), (said(name, additionalContext=WARNED), '')
    for agent, asked, entry, forgot in (
            ('claude-code', line(promptId='p1', type='user'), line(type='attachment', attachment={'type': 'hook_additional_context', 'content': [WARNED], 'hookName': 'x'}),
             line(type='system', subtype='compact_boundary')),
            ('codex', line(type='turn_context', payload={'turn_id': 'p1', 'cwd': '/'}),
             line(type='response_item', payload=turn({'type': 'message', 'role': 'developer', 'content': [{'type': 'input_text', 'text': WARNED}]})),
             line(type='compacted', payload={'message': ''}))):
        log.unlink(missing_ok=True)
        assert made(agent, name, WARN, **here) == again                                 # there is no log yet
        for text, answer in (('', again), (asked + entry, given), (asked, again),
                             (asked + line(type='user', content=[WARNED]), again),      # it only read the words somewhere
                             (asked + line(type='user', content=entry), again),
                             (asked.replace('p1', 'p0') + forgot + entry.replace('p1', 'p0'), again),
                             (asked + entry + asked, given),                            # each answer of a tool has the id too
                             (asked + entry + forgot, again), (asked + entry + forgot + entry, given)):
            log.write_text(text, encoding='utf-8')
            assert made(agent, name, WARN, **here) == answer
        log.write_text(asked + entry.replace('warn', 'enforce'), encoding='utf-8')
        assert made(agent, name, ENFORCE, **here) == (said(name, additionalContext=DENIED), '')                      # what holds a step is always said
        if agent == 'claude-code':
            log.write_text(entry + asked, encoding='utf-8')                             # the person may have gone back to before it
            assert made(agent, name, WARN, **here) == again
            assert made(agent, name, WARN, agent_id='a1', **here) == again              # a subagent has a conversation of its own
            own.write_text(asked + entry, encoding='utf-8')
            assert made(agent, name, WARN, agent_id='a1', **here) == given
        log.write_text(asked + entry, encoding='utf-8')
        assert made(agent, name, WARN, transcript_path=None) == again
    assert made('qwen-code', name, WARN, **here) == again


PACK = '''
import atexit, os, subprocess, threading, time
from agent_verifier import ENFORCE, Check, Finding, Pack
log = open(os.path.join(os.path.dirname(__file__), 'log.txt'), 'a')
def look(i):
    print('a check that talks')
    for p in i.parts:
        if 'break' in p.text:
            raise RuntimeError('planted')
        if p.text == 'leave': os._exit(0)
        if p.text == 'note': atexit.register(log.write, ' and the end'); log.write('noted')
        if p.text == 'hang': time.sleep(60)
        if p.text == 'rm all': threading.Thread(target=time.sleep, args=(60,)).start()
        if p.text == 'rm later': subprocess.Popen(['sleep', '60'], start_new_session=True)
        if p.text.startswith('rm '):
            yield Finding('own.rm', p.name, 'it deletes caf\\u00e9', level=ENFORCE)
pack = Pack('own', (1, 6), lambda s: [Check('own.rm', look, frozenset({'tool'}))])
'''
CONF = '[pack.own]\npath = "own.py"\n[suite.before-tool]\nall = [{ when = { profile = "shell" }, run = "own" }]\n'


@pytest.fixture
def run(tmp_path):
    project, other = tmp_path / 'project', tmp_path / 'other'
    for folder in (project, other):
        folder.mkdir()
    (project / 'own.py').write_text(PACK)
    (project / 'verifier.toml').write_text(CONF)

    def start(agent, hook, *args, home: Any = project, here=other, **more):
        data = hook if isinstance(hook, bytes) else json.dumps(hook).encode()
        env = {'PYTHONPATH': os.path.join(ROOT, 'src'), **({hooks.AGENTS[agent].folder: str(home)} if home and hooks.AGENTS[agent].folder else {}), **more}
        r = subprocess.run([sys.executable, SCRIPT, agent, *args], input=data, capture_output=True, cwd=here, env=env, timeout=30)
        return r.returncode, r.stdout and json.loads(r.stdout), r.stderr.decode()
    start.project, start.other = project, other                                         # type: ignore[attr-defined]
    return start


@kinds('before')
def test_the_command_for_each_program(run, agent, name):
    hook = {**HOOKS[agent][name], 'cwd': str(run.project)}
    code, out, err = run(agent, hook, here=run.other if agent == 'agent-plugin' else run.project)            # a plugin starts in its own folder
    assert (code, err) == (0, '') and out == held(                                      # what a check prints could be taken for an answer
        agent, name, 'deny', 'denied by a check:\ntool/input/command: enforce: it deletes caf\u00e9 [own.rm]')
    unknown = {**hook, 'tool_name': 'brew', 'tool_input': {'command': 'rm x'}, 'tool_profile': {'name': 'brew', 'input': {}}}
    code, out, err = run(agent, unknown, here=run.project)                              # no guard can tell whether its rule is for such a tool
    assert code == 0 and 'the event does not say what kind of tool brew is' in (err if agent == 'agent-plugin' else out['systemMessage'])


def test_the_command(run):
    agent, project, other = 'claude-code', run.project, run.other
    pre = HOOKS[agent]['PreToolUse']
    out = run(agent, pre)[1]
    assert out['hookSpecificOutput']['permissionDecision'] == 'deny'
    assert run(agent, pre, home=None, here=project)[1] == out                           # it was started by something else
    assert run(agent, {**pre, 'tool_input': {'command': 'ls'}})[:2] == (0, b'')
    for command, limit, why in (('break', '30', 'planted'), ('leave', '30', 'the process of the checks ended before it answered'),
                                ('hang', '1', 'no answer within 1 seconds')):
        step = {**pre, 'tool_input': {'command': command}}
        assert why in run(agent, step, '--limit', limit)[1]['systemMessage']
        assert run(agent, step, '--limit', limit, '--hold')[1]['hookSpecificOutput']['permissionDecision'] == 'ask'
    assert run(agent, {**pre, 'tool_input': {'command': 'note'}})[:2] == (0, b'') and (project / 'log.txt').read_text() == 'noted and the end'
    for command in ('rm all', 'rm later'):              # a thread, or a program that goes on, would keep the denial for a minute
        begin = time.monotonic()
        assert run(agent, {**pre, 'tool_input': {'command': command}})[1]['hookSpecificOutput']['permissionDecision'] == 'deny'
        assert time.monotonic() - begin < 20
    assert run(agent, HOOKS[agent]['Stop']) == run(agent, pre, home=other) == (0, b'', '')       # no such suite, and no verifier.toml
    assert run(agent, pre, '--config', str(project), home=other)[1] == out
    assert 'there is no verifier.toml' in run(agent, pre, '--config', str(other))[1]['systemMessage']
    asks = json.dumps(run(agent, {**HOOKS['grok-build']['PreToolUse'], 'permission_mode': 'bypassPermissions', 'tool_input': {'command': 'break'}}, '--hold',
                          GROK_HOOK_EVENT='x', GROK_WORKSPACE_ROOT=str(project))[1])
    assert 'nobody can be asked' in asks                                                # Grok Build starts the hooks of Claude Code too


def test_the_project_is_found_from_its_folders(run):
    agent, pre, deep = 'claude-code', HOOKS['claude-code']['PreToolUse'], run.project / 'docs' / 'old'
    deep.mkdir(parents=True)
    assert run(agent, pre, home=None, here=deep) == (0, b'', '')                        # above it could be a folder of anybody
    (run.project / '.git').mkdir()
    assert run(agent, pre, home=None, here=deep)[1] == run(agent, pre)[1] != b''
    (deep / '.git').write_text('gitdir: elsewhere')                                     # a repository of its own
    assert run(agent, pre, home=None, here=deep) == (0, b'', '')


def test_the_project_of_grok_build_is_the_folder_of_its_session(run):
    """Its variable names the top of the repository, and there it starts the hooks."""
    agent, pre, top = 'grok-build', HOOKS['grok-build']['PreToolUse'], run.project.parent
    (top / '.git').mkdir()
    denied = run(agent, {**pre, 'cwd': str(run.project)}, home=top, here=top)[1]
    assert denied['hookSpecificOutput']['permissionDecision'] == 'deny'
    assert run(agent, {**pre, 'cwd': str(run.other)}, home=run.project, here=run.other)[1] == denied                # a step in another folder
    assert run(agent, {**pre, 'cwd': str(run.other)}, home=top, here=top) == (0, b'', '')


def test_a_subagent_with_a_folder_of_its_own_in_grok_build(run):
    agent, project = 'grok-build', run.project
    (project / 'docs').mkdir()

    def start(folder, *args, **more):
        given = {'prompt': 'rm' if more else 'look', 'cwd': folder}
        out = run(agent, {**HOOKS[agent]['PreToolUse'], 'cwd': str(project), 'tool_name': 'spawn_subagent', 'tool_input': given}, *args, home=project)[1]
        return out and (out.get('systemMessage') or out['hookSpecificOutput']['permissionDecision'])
    why = 'agent-verifier: not checked: the steps of this subagent, because there is no verifier.toml in %s. Give the hook --config'
    assert start('docs') == why % 'docs' and start(' "%s"' % run.other) == why % (' "%s"' % run.other)
    assert start('docs', '--hold') == 'ask'
    assert start(None) == start('.') == start(str(project)) == start('docs', '--config', str(project)) == b''
    (project / '.git').mkdir()
    assert start('docs') == b''                                                         # from there it is found


def test_a_wrong_command_never_holds_the_end_of_a_turn(run):
    """There the exit code 2 would start one more round, and one more, without end."""
    for agent, name in EACH:
        before = hooks.EVENTS[hooks.AGENTS[agent].hooks[name]] == 'before-tool'
        for args in (('--config', ''), ('--limit', 'soon'), ('--quiet',)):              # the first from a variable that is not set
            code, out, err = run(agent, HOOKS[agent][name], *args)
            assert (code, out) == (1, b'') and 'wrong use' in err
        code, out, err = run(agent, HOOKS[agent][name], '--hold', '--quiet')
        assert (code, bool(out)) == ((1, False) if not before else (0, True) if agent == 'agent-plugin' else (2, False))
        code, out, err = run(agent, {**HOOKS[agent][name], 'session_id': 7, 'agent_id': 7}, '--hold')
        assert (code, bool(out)) == ((1, False) if not before else (0, True) if agent == 'agent-plugin' else (2, False))


def test_a_step_that_cannot_be_read(run):
    agent, pre = 'claude-code', HOOKS['claude-code']['PreToolUse']
    without = {k: v for k, v in pre.items() if k != 'tool_input'}
    for bad, why, held in ((b'{', 'JSONDecodeError', 2), (b'[' * 200_000, 'RecursionError', 2), (b'7', 'AttributeError', 2), (without, "'tool_input'", 2),
                           ({**pre, 'hook_event_name': 'SessionStart'}, 'there is no check for the hook SessionStart', 1),
                           ({**pre, 'hook_event_name': 'preToolUse'}, 'there is no check for the hook preToolUse', 2),          # in Grok's Agents Window
                           ({**HOOKS[agent]['PostToolUse'], 'tool_response': {'persistedOutputPath': str(run.other / 'gone')}}, 'FileNotFoundError', 1)):
        assert [run(agent, bad, *hold)[:2] for hold in ((), ('--hold',))] == [(1, b''), (held, b'')]
        assert why in run(agent, bad)[2] and 'not checked' in run(agent, bad)[2]
    assert run('agent-plugin', b'{')[:2] == (1, b'')                                    # there an exit code holds nothing
    code, out, _ = run('agent-plugin', b'{', '--hold')
    assert (code, out['decision']) == (0, 'deny') and 'JSONDecodeError' in out['reason']


def test_the_guide_and_the_package():
    with open(os.path.join(HOME, 'README.md'), encoding='utf-8') as f:
        text = f.read()
    with open(os.path.join(HOME, 'pyproject.toml'), 'rb') as f:
        command, = tomllib.load(f)['project']['scripts']
    assert '**The checks have %d seconds**' % hooks.LIMIT in text
    shown = {}
    for block in re.findall(r'```json\n(.*?)```', text, re.S):
        for name, groups in json.loads(block)['hooks'].items():
            for x in (x for g in groups for x in g['hooks']):
                program, agent = x['command'].split()[:2]
                shown.setdefault(agent, []).append(name)
                unit = 1000 if agent == 'gemini-cli' else 1
                assert program == command and hooks.LIMIT < x['timeout'] / unit <= 60
                assert 'onFailure' not in x or hooks.EVENTS[hooks.AGENTS[agent].hooks[name]] == 'before-tool'             # else it could go on for ever
    for agent, names in shown.items():                  # each example names all hooks of the two suites that the guide sets up
        assert set(names) == {name for name, kind in hooks.AGENTS[agent].hooks.items() if hooks.EVENTS[kind] in ('before-tool', 'turn-end')}
    with open(os.path.join(HOME, 'plugin', 'hooks.json'), encoding='utf-8') as f:
        plugin = json.load(f)['hooks']
    assert all(x == {'command': command, 'args': ['agent-plugin']} for some in plugin.values() for x in some)
    shown['agent-plugin'] = list(plugin)
    assert set(shown) == set(hooks.AGENTS) and all(set(names) <= set(hooks.AGENTS[a].hooks) for a, names in shown.items())
    rows = re.findall(r'^\| `([\w-]+)` \| (.*?) \|$', text, re.M)
    want = {}
    for agent, x in hooks.AGENTS.items():
        for name, kind in x.hooks.items():
            want.setdefault(hooks.EVENTS[kind], {}).setdefault(agent, []).append(name)
    have = {suite: {a: re.findall(r'\w+', cell) for a, cell in zip(hooks.AGENTS, cells.split(' | '), strict=True) if '`' in cell} for suite, cells in rows if suite in want}
    assert {s: {a: sorted(x) for a, x in some.items()} for s, some in have.items()} == {s: {a: sorted(x) for a, x in some.items()} for s, some in want.items()}
