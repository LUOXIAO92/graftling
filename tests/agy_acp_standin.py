"""A STAND-IN for ``agy`` (Google Antigravity CLI) that serves ``agy acp`` over stdio. Never Antigravity itself.

Run as ``python agy_acp_standin.py --state <directory> [agy arguments]``; tests put a
wrapper named ``agy`` on PATH. It speaks the Agent Client Protocol (newline JSON-RPC 2.0)
in the shapes the real ``agy acp`` answered in the 678 probes; what each prompt does is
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
import subprocess
import sys
import threading
import time
import uuid

VERSION = '1.0.0-standin'
MODELS = [{'modelId': 'gemini-3-pro', 'name': 'Gemini 3 Pro', 'description': 'stand-in'},
          {'modelId': 'gemini-3-flash', 'name': 'Gemini 3 Flash', 'description': 'stand-in'},
          {'modelId': 'claude-sonnet-4-5', 'name': 'Claude Sonnet 4.5', 'description': 'stand-in'}]
MODES = [{'id': 'default', 'name': 'Default', 'description': 'Ask before acting'},
         {'id': 'plan', 'name': 'Plan', 'description': 'Plan only'}]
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


def ask(method: str, params: dict) -> dict:
    """A request to the client; waits for its response."""
    with response_ready:
        next_request[0] += 1
        request_id = next_request[0]
    write({'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params})
    with response_ready:
        while request_id not in responses:
            response_ready.wait()
        return responses.pop(request_id)


def save(session: dict) -> None:
    folder = state / 'brain' / session['id']
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'session.json').write_text(json.dumps({key: session[key] for key in ('id', 'cwd', 'model', 'mode',
                                                                                  'history')}), encoding='utf-8')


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


def tool_turn(session: dict, kind: str, title: str, act, permission: bool) -> tuple[bool, str]:
    call_id = 'call_' + uuid.uuid4().hex[:8]
    update(session, {'sessionUpdate': 'tool_call', 'toolCallId': call_id, 'title': title, 'kind': kind,
                     'status': 'pending', 'rawInput': {'title': title}})
    if permission:
        answer = ask('session/request_permission', {
            'sessionId': session['id'],
            'toolCall': {'toolCallId': call_id, 'title': title, 'kind': kind, 'status': 'pending'},
            'options': [{'optionId': 'allow_once', 'name': 'Allow', 'kind': 'allow_once'},
                        {'optionId': 'allow_always', 'name': 'Always allow', 'kind': 'allow_always'},
                        {'optionId': 'reject_once', 'name': 'Reject', 'kind': 'reject_once'}]})
        outcome = (answer.get('result') or {}).get('outcome') or {}
        if session['cancelled'].is_set() or outcome.get('outcome') == 'cancelled':
            update(session, {'sessionUpdate': 'tool_call_update', 'toolCallId': call_id, 'status': 'failed'})
            return False, 'cancelled'
        if not str(outcome.get('optionId', '')).startswith('allow'):
            update(session, {'sessionUpdate': 'tool_call_update', 'toolCallId': call_id, 'status': 'failed',
                             'content': [{'type': 'content', 'content': {'type': 'text', 'text': 'rejected'}}]})
            return False, 'rejected'
    update(session, {'sessionUpdate': 'tool_call_update', 'toolCallId': call_id, 'status': 'in_progress'})
    text = act()
    update(session, {'sessionUpdate': 'tool_call_update', 'toolCallId': call_id, 'status': 'completed',
                     'content': [{'type': 'content', 'content': {'type': 'text', 'text': text}}],
                     'rawOutput': {'output': text}})
    return True, text


def run_prompt(session: dict, text: str) -> dict:
    session['cancelled'].clear()
    update(session, {'sessionUpdate': 'user_message_chunk', 'content': {'type': 'text', 'text': text}})
    update(session, {'sessionUpdate': 'agent_thought_chunk', 'content': {'type': 'text', 'text': 'Thinking briefly.'}})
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
        done, reply = tool_turn(session, 'other', f'{server_name}/{tool}', act, permission=False)
    elif shell:
        command = shell.group(1).strip()

        def act() -> str:
            run = subprocess.run(command, shell=True, cwd=session['cwd'], capture_output=True, text=True)
            return run.stdout + run.stderr
        done, output = tool_turn(session, 'execute', command, act, permission=True)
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
                if 'probe678:' in json.dumps(item):
                    reply = item['content']['text']
                    break
            else:
                continue
            break
    if session['cancelled'].is_set():
        return {'stopReason': 'cancelled'}
    if reply:
        update(session, {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': reply}})
    tokens = {'inputTokens': 100 + len(text), 'outputTokens': 7, 'cachedReadTokens': 40, 'thoughtTokens': 3,
              'totalTokens': 110 + len(text)}
    update(session, {'sessionUpdate': 'usage_update', 'used': tokens['totalTokens'], 'size': 1000000}, keep=False)
    save(session)
    return {'stopReason': 'end_turn', 'usage': tokens, '_meta': {'model': session['model']}}


def new_session(params: dict, session_id: str | None = None, restored: dict | None = None) -> dict:
    session = {'id': session_id or str(uuid.uuid4()), 'cwd': params['cwd'], 'model': 'gemini-3-pro',
               'mode': 'default', 'history': [], 'cancelled': threading.Event(), 'mcp': {}, 'busy': False}
    if restored:
        session.update({key: restored[key] for key in ('model', 'mode', 'history')})
    for entry in params.get('mcpServers') or []:
        session['mcp'][entry['name']] = Mcp(entry, params['cwd'])
    sessions[session['id']] = session
    save(session)
    return session


def described(session: dict) -> dict:
    return {'models': {'currentModelId': session['model'], 'availableModels': MODELS},
            'modes': {'currentModeId': session['mode'], 'availableModes': MODES}}


def handle(message: dict) -> None:
    method, params, request_id = message['method'], message.get('params') or {}, message.get('id')
    with (state / 'requests.jsonl').open('a', encoding='utf-8') as log:
        log.write(json.dumps({'pid': os.getpid(), 'method': method, 'params': params}) + '\n')

    def reply(result=None, error=None) -> None:
        if request_id is not None:
            write({'jsonrpc': '2.0', 'id': request_id, **({'error': error} if error else {'result': result})})
    if method == 'initialize':
        reply({'protocolVersion': 1, 'agentInfo': {'name': 'antigravity', 'version': VERSION},
               'agentCapabilities': {'loadSession': True,
                                     'promptCapabilities': {'image': True, 'audio': False, 'embeddedContext': True},
                                     'mcpCapabilities': {'http': True, 'sse': False}},
               'authMethods': [{'id': 'antigravity-login', 'name': 'Sign in with agy'}]})
    elif method == 'session/new':
        if not logged_in:
            reply(error={'code': -32000, 'message': 'Authentication required'})
            return
        session = new_session(params)
        reply({'sessionId': session['id'], **described(session)})
    elif method == 'session/load':
        path = state / 'brain' / str(params.get('sessionId')) / 'session.json'
        if not path.exists():
            reply(error={'code': -32002, 'message': f'Session not found: {params.get("sessionId")}'})
            return
        restored = json.loads(path.read_text(encoding='utf-8'))
        session = new_session(params, restored['id'], restored)
        for body in restored['history']:
            update(session, body, keep=False)
        reply(described(session))
    elif method == 'session/set_model':
        session = sessions.get(params.get('sessionId'))
        if session is None or params.get('modelId') not in [m['modelId'] for m in MODELS]:
            reply(error={'code': -32602, 'message': f'Unknown model: {params.get("modelId")}'})
            return
        session['model'] = params['modelId']
        save(session)
        reply({})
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

        def turn() -> None:
            try:
                reply(run_prompt(session, text))
            except Exception as error:  # noqa: BLE001 - reported to the client
                reply(error={'code': -32603, 'message': f'{type(error).__name__}: {error}'})
        threading.Thread(target=turn, daemon=True).start()
    elif method == 'session/cancel':
        session = sessions.get(params.get('sessionId'))
        if session is not None:
            session['cancelled'].set()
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
