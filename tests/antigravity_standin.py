"""A STAND-IN for the Antigravity process that hosts a workspace plugin (657). Never Antigravity itself.

Run as ``python -P antigravity_standin.py <plugin directory>``. Like Antigravity,
it starts the plugin's stdio MCP server from ``mcp_config.json`` as its own child
and runs the plugin's ``hooks.json`` commands through the system shell with the
plugin directory as their working directory and the event JSON on stdin. The test
drives it with one JSON object per stdin line and reads one per stdout line:

- ``{"mcp": <message>}`` is written to the server; each server line comes back
  as ``{"mcp": <message>}``, and its end as ``{"server_closed": <code>}``;
- ``{"hook": <event>, "id", "input", "env"?, "command"?}`` runs that event's
  handler (or ``command``) and answers ``{"hook_result": id, "stdout", "stderr", "code"}``;
- ``{"spawn": [argv], "id", "env"?, "stderr", "cwd"?}`` starts ``argv`` as its own child (as Antigravity
  starts a managed Sidecar, 674), its stderr appended to the file ``stderr``, and answers
  ``{"spawned": id, "pid"}``; it is not waited for;
- ``{"close": true}`` closes the server's input.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading

plugin = Path(sys.argv[1])
server_entry = json.loads((plugin / 'mcp_config.json').read_text(encoding='utf-8'))['mcpServers']['graftling']
hooks = json.loads((plugin / 'hooks.json').read_text(encoding='utf-8'))['graftling']
lock = threading.Lock()


def emit(document: dict) -> None:
    """One line to the test."""
    with lock:
        sys.stdout.write(json.dumps(document) + '\n')
        sys.stdout.flush()


server = subprocess.Popen([server_entry['command'], *server_entry['args']], cwd=server_entry['cwd'],
                          env={**os.environ, **server_entry.get('env', {})}, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, encoding='utf-8')


def relay() -> None:
    """Hand every server line to the test, then its exit code."""
    for line in server.stdout:
        if line.strip():
            emit({'mcp': json.loads(line)})
    emit({'server_closed': server.wait()})


def run_hook(command: dict) -> None:
    """Run one handler as Antigravity does: system shell, plugin directory, JSON on stdin."""
    event = command['hook']
    handler = hooks[event][0] if event in ('SessionStart', 'PreInvocation', 'Stop') else hooks[event][0]['hooks'][0]
    done = subprocess.run(command.get('command') or handler['command'], shell=True, cwd=plugin,
                          input=json.dumps(command['input']), capture_output=True, text=True, encoding='utf-8',
                          env={**os.environ, **command.get('env', {})}, timeout=60)
    emit({'hook_result': command['id'], 'stdout': done.stdout, 'stderr': done.stderr, 'code': done.returncode})


threading.Thread(target=relay, daemon=True).start()
for line in sys.stdin:
    command = json.loads(line)
    if 'mcp' in command:
        server.stdin.write(json.dumps(command['mcp']) + '\n')
        server.stdin.flush()
    elif 'hook' in command:
        threading.Thread(target=run_hook, args=(command,)).start()
    elif 'spawn' in command:
        with open(command['stderr'], 'ab') as log:
            child = subprocess.Popen(command['spawn'], env={**os.environ, **command.get('env', {})},
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
                                     cwd=command.get('cwd'))
        emit({'spawned': command['id'], 'pid': child.pid})
    elif command.get('close'):
        server.stdin.close()
if not server.stdin.closed:
    server.stdin.close()
server.wait(60)
