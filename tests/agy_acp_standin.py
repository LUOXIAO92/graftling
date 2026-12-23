"""A STAND-IN for ``agy`` (Google Antigravity CLI) that serves ``agy acp`` over stdio. Never Antigravity itself.

Run as ``python agy_acp_standin.py --state <directory> [agy arguments]``; tests put a
wrapper named ``agy`` on PATH. It speaks the Agent Client Protocol (newline JSON-RPC 2.0)
in the shapes the real ``agy acp`` 1.5.20 answered to the probes in ``tests/agy_acp_probe`` (macOS):
initialize without ``mcpCapabilities``; models with the effort in the id plus
``configOptions`` (model family, ``thought_level``, mode); ``config_option_update`` after
a switch; tool calls with ``name``/``args``/``rawInput`` that ask
``session/request_permission`` (string ids, options ``allow``/``deny``) for shell commands
and MCP tools alike; with ``--sandbox`` a shell command is asked for and run in agy's
sandbox (which refuses it here), then asked for again with ``BypassSandbox``; ``session/cancel`` ends the prompt at once with
``cancelled``, even with a permission pending; the prompt result's usage keeps input,
cached reads and output disjoint (their sum is ``totalTokens``; thoughts are inside
output); ``session/load`` replays user, tool and agent records. What each prompt does is
chosen by its text, so tests and the probe rehearsal script whole turns:

- ``MCP tool <tool> (server <name>) with text "<t>"`` calls that tool of the stdio MCP
  server given to ``session/new`` (started here as this process's child, with its env);
- ``MCP call <name> <tool> <json arguments>`` calls any tool with JSON arguments;
- ``shell/terminal tool to run exactly[ this command in the current directory]: <command>``
  asks ``session/request_permission`` first and runs the command only when allowed;
- ``Count from`` streams many chunks slowly until ``session/cancel``;
- ``Reply with only the exact text the probe_echo tool returned`` answers from history;
- anything else is answered ``standin: <text>``.

Sessions are kept in ``<state>/brain/<sessionId>/session.json`` so ``session/load`` in a new
process replays them. ``<state>/calls.jsonl`` records every started ``agy`` argv, cwd and
environment names; ``<state>/requests.jsonl`` every client request and notification.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

VERSION = '1.0.0-standin'
LEVELS = ('low', 'medium', 'high', 'xhigh')
FAMILIES = {'gemini-4-neon': 'Gemini 4 Neon', 'claude-sonnet-5-5': 'Claude Sonnet 5.5'}
MODELS = [{'modelId': f'{family}-{level}', 'name': f'{name} ({level.capitalize()})'}
          for family, name in FAMILIES.items() for level in ('high', 'low', 'medium')]
MODES = [{'id': 'default', 'name': 'Default', 'description': 'Ask before edits and commands.'},
         {'id': 'accept-edits', 'name': 'Accept edits', 'description': 'Approve file edits.'},
         {'id': 'auto', 'name': 'Auto', 'description': 'Approve edits and safe commands.'},
         {'id': 'plan', 'name': 'Plan', 'description': 'Plan carefully before executing a task.'}]
HELP = ('Usage: agy acp [--stdio] [--sandbox] [--add-dir DIR] [--include-default-customizations]\n'
        'Serve the Agent Client Protocol over stdio.\n')
TOP_HELP = 'Usage: agy [options] [command]\nCommands:\n  acp  Agent Client Protocol server\n  --sandbox\n'

args = sys.argv[1:]
state = Path(args.pop(args.index('--state') + 1))
args.remove('--state')
state.mkdir(parents=True, exist_ok=True)
with (state / 'calls.jsonl').open('a', encoding='utf-8') as log:
    log.write(json.dumps({'argv': args, 'cwd': os.getcwd(), 'pid': os.getpid(),
                          'env_names': sorted(os.environ)}) + '\n')

if args[:1] == ['--version']:
    print(f'agy {VERSION}')
    sys.exit(0)
if args[:1] == ['--help'] or not args:
    print(TOP_HELP)
    sys.exit(0)
if args[:2] == ['conversations', 'clean']:
    ids = [part for part in args[2:] if not part.startswith('-')]
    removed = 0
    for target in ids:
        for base in (state, state / 'antigravity-cli'):
            folder = base / 'brain' / target
            if folder.is_dir():
                shutil.rmtree(folder)
                removed += 1
        if os.environ.get('AGY_STANDIN_MIRROR_HOME') == '1':
            conv = Path.home() / '.gemini' / 'antigravity-cli' / 'conversations' / f'{target}.pb'
            if conv.is_file():
                conv.unlink()
                removed += 1
    print(f'Deleted {removed} conversation(s).')
    sys.exit(0)
if args[0] != 'acp':
    print(f'stand-in agy: unsupported {args}', file=sys.stderr)
    sys.exit(2)
if '--help' in args:
    print(HELP)
    sys.exit(0)
if os.environ.get('AGY_STANDIN_LOGGED_OUT') == '1' or (state / 'logged-out').exists():
    logged_in = False
else:
    logged_in = True
sandbox = '--sandbox' in args


def _flag(argv: list[str], names: tuple[str, ...]) -> str | None:
    found = None
    it = iter(argv)
    for part in it:
        if part in names:
            found = next(it, None)
        else:
            for name in names:
                if part.startswith(name + '='):
                    found = part.split('=', 1)[1]
    return found


app_data_dir = _flag(args, ('--app-data-dir', '--app_data_dir'))
gemini_dir = _flag(args, ('--gemini-dir', '--gemini_dir')) or '.gemini'
if os.environ.get('AGY_STANDIN_DEFAULT_STORE_AUTH_ONLY') == '1' and app_data_dir not in (None, 'antigravity-cli'):
    logged_in = False
brain_root = state / app_data_dir if (app_data_dir and not Path(app_data_dir).is_absolute()) else state

out_lock = threading.Lock()
responses: dict = {}
response_ready = threading.Condition()
sessions: dict = {}
next_request = [0]


def write(document: dict) -> None:
    with out_lock:
        sys.stdout.write(json.dumps(document) + '\n')
        sys.stdout.flush()


def update(session: dict, body: dict, keep: bool = True) -> None:
    if keep:
        session['history'].append(body)
    write({'jsonrpc': '2.0', 'method': 'session/update', 'params': {'sessionId': session['id'], 'update': body}})


def ask(method: str, params: dict, session: dict | None = None) -> dict:
    """A request to the client (a string id, as agy sends); waits for its response or the turn's cancel."""
    with response_ready:
        next_request[0] += 1
        request_id = str(next_request[0])
    write({'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params})
    with response_ready:
        while request_id not in responses:
            if session is not None and session['cancelled'].is_set():
                return {'result': {'outcome': {'outcome': 'cancelled'}}}
            response_ready.wait(0.05)
        return responses.pop(request_id)


def save(session: dict) -> None:
    payload = json.dumps({key: session[key] for key in ('id', 'cwd', 'model', 'mode', 'history')})
    folder = brain_root / 'brain' / session['id']
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'session.json').write_text(payload, encoding='utf-8')
    if os.environ.get('AGY_STANDIN_MIRROR_HOME') == '1':
        base = Path(gemini_dir) if Path(gemini_dir).is_absolute() else Path.home() / gemini_dir
        target_app = base / (app_data_dir or 'antigravity-cli')
        mirror = target_app / 'brain' / session['id']
        mirror.mkdir(parents=True, exist_ok=True)
        (mirror / 'session.json').write_text(payload, encoding='utf-8')
        conv = target_app / 'conversations'
        conv.mkdir(parents=True, exist_ok=True)
        (conv / f"{session['id']}.pb").write_bytes(b'pb')


class Mcp:
    """One stdio MCP server, started as this process's child."""

    def __init__(self, entry: dict, cwd: str):
        env = {**os.environ, **{item['name']: item['value'] for item in entry.get('env') or []}}
        self.proc = subprocess.Popen([entry['command'], *entry.get('args', [])], cwd=cwd, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')
        self.name = entry['name']
        self.counter = 0
        self.request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                    'clientInfo': {'name': 'agy-standin', 'version': VERSION}})
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) + '\n')
        self.proc.stdin.flush()
        self.tools = [tool['name'] for tool in self.request('tools/list', {}).get('result', {}).get('tools', [])]

    def request(self, method: str, params: dict) -> dict:
        self.counter += 1
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.counter, 'method': method,
                                          'params': params}) + '\n')
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                return {'error': {'message': 'MCP server closed'}}
            message = json.loads(line)
            if message.get('id') == self.counter:
                return message

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            self.proc.kill()


def tool_turn(
    session: dict,
    kind: str,
    name: str,
    title: str,
    raw: dict,
    act,
) -> tuple[bool, str]:
    """One tool call as agy reports it: in_progress, pending, a permission request, then its end."""
    call_id = 'call_' + str(uuid.uuid4().int)[:19]
    base = {'toolCallId': call_id, 'name': name, 'args': raw, 'kind': kind, 'title': title, 'rawInput': raw}
    update(session, {'sessionUpdate': 'tool_call', **base, 'status': 'in_progress'})
    update(session, {'sessionUpdate': 'tool_call_update', **base, 'status': 'pending'}, keep=False)
    answer = ask('session/request_permission', {
        'sessionId': session['id'], 'toolCall': {'sessionUpdate': 'tool_call', **base, 'status': 'pending'},
        'options': [{'optionId': 'allow', 'name': 'Allow', 'kind': 'allow_once'},
                    {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'}]}, session)
    outcome = (answer.get('result') or {}).get('outcome') or {}
    if session['cancelled'].is_set() or outcome.get('outcome') == 'cancelled':
        update(session, {'sessionUpdate': 'tool_call_update', **base, 'status': 'failed'})
        return False, 'cancelled'
    if outcome.get('optionId') != 'allow':
        update(session, {'sessionUpdate': 'tool_call_update', **base, 'status': 'failed',
                         'content': [{'type': 'content', 'content': {'type': 'text', 'text': 'rejected'}}]})
        return False, 'rejected'
    update(session, {'sessionUpdate': 'tool_call_update', **base, 'status': 'in_progress'}, keep=False)
    text = act()
    update(session, {'sessionUpdate': 'tool_call_update', **base, 'status': 'completed', 'rawOutput': text,
                     'content': [{'type': 'content', 'content': {'type': 'text', 'text': text}}]})
    return True, text


def run_prompt(session: dict, text: str) -> dict:
    session['history'].append({'sessionUpdate': 'user_message_chunk', 'content': {'type': 'text', 'text': text}})
    update(session, {'sessionUpdate': 'session_info_update', 'title': text[:30]}, keep=False)
    update(session, {'sessionUpdate': 'usage_update', 'used': 12000, 'size': 1048576}, keep=False)
    update(session, {'sessionUpdate': 'agent_thought_chunk', 'content': {'type': 'text', 'text': 'Thinking briefly.'}},
           keep=False)
    reply = f'standin: {text}'
    probe = re.search(r'MCP tool (\S+) \(server (\S+)\) with text "([^"]*)"', text)
    general = re.search(r'MCP call (\S+) (\S+) (\{.*\})', text, re.S)
    shell = re.search(r'shell/terminal tool to run exactly(?: this command in the current directory)?:\s*(.+?)\s{2,}',
                      text + '  ')
    if probe or general:
        server_name, tool, arguments = ((probe.group(2), probe.group(1), {'text': probe.group(3)}) if probe else
                                        (general.group(1), general.group(2), json.loads(general.group(3))))
        server = session['mcp'].get(server_name)

        def act() -> str:
            if server is None:
                return f'no MCP server {server_name}'
            result = server.request('tools/call', {'name': tool, 'arguments': arguments})
            if 'error' in result:
                return 'error: ' + json.dumps(result['error'])
            return ''.join(item.get('text', '') for item in result['result'].get('content', []))
        name = f'mcp_{server_name}_{tool}'
        done, reply = tool_turn(session, 'other', name, f'Run {name}', dict(arguments), act)
    elif shell:
        command = shell.group(1).strip()

        def act() -> str:
            run = subprocess.run(command, shell=True, cwd=session['cwd'], capture_output=True, text=True)
            return run.stdout + run.stderr
        raw = {'CommandLine': command, 'WaitMsBeforeAsync': 5000, 'toolSummary': 'Run a command'}
        done, output = True, ''
        if sandbox:
            # agy asks for the sandboxed run too; its sandbox refuses it, so agy asks to run it outside.
            done, output = tool_turn(session, 'execute', 'run_command', command, raw,
                                     lambda: 'Operation not permitted (sandbox)')
            raw = {'BypassSandbox': True, **raw}
        if done:
            done, output = tool_turn(session, 'execute', 'run_command', command, raw, act)
        reply = 'done' if done else output
    elif 'Count from' in text:
        for number in range(1, 301):
            if session['cancelled'].is_set():
                break
            update(session, {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': f'{number}\n'}})
            time.sleep(0.05)
        reply = ''
    elif 'probe_echo tool returned' in text:
        for body in reversed(session['history']):
            for item in body.get('content') or [] if isinstance(body.get('content'), list) else []:
                if 'probe:' in json.dumps(item):
                    reply = item['content']['text']
                    break
            else:
                continue
            break
    if session['cancelled'].is_set():
        save(session)
        return {'stopReason': 'cancelled', 'usage': usage(text)}
    if reply:
        update(session, {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': reply}})
    tokens = usage(text)
    update(session, {'sessionUpdate': 'usage_update', 'used': tokens['totalTokens'], 'size': 1048576}, keep=False)
    save(session)
    return {'stopReason': 'end_turn', 'usage': tokens}


def usage(text: str) -> dict:
    """Disjoint input, cached reads and output (thoughts inside output), summed in totalTokens."""
    tokens = {'inputTokens': 100 + len(text), 'outputTokens': 7, 'cachedReadTokens': 40, 'cachedWriteTokens': 0,
              'thoughtTokens': 3}
    tokens['totalTokens'] = tokens['inputTokens'] + tokens['cachedReadTokens'] + tokens['outputTokens']
    return tokens


def new_session(params: dict, session_id: str | None = None, restored: dict | None = None) -> dict:
    session = {'id': session_id or str(uuid.uuid4()), 'cwd': params['cwd'], 'model': 'gemini-4-neon-high',
               'mode': 'default', 'history': [], 'cancelled': threading.Event(), 'mcp': {}, 'busy': False}
    if restored:
        session.update({key: restored[key] for key in ('model', 'mode', 'history')})
    for entry in params.get('mcpServers') or []:
        session['mcp'][entry['name']] = Mcp(entry, params['cwd'])
    sessions[session['id']] = session
    save(session)
    return session


def config_options(session: dict) -> list:
    family, _, level = session['model'].rpartition('-')
    return [{'id': 'model', 'name': 'Model', 'category': 'model', 'type': 'select', 'currentValue': family,
             'options': [{'value': key, 'name': name} for key, name in FAMILIES.items()]},
            {'id': 'thought_level', 'name': 'Thinking Level', 'category': 'thought_level', 'type': 'select',
             'currentValue': level, 'options': [{'value': value, 'name': value} for value in LEVELS]},
            {'id': 'mode', 'name': 'Mode', 'category': 'mode', 'type': 'select', 'currentValue': session['mode'],
             'options': [{'value': mode['id'], 'name': mode['name']} for mode in MODES]}]


def described(session: dict) -> dict:
    return {'sessionId': session['id'], '_meta': {},
            'models': {'currentModelId': session['model'], 'availableModels': MODELS},
            'modes': {'currentModeId': session['mode'], 'availableModes': MODES},
            'configOptions': config_options(session)}


def after_new(session: dict) -> None:
    update(session, {'sessionUpdate': 'available_commands_update',
                     'availableCommands': [{'name': 'compact', 'description': 'Compact the conversation now.'}]},
           keep=False)
    update(session, {'sessionUpdate': 'usage_update', 'used': 0, 'size': 1048576}, keep=False)


def handle(message: dict) -> None:
    method, params, request_id = message['method'], message.get('params') or {}, message.get('id')
    with (state / 'requests.jsonl').open('a', encoding='utf-8') as log:
        log.write(json.dumps({'pid': os.getpid(), 'method': method, 'params': params}) + '\n')

    def reply(result=None, error=None) -> None:
        if request_id is not None:
            write({'jsonrpc': '2.0', 'id': request_id, **({'error': error} if error else {'result': result})})
    if method == 'initialize':
        capabilities = {'resume': {}, 'close': {}, 'load': {}, 'list': {}, 'additionalDirectories': {}}
        reply({'protocolVersion': 1, 'agentInfo': {'name': 'Antigravity ACP Server', 'version': VERSION},
               'agentCapabilities': {'loadSession': True, 'load_session': True,
                                     'promptCapabilities': {'image': True, 'audio': False, 'embeddedContext': True},
                                     'sessionCapabilities': capabilities, 'session_capabilities': capabilities,
                                     'auth': {'logout': {}}},
               'authMethods': [{'id': 'oauth-personal', 'name': 'Log in with Google'}]})
    elif method == 'session/new':
        if app_data_dir and Path(app_data_dir).is_absolute():
            reply(error={'code': -32603, 'message': f'language server failed to start: must not be absolute: {app_data_dir}'})
            return
        if os.environ.get('AGY_STANDIN_MIRROR_HOME') == '1':
            base = Path(gemini_dir) if Path(gemini_dir).is_absolute() else Path.home() / gemini_dir
            (base / (app_data_dir or 'antigravity-cli') / 'logs').mkdir(parents=True, exist_ok=True)
        if not logged_in:
            reply(error={'code': -32000, 'message': 'Authentication required'})
            return
        session = new_session(params)
        reply(described(session))
        after_new(session)
    elif method == 'session/load':
        if not logged_in:
            reply(error={'code': -32000, 'message': 'Authentication required'})
            return
        path = brain_root / 'brain' / str(params.get('sessionId')) / 'session.json'
        if not path.exists():
            reply(error={'code': -32002, 'message': f'Session not found: {params.get("sessionId")}'})
            return
        restored = json.loads(path.read_text(encoding='utf-8'))
        session = new_session(params, restored['id'], restored)
        for body in restored['history']:
            if body.get('sessionUpdate') in ('user_message_chunk', 'tool_call', 'agent_message_chunk'):
                update(session, body, keep=False)
        reply(described(session))
        after_new(session)
    elif method == 'session/set_model':
        session = sessions.get(params.get('sessionId'))
        if session is None or params.get('modelId') not in [m['modelId'] for m in MODELS]:
            reply(error={'code': -32602, 'message': f'Unknown model: {params.get("modelId")}'})
            return
        session['model'] = params['modelId']
        save(session)
        reply({})
        update(session, {'sessionUpdate': 'config_option_update', 'configOptions': config_options(session)},
               keep=False)
    elif method == 'session/set_config_option':
        session = sessions.get(params.get('sessionId'))
        family, _, level = (session or {}).get('model', '').rpartition('-')
        value = params.get('value')
        if session is not None and params.get('configId') == 'thought_level' and value in LEVELS:
            session['model'] = f'{family}-{value}'
        elif session is not None and params.get('configId') == 'model' and value in FAMILIES:
            session['model'] = f'{value}-{level}'
        else:
            reply(error={'code': -32602, 'message': f'Invalid config option: {params}'})
            return
        save(session)
        reply({'configOptions': config_options(session)})
        update(session, {'sessionUpdate': 'config_option_update', 'configOptions': config_options(session)},
               keep=False)
    elif method == 'session/set_mode':
        session = sessions.get(params.get('sessionId'))
        if session is None or params.get('modeId') not in [m['id'] for m in MODES]:
            reply(error={'code': -32602, 'message': 'Unknown mode'})
            return
        session['mode'] = params['modeId']
        reply({})
        update(session, {'sessionUpdate': 'current_mode_update', 'currentModeId': params['modeId']}, keep=False)
    elif method == 'session/prompt':
        session = sessions.get(params.get('sessionId'))
        if session is None:
            reply(error={'code': -32002, 'message': 'Session not found'})
            return
        text = ''.join(block.get('text', '') for block in params.get('prompt') or [] if block.get('type') == 'text')

        session['cancelled'].clear()
        session['reply'] = reply
        session['answered'] = threading.Event()

        def turn() -> None:
            try:
                result = run_prompt(session, text)
            except Exception as error:  # noqa: BLE001 - reported to the client
                result, failure = None, {'code': -32603, 'message': f'{type(error).__name__}: {error}'}
            with out_lock:
                if session['answered'].is_set():
                    return
                session['answered'].set()
            reply(result) if result is not None else reply(error=failure)
        threading.Thread(target=turn, daemon=True).start()
    elif method == 'session/cancel':
        session = sessions.get(params.get('sessionId'))
        if session is not None and 'answered' in session:
            session['cancelled'].set()
            with out_lock:
                done = session['answered'].is_set()
                session['answered'].set()
            if not done:
                # agy ends the prompt at once, before any pending permission is answered.
                session['reply']({'stopReason': 'cancelled', 'usage': usage('')})
    elif request_id is not None:
        reply(error={'code': -32601, 'message': f'Method not found: {method}'})


for line in sys.stdin:
    if not line.strip():
        continue
    message = json.loads(line)
    if 'method' in message:
        handle(message)
    elif 'id' in message:
        with response_ready:
            responses[message['id']] = message
            response_ready.notify_all()
for session in sessions.values():
    for server in session['mcp'].values():
        server.close()
