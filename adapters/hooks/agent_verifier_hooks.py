"""The command `verify-hook AGENT`, a hook for the programs that run an agent. README.md says how to set it up for each.

Such a program starts it for a step of its agent and gives it the step as JSON. It asks the suite of that kind of step, and answers as that
program expects it. When there is nothing to say it says nothing, so that the program's own permissions decide.

What one program does otherwise than the others stands in `AGENTS`, and nowhere else."""
import argparse
import contextlib
import hashlib
import json
import mmap
import os
import re
import sys
from collections.abc import Mapping
from typing import NamedTuple

from agent_verifier import config, serve
from agent_verifier.model import PROFILES
from agent_verifier.output import plain

LIMIT = 8                                               # seconds for the checks, less than the time that the guide gives the hook
# The kinds of steps, and the event of the harness protocol that each is. `command` is a line for the shell that no tool call brings.
EVENTS = {'message': 'message', 'before': 'before-tool', 'command': 'before-tool', 'after': 'after-tool', 'failed': 'after-tool', 'end': 'turn-end'}
CUT = re.compile(r'(?s:.{30000}).*… \[\+[0-9]+ chars\]\Z')             # how the end of a long message looks that a program has cut
AGAIN = 'in your last message%s:\n'                    # how the words begin that give the agent one more round
PATCHED = re.compile(r'\*\*\* (?:(Add|Update|Delete) File|Move to): (.*)', re.S)
SPACES = ''.join(x for x in map(chr, range(0x3001)) if x.isspace() and x not in '\x1c\x1d\x1e\x1f')           # what is white space to Codex
OPERATIONS = {'Add': 'write', 'Update': 'edit', 'Delete': 'delete'}


class Log(NamedTuple):
    """How a program writes down a conversation: where a turn begins, what a hook gave the agent, and where it has forgotten the words before."""
    turn: str                                           # the field of the hook that names the turn
    begins: str
    given: str
    forgot: str


class Agent(NamedTuple):
    """What the hooks of one program are called and how it reads their answers."""
    hooks: Mapping[str, str]                            # the name of each hook, and the kind of its step
    tools: Mapping[str, tuple[str, str]]                # what a tool is, and the field of its input that says what it is to do
    mcp: str = r'mcp__.+?__(.+)'                        # the name that it gives to a tool of an MCP server
    folder: str = ''                                    # the variable that names the project. Without one it is where the hook starts
    below: bool = False                                 # whether that can be another folder than the one of the session, which stands in `cwd`
    sends: tuple[str, str] = ('', '')                   # its tool that starts a subagent, and the field with a folder that is for that one alone
    hears: tuple[str, ...] = ('message', 'before', 'after', 'failed')               # where words can reach the agent beside a step that goes on
    asks: bool = False                                  # whether a hook can have the person asked before a tool runs
    nods: str = ''                                      # in which mode it agrees to that by itself
    seeks: bool = False                                 # whether it looks for a file elsewhere that is not where the agent says
    tidies: bool = False                                # whether it takes blanks and quotes around a path away, and reads ~ as the home folder
    deny: str = 'block'                                 # its word for a step that is held
    ends: bool = True                                   # whether such a word is needed at the end of a turn too, or plain words start one more round
    echoes: bool = False                                # whether the words that it is given at the end of a turn come back as a message, and all of the turn with them
    portable: bool = False                              # whether it speaks the format that several programs share
    sorts: bool = False                                 # whether each tool that failed comes to a hook of its own
    saved: tuple[str, str] = ('', '')                   # where it names the file that has all of a long output, and the field with a part of it
    sign: str = ''                                      # a variable that only it sets for a hook. It starts those of other programs too
    log: Log | None = None


def _tools(other='', **kinds):
    """{the name of a tool: (what it is, the field)}. Each kind is given as 'the field: the names of the tools'."""
    out = dict.fromkeys(other.split(), ('other', ''))
    for kind, text in kinds.items():
        for some in text.split(', '):
            key, _, names = some.partition(': ')
            out.update(dict.fromkeys(names.split(), (kind, key)))
    return out


TURNS = {'UserPromptSubmit': 'message', 'PreToolUse': 'before', 'PostToolUse': 'after', 'PostToolUseFailure': 'failed', 'Stop': 'end', 'SubagentStop': 'end'}
AGENTS = {
    'claude-code': Agent(
        {**TURNS, 'PreSkillShellCommand': 'command'},
        _tools(shell='command: Bash PowerShell Monitor', read='file_path: Read', write='file_path: Write', edit='file_path: Edit, notebook_path: NotebookEdit',
               fetch='url: WebFetch', search='query: WebSearch',
               other='Agent Artifact AskUserQuestion CodeHost CronCreate CronDelete CronList EndConversation EnterPlanMode EnterWorktree ExitPlanMode ExitWorktree Glob Grep '
                     'ListAgents ListConnectors ListMcpResourcesTool ListPlugins ListSkills LSP McpEvents propose_skills PushNotification ReadMcpResourceTool ReadNotifications '
                     'RemoteTrigger REPL ReportFindings ScheduleWakeup SearchMcpRegistry SearchPlugins SearchSkills SendMessage SendUserFile ShareOnboardingGuide Skill '
                     'StructuredOutput SubagentHandback SuggestConnectors SuggestPluginInstall SuggestSkills TaskCreate TaskGet TaskList TaskStop TaskUpdate TodoWrite ToolSearch '
                     'WaitForMcpServers Workflow'),
        folder='CLAUDE_PROJECT_DIR', asks=True, ends=False, sorts=True, saved=('persistedOutputPath', 'stdout'),
        log=Log('prompt_id', '"promptId":%s', '"type":"hook_additional_context","content":[%s]', '"subtype":"compact_boundary"')),
    'codex': Agent(
        {k: v for k, v in TURNS.items() if v != 'failed'},
        _tools(shell='command: Bash', patch='command: apply_patch', read='path: view_image', web='search_query: webrun',
               other='clockcurr_time clocksleep collaborationfollowup_task collaborationinterrupt_agent collaborationlist_agents collaborationsend_message '
                     'collaborationspawn_agent collaborationwait_agent create_goal get_goal list_agent_models list_mcp_resource_templates list_mcp_resources '
                     'multi_agent_v1close_agent multi_agent_v1resume_agent multi_agent_v1send_input multi_agent_v1wait_agent read_mcp_resource request_permissions request_user_input '
                     'request_user_input_async send_message_to_user_async spawn_agent update_goal update_plan'),
        log=Log('turn_id', '"turn_id":%s', '"role":"developer","content":[{"type":"input_text","text":%s}]', '"type":"compacted"')),
    'gemini-cli': Agent(
        {'BeforeAgent': 'message', 'BeforeTool': 'before', 'AfterTool': 'after', 'AfterAgent': 'end'},
        _tools(shell='command: run_shell_command', read='file_path: read_file', write='file_path: write_file', edit='file_path: replace', page='prompt: web_fetch',
               search='query: google_web_search',
               other='activate_skill ask_user complete_task enter_plan_mode exit_plan_mode get_internal_docs glob grep_search invoke_agent list_background_processes '
                     'list_directory list_mcp_resources read_background_output read_mcp_resource tracker_add_dependency tracker_create_task tracker_get_task tracker_list_tasks '
                     'tracker_update_task tracker_visualize update_topic write_todos'),
        mcp=r'(?!)', folder='GEMINI_PROJECT_DIR', hears=('message', 'after'), seeks=True, deny='deny', echoes=True),
    'qwen-code': Agent(
        TURNS,
        _tools(shell='command: run_shell_command monitor', read='file_path: read_file zoom_image', write='file_path: write_file', edit='file_path: edit, notebook_path: notebook_edit',
               fetch='url: web_fetch', search='query: web_search',
               other='agent ask_user_question ask_user_question_async cron_create cron_delete cron_list enter_plan_mode enter_worktree exit_plan_mode exit_worktree get_goal glob '
                     'grep_search list_agents list_directory list_sub_sessions loop_wakeup lsp propose_goal prune_tool_result read_mcp_resource record_artifact report_findings '
                     'search_memory send_message skill sleep structured_output task_create task_list task_stop task_update todo_write tool_search update_goal wait_for_user_input '
                     'wait_sub_sessions workflow'),
        folder='QWEN_PROJECT_DIR', asks=True, sorts=True),
    'grok-build': Agent(
        TURNS,
        _tools(shell='command: run_terminal_command monitor', read='target_file: read_file', write='file_path: write', edit='file_path: search_replace', fetch='url: web_fetch',
               search='query: web_search',
               other='ask_user_question enter_plan_mode exit_plan_mode get_command_or_subagent_output grep image_edit image_gen image_to_video kill_command_or_subagent list_dir lsp '
                     'reference_to_video scheduler_create scheduler_delete scheduler_list search_tool send_feedback send_subagent_message spawn_subagent todo_write '
                     'update_goal wait_commands_or_subagents workflow'),
        mcp=r'.+?__(.+)', folder='GROK_WORKSPACE_ROOT', below=True, sends=('spawn_subagent', 'cwd'), hears=('before', 'after', 'failed'), asks=True,
        nods='bypassPermissions', tidies=True,
        saved=('output_file', 'output'), sign='GROK_HOOK_EVENT'),
}
# The one hooks.json that several programs read. A program may say what a tool is, and need not. Then a name counts that means the same in all above,
# with the field of the first. In a program where the field has another name, the tool is not known.
AGENTS['agent-plugin'] = Agent(
    {k: TURNS[k] for k in ('UserPromptSubmit', 'PreToolUse', 'PostToolUse')},
    {name: what for x in reversed(AGENTS.values()) for name, what in x.tools.items() if all(y.tools.get(name, what)[0] == what[0] for y in AGENTS.values())},
    below=True, hears=('message', 'after'), deny='deny', portable=True)


def _profile(agent, hook):
    """What kind of tool it is, in the words of the harness protocol, or None where that is not known here."""
    name, given, at = hook['tool_name'], hook['tool_input'], hook.get('cwd') or ''
    if agent.portable and (said := hook.get('tool_profile')):
        return {'name': said['name'], 'input': _plain(said.get('input') or {}, at)} if said['name'] in PROFILES else None
    if tool := _of_server(agent, hook):
        return {'name': 'mcp', 'input': {'name': tool, 'arguments': given or {}}}
    kind, key = agent.tools.get(name, ('', ''))
    text = given.get(key) if isinstance(given, dict) else None
    if kind == 'other':
        return {'name': 'other'}
    if kind == 'web':
        return _web(given)
    if not isinstance(text, str) or kind == 'patch' and not patched(text):         # also where the program has changed the tool since
        return None
    if kind in ('read', 'write', 'edit'):
        text = hook.get('resolved_path') or (_tidy(text) if agent.tidies else text)
        if agent.seeks:
            text = _sought(text, at, kind == 'edit' and given.get('old_string') != '')
        if text is None:
            return None
    if kind == 'page':                                  # it opens each address that stands in the text
        found = [x for x in text.split() if '://' in x]
        return {'name': 'web.fetch', 'input': {'url': found[0]}} if len(found) == 1 else {'name': 'web.fetch'}
    return {'shell': {'name': 'shell', 'input': {'command': text}},
            'read': {'name': 'file.read', 'input': _plain({'path': text}, at)},
            'fetch': {'name': 'web.fetch', 'input': {'url': text}},
            'search': {'name': 'web.search', 'input': {'queries': [text]}}}.get(kind) or {
        'name': 'file.modify', 'input': _plain({'operations': patched(text) if kind == 'patch' else [{'kind': kind, 'path': text}]}, at)}


def _of_server(agent, hook):
    """The name of the tool if a server of the Model Context Protocol has it, as near to that server's own as the program tells."""
    name, server = hook['tool_name'], hook.get('mcp_context') or hook.get('mcp_server') or {}
    if server.get('tool_name'):
        return server['tool_name']
    begin = 'mcp__%s__' % re.sub('[^A-Za-z0-9_-]', '_', server.get('name') or '')           # a server can have a __ in its name
    if server and name.startswith(begin):
        return name[len(begin):]
    return m[1] if (m := re.fullmatch(agent.mcp, name, re.S)) else None


def _web(given):
    """A tool for searches and pages, which takes several steps at once. Without `input` where only the kind is known, and None
    for a search together with something else."""
    steps = {k: v for k, v in given.items() if v and isinstance(v, list)}
    searches = {k for k in steps if k.endswith('_query')}
    if steps and searches == set(steps):
        return {'name': 'web.search', 'input': {'queries': [x['q'] for k in steps for x in steps[k]]}}
    if set(steps) == {'open'} and len(steps['open']) == 1 and '://' in steps['open'][0]['ref_id']:
        return {'name': 'web.fetch', 'input': {'url': steps['open'][0]['ref_id']}}
    return {'name': 'web.fetch'} if steps and not searches else None


def _tidy(text):
    text = text.strip(SPACES).strip('\'"').strip(SPACES)
    return os.path.expanduser('~') + text[1:] if text == '~' or text[:2] == '~/' else text


def _sought(text, at, there):
    """The path of a file for a program that takes a leading @ away, reads %41 as A, and looks for the name in all folders if the
    file has to be there and is not. None if nobody can say here which file that is."""
    text = text.replace('\0', '')
    if text[:1] == '@' and not os.path.exists(os.path.normpath(os.path.join(at, text))):
        first = re.split(r'[\\/]', text[1:])[0]
        if text[1:] and not (first and os.path.exists(os.path.join(at, '@' + first))):
            text = text[1:].lstrip('/\\') or text
    text = _decoded(os.path.join(at, text))
    return text if not there or os.path.exists(text) and _decoded(text) == text else None


def _decoded(path):
    path = os.path.normpath(path)
    if '%' not in path or re.search('%(?![0-9A-Fa-f]{2})', path):                   # then it takes the path as it is
        return path
    with contextlib.suppress(UnicodeDecodeError):
        return os.path.normpath(re.sub(rb'%(..)', lambda m: bytes([int(m[1], 16)]), path.encode()).decode())
    return path


def _plain(given, at):
    """The same with each path absolute and without `..`, so that a rule can compare it. It follows no symbolic link."""
    def path(text):
        text = os.path.normpath(os.path.join(at, text))
        return text[1:] if text[:2] == '//' else text
    if 'operations' in given:
        return {**given, 'operations': [_plain(x, at) for x in given['operations']]}
    return {k: path(v) if k in ('path', 'from', 'to') and isinstance(v, str) and v else v for k, v in given.items()}


def patched(text):
    """What a patch does to files, as Codex reads it: white space around a header does not count, but inside an update a
    line that begins with a space is a line of the file."""
    out = []
    for line in text.split('\n'):
        inside = out and out[-1]['kind'] in ('edit', 'move')
        if m := PATCHED.fullmatch(line.rstrip(SPACES) if inside else line.strip(SPACES)):
            out.append({'kind': OPERATIONS[m[1]], 'path': m[2]} if m[1] else {'kind': 'move', 'from': out[-1].get('path', '') if out else '', 'to': m[2]})
    return out


def as_event(agent, hook):
    """The step as an event of the harness protocol, or None for words of ours. KeyError, OSError, TypeError or ValueError: it cannot be one."""
    kind = agent.hooks.get(hook['hook_event_name'])
    if kind is None:
        raise ValueError('there is no check for the hook %s' % hook['hook_event_name'])
    cut = hook.get('tool_result_truncated') and not isinstance(hook.get('tool_response'), str)              # a text is all that the agent reads
    if cut or hook.get('tool_input_truncated') or CUT.search(hook.get('last_assistant_message') or ''):
        raise ValueError('it is too long, so the program hands on only a part of it')
    event = {'event': EVENTS[kind], 'session': '/'.join(hook[k] for k in ('session_id', 'agent_id') if hook.get(k)),
             'context': {k: [text] for k, text in (('source', hook.get('source')), ('agent_type', hook.get('agent_type') or hook.get('subagent_type'))) if text}}
    if kind == 'message':
        begin, _, rest = hook['prompt'].partition('\n')
        if agent.echoes and begin + '\n' == _again(agent, hook, rest):              # they quote what a check of messages may refuse
            return None
        return {**event, 'role': 'user', 'text': hook['prompt']}
    if kind == 'end':
        if hook.get('reason') not in (None, 'end_turn'):                            # the program closes, which it calls the end of a turn too
            return None
        return {**event, 'text': hook.get('last_assistant_message') or hook.get('prompt_response') or ''}
    tool = {'name': hook['tool_name'], 'input': hook['tool_input'], 'profile': _profile(agent, hook)}
    if kind == 'after':
        output = hook['tool_result' if agent.portable else 'tool_response']
        tool.update(output=_whole(output, agent.saved))
        if agent.sorts:
            tool.update(failed=False)
        elif isinstance(output, dict) and (output.get('error') or isinstance(output.get('exit_code'), int)):
            tool.update(failed=bool(output.get('error') or output.get('exit_code') or output.get('signal') or output.get('timed_out')))
    elif kind == 'failed':
        tool.update(output=hook['error'], failed=True)
    return {**event, 'tool': tool}


def _whole(output, saved):
    """What a tool gave. Of a long one some programs hand on only the begin, and the name of the file that has all of it."""
    name, part = saved
    if not name or not isinstance(output, dict):
        return output
    if path := output.get(name):
        with open(path, encoding='utf-8', errors='replace') as f:
            return {**output, part: f.read()}
    text = output.get(part)
    return {**output, part: bytes(text).decode('utf-8', 'replace')} if isinstance(text, list) else output       # Grok Build writes it as numbers


def _again(agent, hook, text):
    """The begin of the words for one more round. Where they come back as a message, a sign tells them from what somebody
    else writes, who cannot know the name of the session."""
    return AGAIN % (' (%s)' % hashlib.sha256(('%s %s' % (hook['session_id'], text)).encode()).hexdigest()[:8] if agent.echoes else '')


def _round(agent, hook):
    """The end of a turn with what a program leaves out that `echoes`: whether the agent goes on already because of a hook, and
    what it said last. It tells the first only if the agent has used no tool since, and all of the turn for the second."""
    said = asked = ''
    try:
        with open(hook.get('transcript_path') or '', encoding='utf-8') as f:
            for x in map(json.loads, f):
                text = x.get('content')
                if x.get('type') == 'gemini':
                    said = text if text and isinstance(text, str) else said
                elif x.get('type') == 'user':
                    asked = (text if isinstance(text, str) else ''.join(part.get('text') or '' for part in text)) or asked
    except (AttributeError, OSError, TypeError, ValueError):
        return {**hook, 'stop_hook_active': True}       # one more round could then be one without end
    begin, _, rest = asked.partition('\n')
    text, on = hook.get('prompt_response') or '', hook.get('stop_hook_active') or begin + '\n' == _again(agent, hook, rest)
    return {**hook, 'stop_hook_active': on, 'prompt_response': said if on and said and text.endswith(said) else text}


def _given(form, hook, text):
    """Whether the agent was given just this text since the last message of the person, and still has it. When in doubt, it
    was not. What it got earlier may be gone, because the person can take the conversation back to any of their messages."""
    if form is None or not hook.get(form.turn):
        return False
    log = hook.get('transcript_path') or ''
    if hook.get('agent_id'):
        log = '%s/subagents/agent-%s.jsonl' % (log.removesuffix('.jsonl'), hook['agent_id'])
    with contextlib.suppress(OSError, ValueError), open(log, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as said:
        begin = said.find((form.begins % json.dumps(hook[form.turn])).encode())
        return begin >= 0 and said.find((form.given % json.dumps(text, ensure_ascii=False)).encode(), max(begin, said.rfind(form.forgot.encode()))) >= 0
    return False


def as_answer(agent, hook, record, hold=False):
    """The decision as the program reads it, and what is for the person alone. That costs the agent nothing."""
    name, decision, text, note = hook['hook_event_name'], record['decision'], record['text'], ''
    kind = agent.hooks[name]
    if record['outcome'] == 'unchecked' or record['errors']:
        why = record['why'] or '; '.join('%(check)s could not finish: %(error)s' % e for e in record['errors'])
        note = 'not checked: ' + plain(why)[:500]
    if hold and decision is None and note and EVENTS[kind] == 'before-tool':
        decision = 'ask'
    both, held = '\n'.join(x for x in (text, note) if x), decision in ('ask', 'deny')
    if held and EVENTS[kind] == 'before-tool':
        asks = decision == 'ask' and agent.asks and kind == 'before' and not (agent.nods and hook.get('permission_mode') == agent.nods)
        return _held(agent, name, 'ask' if asks else 'deny', '%s\n%s' % (
            'denied by a check:' if decision == 'deny' else 'a person must agree:' if asks else 'a person must agree, and nobody can be asked from here:', both)), ''
    if held and kind == 'message':
        return {'decision': agent.deny, 'reason': both}, ''
    if held and kind == 'end' and not hook.get('stop_hook_active'):                 # else it would never end
        words = _again(agent, hook, text) + text
        return {'decision': agent.deny, 'reason': words} if agent.ends else _told(agent, name, words), note
    if kind not in agent.hears:                         # words for the agent would start one more round, or cannot be given
        return {}, both
    return {} if not text or not held and _given(agent.log, hook, text) else _told(agent, name, text), note


def _held(agent, name, decision, why):
    if agent.deny == 'deny':
        return {'decision': decision, 'reason': why}
    return {'hookSpecificOutput': {'hookEventName': name, 'permissionDecision': decision, 'permissionDecisionReason': why}}


def _told(agent, name, text):
    return {'additional_context': text} if agent.portable else {'hookSpecificOutput': {'hookEventName': name, 'additionalContext': text}}


def _folder(text):
    if not text.strip():                                # a variable that is not set must not pass for a choice
        raise argparse.ArgumentTypeError('the value is empty')
    return text


def _home(start):
    """The folder that holds verifier.toml: this one, or the next above it in the same repository. Beyond that it could be anybody's."""
    if not os.path.isdir(start):
        return start
    top = folder = os.path.abspath(start)
    while not os.path.exists(os.path.join(top, '.git')):
        if (above := os.path.dirname(top)) == top or os.stat(above).st_uid != os.stat(start).st_uid:
            return start
        top = above
    while not _has(folder):
        if folder == top:
            return start
        folder = os.path.dirname(folder)
    return folder


def _has(folder):
    return os.path.exists(os.path.join(folder, config.NAME))


def _project(agent, hook):
    starts = [x for x in (agent.below and hook.get('cwd'), os.environ.get(agent.folder)) if x] or ['.']
    homes = [_home(x) for x in starts]
    return next(filter(_has, homes), homes[0])


def _apart(agent, hook, home):
    """Why nobody will check the steps of a subagent that starts here: it gets a folder of its own, and there a hook hears nothing of this one."""
    tool, field = agent.sends
    folder = hook['tool_input'].get(field) if tool and hook.get('tool_name') == tool and isinstance(hook.get('tool_input'), dict) else None
    if not folder or not _has(home) or _has(_home(os.path.join(hook.get('cwd') or home, _tidy(folder)))):
        return ''
    return 'the steps of this subagent, because there is no %s in %s. Give the hook --config' % (config.NAME, folder)


class Parser(argparse.ArgumentParser):
    def error(self, message):                           # which would end with 2, and that holds a step
        raise ValueError('wrong use: ' + message)


def _parser():
    p = Parser(prog='verify-hook', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('agent', choices=AGENTS, metavar='AGENT', help='the program that starts it: ' + ', '.join(AGENTS))
    p.add_argument('--config', type=_folder, metavar='FOLDER', help='the folder that holds verifier.toml (default: the project that is open)')
    p.add_argument('--hold', action='store_true', help='hold a tool call that could not be checked, until the person agrees where they can be asked')
    p.add_argument('--limit', type=serve.seconds, default=LIMIT, metavar='SECONDS',
                   help='the time for the checks (default: %d). Give the hook a longer time, or nobody is told' % LIMIT)
    return p


def read(data):
    """The hook, with the names of its fields as most programs write them: toolName is tool_name too."""
    hook = json.loads(data)
    hook = {**{re.sub('[A-Z]', lambda m: '_' + m[0].lower(), k): v for k, v in hook.items()}, **hook}
    given = hook.get('tool_input')                      # Grok Build has one tool to call those of all servers, and tells what that one gets
    if isinstance(given, dict) and set(given) == {'tool_name', 'tool_input'} and given['tool_name'] == hook.get('tool_name'):
        hook['tool_input'] = given['tool_input']
    return hook


def _unread(argv, hook, why):
    """The exit code for a step that cannot be read. 2 holds it, which is for a tool alone: at the end of a turn some programs
    would start one round after the other. With 1 it goes on, and the person is told."""
    why = 'agent-verifier: this step was not checked: %s: %s' % (type(why).__name__, plain(str(why)))
    print(why, file=sys.stderr)
    names = {name.lower() for x in AGENTS.values() for name, kind in x.hooks.items() if EVENTS[kind] == 'before-tool'}
    if '--hold' not in argv or hook and str(hook.get('hook_event_name')).lower() not in names:
        return 1
    if 'agent-plugin' in argv:                          # there an exit code holds nothing
        print(json.dumps({'decision': 'deny', 'reason': why}))
        return 0
    return 2


def main(argv=None):
    argv, hook = sys.argv[1:] if argv is None else argv, {}
    if {'-h', '--help'} & {*argv}:
        _parser().parse_args(argv)
    try:
        hook = read(sys.stdin.buffer.read())
        args = _parser().parse_args(argv)
        agent = next((x for x in AGENTS.values() if x.sign and x.sign in os.environ), AGENTS[args.agent])
        if agent.echoes and agent.hooks.get(hook['hook_event_name']) == 'end':
            hook = _round(agent, hook)
        event = as_event(agent, hook)
        if event is None:
            return 0
        event = json.dumps(event).encode()
        home = args.config or _project(agent, hook)
        apart = '' if args.config or agent.hooks[hook['hook_event_name']] != 'before' else _apart(agent, hook, home)
    except (AttributeError, KeyError, OSError, RecursionError, TypeError, ValueError) as e:
        return _unread(argv, hook, e)
    server = serve.Server(home, args.config is not None, args.limit, once=True)      # in a process that cannot take this one with it
    try:
        record = json.loads(server.answer(event))
        if apart and record['decision'] in ('allow', None):
            record.update(decision=None, outcome='unchecked', why=apart)
        answer, alone = as_answer(agent, hook, record, args.hold)
    finally:
        server.end(patience=1)                          # what the checks have not yet written out must not be lost
    if alone and agent.portable:                        # that format has no words for the person. Some programs log these
        print('agent-verifier: ' + alone, file=sys.stderr)
    elif alone:
        answer['systemMessage'] = 'agent-verifier: ' + alone
    if answer:
        print(json.dumps(answer))
    return 0


if __name__ == '__main__':
    sys.exit(main())
