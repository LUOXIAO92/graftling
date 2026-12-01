"""Minimal real `agy acp` protocol probe (ACP stdio JSON-RPC client), run by steps.zsh.

``python3 -I probe.py <step> <agy> <evidence root> <scratch root> <this directory>``

Every message in both directions is appended to ``<evidence root>/<step>/<name>.jsonl``
(``{"t", "dir": "to-agy"|"from-agy", "msg"}``; an unparsable line is kept as ``raw``).
FACT lines go to stdout and ``facts.json``. The probe never reads, prints or copies a
credential file: login is judged only by whether ``session/new`` succeeds. Every started
process gets an allowlist environment (HOME USER PATH TERM TMPDIR LANG); no ANTIGRAVITY_*.
Python 3.9 compatible; its MCP server runs on the same interpreter.
"""
from __future__ import annotations

import glob
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

STEP, AGY, EVROOT, SCRATCH, HERE = sys.argv[1:6]
EV = os.path.join(EVROOT, STEP)
os.makedirs(EV, exist_ok=True)
ALLOW = ('HOME', 'USER', 'PATH', 'TERM', 'TMPDIR', 'LANG')
CREDENTIAL_LIKE = re.compile(r'(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH|OAUTH|ANTIGRAVITY|GEMINI|GOOGLE)', re.I)
PY = sys.executable
PROMPT_SECONDS = 180.0
FACTS = {}
CHEAP = ('flash-lite', 'flash', 'haiku', 'mini', 'lite', 'fast')


def fact(name: str, value) -> None:
    FACTS[name] = value
    text = json.dumps(value, ensure_ascii=False)
    print(f'FACT {STEP}.{name} = {text if len(text) < 1500 else text[:1500] + " ...(see facts.json)"}', flush=True)
    with open(os.path.join(EV, 'facts.json'), 'w', encoding='utf-8') as handle:
        json.dump(FACTS, handle, indent=1, ensure_ascii=False)


def clean_env(extra: dict | None = None) -> dict:
    env = {name: os.environ[name] for name in ALLOW if name in os.environ}
    env.update(extra or {})
    bad = [name for name in env if CREDENTIAL_LIKE.search(name) and name not in ALLOW]
    if bad:
        sys.exit(f'STOP: credential- or provider-like variable names in a child environment: {bad}')
    return env


def project(name: str) -> str:
    """A marked scratch project with no Harness/customization marker in it or any ancestor."""
    path = os.path.join(SCRATCH, f'project-{name}')
    os.makedirs(path, exist_ok=True)
    open(os.path.join(SCRATCH, '.made-by-agy-acp-probe'), 'a').close()
    probe = path
    while True:
        for marker in ('AGENTS.md', '.agents', 'GEMINI.md', '.git', '.graphtraj', '.claude', '.agent'):
            if os.path.lexists(os.path.join(probe, marker)):
                sys.exit(f'STOP: {os.path.join(probe, marker)} would let agy load a Harness/customization; '
                         'move TMPDIR or remove it.')
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return path


def help_text(*args: str) -> str:
    done = subprocess.run([AGY, *args], capture_output=True, text=True, env=clean_env(), timeout=60,
                          stdin=subprocess.DEVNULL)
    return (done.stdout or '') + (done.stderr or '')


def acp_args(extra=()) -> list:
    text = help_text('acp', '--help')
    return ['acp', *(['--stdio'] if '--stdio' in text else []), *extra]


class Acp:
    """One `agy acp` process and its JSON-RPC traffic."""

    def __init__(self, name: str, cwd: str, extra=()):
        self.name = name
        self.log = open(os.path.join(EV, f'{name}.jsonl'), 'a', encoding='utf-8')
        self.stderr = open(os.path.join(EV, f'{name}.stderr.txt'), 'a', encoding='utf-8')
        self.lock = threading.Lock()
        self.pending = {}
        self.next_id = 0
        self.updates = []
        self.requests = queue.Queue()
        self.on_request = None
        self.argv = [AGY, *acp_args(extra)]
        fact(f'{name}.argv', self.argv)
        self.proc = subprocess.Popen(self.argv, cwd=cwd, env=clean_env(), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.stderr, text=True, encoding='utf-8')
        fact(f'{name}.pid', self.proc.pid)
        threading.Thread(target=self._read, daemon=True).start()

    def _write_log(self, direction: str, document) -> None:
        with self.lock:
            self.log.write(json.dumps({'t': round(time.time(), 3), 'dir': direction, **document},
                                      ensure_ascii=False) + '\n')
            self.log.flush()

    def _read(self) -> None:
        for line in self.proc.stdout:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self._write_log('from-agy', {'raw': line.rstrip('\n')})
                continue
            self._write_log('from-agy', {'msg': message})
            if 'method' in message and 'id' in message:
                handler = self.on_request
                answer = handler(message) if handler else None
                if answer is None and message['method'] != 'session/request_permission':
                    self.respond(message['id'], error={'code': -32601, 'message': 'not supported by the probe'})
                elif answer is not None:
                    self.respond(message['id'], answer)
                else:
                    self.requests.put(message)
            elif 'method' in message:
                self.updates.append((time.time(), message))
            elif 'id' in message and message['id'] in self.pending:
                self.pending.pop(message['id']).put(message)
        for slot in list(self.pending.values()):
            slot.put({'error': {'code': 'closed', 'message': 'agy closed its output'}})

    def send(self, document: dict) -> None:
        self._write_log('to-agy', {'msg': document})
        self.proc.stdin.write(json.dumps(document) + '\n')
        self.proc.stdin.flush()

    def start(self, method: str, params: dict) -> queue.Queue:
        self.next_id += 1
        slot = queue.Queue()
        self.pending[self.next_id] = slot
        self.send({'jsonrpc': '2.0', 'id': self.next_id, 'method': method, 'params': params})
        return slot

    def call(self, method: str, params: dict, timeout: float = 60.0) -> dict:
        """The whole response (``result`` or ``error``), or a timeout marker."""
        slot = self.start(method, params)
        try:
            return slot.get(timeout=timeout)
        except queue.Empty:
            return {'error': {'code': 'timeout', 'message': f'no response in {timeout} s'}}

    def notify(self, method: str, params: dict) -> None:
        self.send({'jsonrpc': '2.0', 'method': method, 'params': params})

    def respond(self, request_id, result=None, error=None) -> None:
        document = {'jsonrpc': '2.0', 'id': request_id}
        document.update({'error': error} if error is not None else {'result': result})
        self.send(document)

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        fact(f'{self.name}.exit_code', self.proc.returncode)
        self.log.close()
        self.stderr.close()

    def kinds(self, since: float = 0.0) -> list:
        return [((message.get('params') or {}).get('update') or {}).get('sessionUpdate') or message.get('method')
                for at, message in self.updates if at >= since]


def initialize(acp: Acp) -> dict:
    response = acp.call('initialize', {'protocolVersion': 1,
                                       'clientCapabilities': {'fs': {'readTextFile': False, 'writeTextFile': False},
                                                              'terminal': False},
                                       'clientInfo': {'name': 'graftling-agy-acp-probe', 'version': '0'}})
    fact(f'{acp.name}.initialize', response)
    return response.get('result') or {}


def mcp_servers(token: str | None) -> list:
    if token is None:
        return []
    return [{'name': 'probe', 'command': PY, 'args': ['-I', os.path.join(HERE, 'probe_mcp.py'), EV],
             'env': [{'name': 'GRAFTLING_CONNECTION', 'value': token}, {'name': 'PROBE_TOKEN', 'value': token}]}]


def model_choices(result: dict) -> tuple:
    """(available ids, current id, where) from session/new: ``models`` or a model ``configOptions`` entry."""
    models = result.get('models') or {}
    if models.get('availableModels'):
        return ([m.get('modelId') for m in models['availableModels']], models.get('currentModelId'), 'models')
    for option in result.get('configOptions') or []:
        if option.get('category') == 'model' or option.get('id') in ('model', 'models'):
            values = []
            for entry in option.get('options') or []:
                if 'options' in entry:
                    values += [item.get('value') for item in entry['options']]
                else:
                    values.append(entry.get('value'))
            return (values, option.get('currentValue'), f'configOptions:{option.get("id")}')
    return ([], None, None)


def cheapest(available: list, current):
    for word in CHEAP:
        for model in available:
            if model and word in model.lower():
                return model
    return current or (available[0] if available else None)


def switch_model(acp: Acp, session: str, result: dict, model) -> str | None:
    """Try session/set_model, then session/set_config_option; return the method that worked."""
    if not model:
        return None
    attempt = acp.call('session/set_model', {'sessionId': session, 'modelId': model})
    fact(f'{acp.name}.set_model', attempt)
    if 'result' in attempt:
        return 'session/set_model'
    _, _, where = model_choices(result)
    config_id = where.split(':', 1)[1] if where and where.startswith('configOptions:') else 'model'
    attempt = acp.call('session/set_config_option', {'sessionId': session, 'configId': config_id, 'value': model})
    fact(f'{acp.name}.set_config_option', attempt)
    return 'session/set_config_option' if 'result' in attempt else None


def new_session(acp: Acp, cwd: str, token: str | None = None, switch: bool = True) -> tuple:
    response = acp.call('session/new', {'cwd': cwd, 'mcpServers': mcp_servers(token)})
    fact(f'{acp.name}.session_new', response)
    result = response.get('result') or {}
    session = result.get('sessionId')
    if session and switch:
        available, current, _ = model_choices(result)
        model = cheapest(available, current)
        if model and model != current:
            fact(f'{acp.name}.switched_with', switch_model(acp, session, result, model))
        fact(f'{acp.name}.model_used', model)
    return session, result


def prompt(acp: Acp, session: str, text: str, timeout: float = PROMPT_SECONDS) -> dict:
    began = time.time()
    response = acp.call('session/prompt', {'sessionId': session, 'prompt': [{'type': 'text', 'text': text}]},
                        timeout=timeout)
    fact(f'{acp.name}.prompt_response', response)
    fact(f'{acp.name}.update_kinds', acp.kinds(began))
    return response


def usage_fields(document, path: str = '') -> list:
    """Every key path whose name mentions token/usage/model/cost, with scalar values."""
    found = []
    if isinstance(document, dict):
        for key, value in document.items():
            here = f'{path}.{key}' if path else key
            if re.search(r'token|usage|model|cost|quota', key, re.I) and not isinstance(value, (dict, list)):
                found.append([here, value])
            found += usage_fields(value, here)
    elif isinstance(document, list):
        for index, value in enumerate(document[:50]):
            found += usage_fields(value, f'{path}[{index}]')
    return found


def scan_usage(acp: Acp) -> None:
    hits = []
    for _, message in acp.updates:
        hits += usage_fields(message)
    with open(os.path.join(EV, f'{acp.name}.jsonl'), encoding='utf-8') as handle:
        for line in handle:
            entry = json.loads(line)
            if entry.get('dir') == 'from-agy' and 'result' in (entry.get('msg') or {}):
                hits += [['result.' + p, v] for p, v in usage_fields(entry['msg']['result'])]
    unique = []
    for hit in hits:
        if hit not in unique:
            unique.append(hit)
    fact(f'{acp.name}.usage_model_fields', unique[:80])


def save(name: str, document: dict) -> None:
    with open(os.path.join(EV, name), 'w', encoding='utf-8') as handle:
        json.dump(document, handle, indent=1)


def mcp_records() -> list:
    out = []
    for path in sorted(glob.glob(os.path.join(EV, 'mcp-*.json'))):
        if not path.endswith('-calls.json'):
            with open(path, encoding='utf-8') as handle:
                out.append(json.load(handle))
    return out


# --------------------------------------------------------------------------- steps

def step_preflight() -> bool:
    fact('agy', AGY)
    fact('acp_help_mentions', {flag: flag in help_text('acp', '--help') for flag in
                               ('--stdio', '--sandbox', '--add-dir', '--include-default-customizations', '--model')})
    fact('top_help_mentions', {flag: flag in help_text('--help') for flag in
                               ('acp', '--sandbox', '--add-dir', '--include-default-customizations', '--model')})
    acp = Acp('preflight', project('preflight'))
    try:
        init = initialize(acp)
        fact('auth_methods', [m.get('id') for m in init.get('authMethods') or []])
        session, result = new_session(acp, project('preflight'), switch=False)
        fact('logged_in', bool(session))
        available, current, where = model_choices(result)
        fact('models_where', where)
        fact('models_available', available)
        fact('model_current', current)
        fact('model_probes_will_use', cheapest(available, current))
        return bool(init) and bool(session)
    finally:
        acp.close()


def step_caps() -> bool:
    acp = Acp('caps', project('caps'))
    try:
        init = initialize(acp)
        caps = init.get('agentCapabilities') or {}
        fact('loadSession', caps.get('loadSession'))
        fact('mcpCapabilities', caps.get('mcpCapabilities'))
        fact('promptCapabilities', caps.get('promptCapabilities'))
        fact('sessionCapabilities', caps.get('sessionCapabilities'))
        fact('protocolVersion', init.get('protocolVersion'))
        fact('agentInfo', init.get('agentInfo'))
        response = acp.call('session/new', {'cwd': project('caps'), 'mcpServers': []})
        result = response.get('result') or {}
        session = result.get('sessionId')
        fact('session_new_keys', sorted(result))
        fact('models', result.get('models'))
        fact('modes', result.get('modes'))
        fact('configOptions', result.get('configOptions'))
        available, current, where = model_choices(result)
        target = cheapest(available, current)
        if target == current:
            others = [m for m in available if m != current]
            target = others[0] if others else current
        method = switch_model(acp, session, result, target) if session else None
        fact('switch_method', method)
        fact('switched_to', target)
        time.sleep(1.0)
        fact('updates_after_switch', [m for _, m in acp.updates][-5:])
        if (caps.get('sessionCapabilities') or {}).get('list') is not None:
            fact('session_list', acp.call('session/list', {}))
        save('choice.json', {'method': method, 'model': cheapest(available, current)})
        return bool(session)
    finally:
        acp.close()


def step_mcp() -> bool:
    cwd = project('mcp')
    token = 'probe-' + uuid.uuid4().hex[:12]
    fact('token_sent', token)
    acp = Acp('mcp', cwd)
    acp.on_request = lambda message: allow(message, 'mcp')
    try:
        initialize(acp)
        session, _ = new_session(acp, cwd, token)
        save('session.json', {'sessionId': session, 'cwd': cwd, 'token': token})
        time.sleep(3.0)
        fact('mcp_started_by_session_new', len(mcp_records()) > 0)
        response = prompt(acp, session, 'Call the MCP tool probe_echo (server probe) with text "hello-probe". '
                                         'Then reply with exactly the text the tool returned, nothing else.')
        try:
            tree = subprocess.run(['/bin/ps', '-A', '-o', 'pid=,ppid=,command='], capture_output=True,
                                  text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError) as error:
            tree = f'ps failed: {type(error).__name__}: {error}'
        save('ps-after-prompt.txt', {'ps': [line for line in tree.splitlines() if 'probe_mcp' in line or 'agy' in line]})
        records = mcp_records()
        fact('mcp_server_records', [{'pid': r['pid'], 'ppid': r.get('ppid'), 'watched': r['watched'], 'env_names': r['env_names'],
                                     'ancestors': r['ancestors'][:6]} for r in records])
        fact('connection_reached_mcp', any(r['watched'].get('GRAFTLING_CONNECTION') == token for r in records))
        fact('mcp_descendant_of_agy', [r.get('ppid') == acp.proc.pid or
                                       acp.proc.pid in [a.get('pid') for a in r['ancestors']] for r in records])
        fact('mcp_parent_is_agy', [r.get('ppid') == acp.proc.pid for r in records])
        fact('tool_called', bool(glob.glob(os.path.join(EV, 'mcp-*-calls.json'))))
        tool_updates = [m['params']['update'] for _, m in acp.updates
                        if ((m.get('params') or {}).get('update') or {}).get('sessionUpdate', '').startswith('tool_call')]
        fact('tool_call_updates', tool_updates[:6])
        scan_usage(acp)
        return 'result' in response and bool(records)
    finally:
        acp.close()


PERMISSIONS = []


def allow(message: dict, label: str):
    """Answer a permission request with its allow_once option (recorded); other requests are refused."""
    if message.get('method') != 'session/request_permission':
        return None
    PERMISSIONS.append({'label': label, 'request': message.get('params')})
    options = (message.get('params') or {}).get('options') or []
    chosen = next((o for o in options if o.get('kind') == 'allow_once'), None) or \
        next((o for o in options if str(o.get('kind', '')).startswith('allow')), None)
    fact(f'{label}.permission_request', message.get('params'))
    answer = {'outcome': {'outcome': 'selected', 'optionId': chosen['optionId']}} if chosen \
        else {'outcome': {'outcome': 'cancelled'}}
    fact(f'{label}.permission_answer', answer)
    return answer


def step_permission() -> bool:
    ok = True
    flags = help_text('acp', '--help') + help_text('--help')
    runs = [('default', ())] + ([('sandbox', ('--sandbox',))] if '--sandbox' in flags else [])
    fact('sandbox_flag_exists', len(runs) == 2)
    for label, extra in runs:
        cwd = project(f'permission-{label}')
        target = f'probe-{label}.txt'
        if os.path.exists(os.path.join(cwd, target)):
            os.remove(os.path.join(cwd, target))
        acp = Acp(f'permission-{label}', cwd, extra)
        acp.on_request = lambda message, label=label: allow(message, label)
        try:
            initialize(acp)
            session, _ = new_session(acp, cwd)
            before = len(PERMISSIONS)
            response = prompt(acp, session, f'Use your shell/terminal tool to run exactly this command in the current '
                                            f'directory: echo probe > {target}   Then reply with the single word done.')
            fact(f'{label}.permission_asked', len(PERMISSIONS) > before)
            fact(f'{label}.file_created', os.path.exists(os.path.join(cwd, target)))
            fact(f'{label}.tool_calls', [m['params']['update'] for _, m in acp.updates
                                         if ((m.get('params') or {}).get('update') or {}).get('sessionUpdate', '')
                                         .startswith('tool_call')][:6])
            scan_usage(acp)
            ok = ok and 'result' in response
        finally:
            acp.close()
    return ok


def step_cancel() -> bool:
    cwd = project('cancel')
    acp = Acp('cancel', cwd)
    try:
        initialize(acp)
        # A: cancel while text streams.
        session, _ = new_session(acp, cwd)
        began = time.time()
        slot = acp.start('session/prompt', {'sessionId': session, 'prompt': [{'type': 'text', 'text':
                         'Count from 1 to 300, writing each number as an English word, one per line.'}]})
        deadline = time.time() + 60
        while time.time() < deadline and 'agent_message_chunk' not in acp.kinds(began):
            time.sleep(0.2)
        fact('A.first_chunk_seconds', round(time.time() - began, 2))
        cancelled_at = time.time()
        acp.notify('session/cancel', {'sessionId': session})
        try:
            response = slot.get(timeout=60)
        except queue.Empty:
            response = {'error': {'code': 'timeout'}}
        fact('A.prompt_response_after_cancel', response)
        fact('A.seconds_cancel_to_response', round(time.time() - cancelled_at, 2))
        time.sleep(2.0)
        fact('A.updates_after_cancel', acp.kinds(cancelled_at))
        # B: cancel while a permission request is pending, then answer it "cancelled".
        session_b, _ = new_session(acp, cwd, switch=True)
        began = time.time()
        slot = acp.start('session/prompt', {'sessionId': session_b, 'prompt': [{'type': 'text', 'text':
                         'Use your shell/terminal tool to run exactly: sleep 30   Then reply with the word done.'}]})
        try:
            request = acp.requests.get(timeout=90)
        except queue.Empty:
            request = None
        fact('B.permission_request', request and request.get('params'))
        cancelled_at = time.time()
        acp.notify('session/cancel', {'sessionId': session_b})
        try:
            early = slot.get(timeout=10)
        except queue.Empty:
            early = None
        fact('B.prompt_resolved_before_permission_answer', early)
        if request is not None:
            acp.respond(request['id'], {'outcome': {'outcome': 'cancelled'}})
        try:
            response = early or slot.get(timeout=60)
        except queue.Empty:
            response = {'error': {'code': 'timeout'}}
        fact('B.prompt_response', response)
        fact('B.seconds_cancel_to_response', round(time.time() - cancelled_at, 2))
        time.sleep(2.0)
        fact('B.updates_after_cancel', [((m.get('params') or {}).get('update') or {}) for at, m in acp.updates
                                        if at >= cancelled_at][:10])
        follow = prompt(acp, session_b, 'Reply with the single word ok.', timeout=120)
        fact('B.next_prompt_after_cancel_works', 'result' in follow)
        scan_usage(acp)
        return 'result' in response
    finally:
        acp.close()


def transcripts(session_ids: list) -> dict:
    home = os.environ.get('HOME', '')
    bases = [os.path.join(home, '.gemini'), os.path.join(home, '.antigravity'),
             os.path.join(home, 'Library', 'Application Support', 'Antigravity')]
    found = {}
    for session in session_ids:
        for base in bases:
            for pattern in ('brain', '*/brain', '*/*/brain'):
                for brain in glob.glob(os.path.join(base, pattern, session)):
                    found.setdefault(session, []).append(brain)
    return found


def step_resume() -> bool:
    with open(os.path.join(EVROOT, 'mcp', 'session.json'), encoding='utf-8') as handle:
        earlier = json.load(handle)
    acp = Acp('resume', earlier['cwd'])
    acp.on_request = lambda message: allow(message, 'resume')
    ok = False
    try:
        init = initialize(acp)
        fact('loadSession', (init.get('agentCapabilities') or {}).get('loadSession'))
        began = time.time()
        response = acp.call('session/load', {'sessionId': earlier['sessionId'], 'cwd': earlier['cwd'],
                                             'mcpServers': mcp_servers(earlier['token'])}, timeout=120)
        fact('session_load', response)
        fact('replayed_update_kinds', acp.kinds(began))
        if 'result' in response:
            reply = prompt(acp, earlier['sessionId'], 'Reply with only the exact text the probe_echo tool returned '
                                                      'earlier in this conversation.')
            text = ''.join(((m['params']['update'].get('content') or {}).get('text') or '')
                           for at, m in acp.updates if at >= began and
                           ((m.get('params') or {}).get('update') or {}).get('sessionUpdate') == 'agent_message_chunk')
            fact('reply_mentions_earlier_tool_result', 'probe:hello-probe' in text)
            ok = 'result' in reply
        scan_usage(acp)
    finally:
        acp.close()
    ids = []
    for path in glob.glob(os.path.join(EVROOT, '*', '*.jsonl')):
        with open(path, encoding='utf-8') as handle:
            for line in handle:
                msg = json.loads(line).get('msg') or {}
                sid = (msg.get('result') or {}).get('sessionId') if isinstance(msg.get('result'), dict) else None
                if sid and sid not in ids:
                    ids.append(sid)
    found = transcripts(ids)
    fact('brain_dirs_for_probe_sessions', found)
    summary = {}
    for session, dirs in found.items():
        for brain in dirs:
            path = os.path.join(brain, '.system_generated', 'logs', 'transcript_full.jsonl')
            if not os.path.isfile(path):
                summary[brain] = 'no transcript_full.jsonl'
                continue
            shutil.copyfile(path, os.path.join(EV, f'transcript_full-{session}.jsonl'))
            keys, hits, lines = set(), [], 0
            with open(path, encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    lines += 1
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(entry, dict):
                        keys.update(entry)
                    for hit in usage_fields(entry):
                        if hit[0] not in [h[0] for h in hits]:
                            hits.append(hit)
            summary[brain] = {'lines': lines, 'top_keys': sorted(keys), 'usage_model_fields': hits[:60]}
    fact('transcript_full', summary)
    return ok


STEPS = {'preflight': step_preflight, 'caps': step_caps, 'mcp': step_mcp, 'permission': step_permission,
         'cancel': step_cancel, 'resume': step_resume}

if __name__ == '__main__':
    passed = STEPS[STEP]()
    print(f'PROBE {STEP}: {"facts recorded" if passed else "INCOMPLETE (see FACT lines and " + EV + ")"}', flush=True)
    sys.exit(0 if passed else 2)
