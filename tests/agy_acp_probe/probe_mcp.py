"""A tiny stdio MCP server the `agy acp` probe hands to ``session/new``.

Run as ``python3 -I probe_mcp.py <evidence directory>``. On start it writes
``mcp-<pid>.json`` there: its PID, its ancestors (PID and command, from ``ps``),
the NAMES of its environment variables and whether ``GRAFTLING_CONNECTION`` (or
``PROBE678_TOKEN``) arrived with the value the probe set. It never reads a file
outside the evidence directory. It offers one tool, ``probe_echo``.
Python 3.9 compatible: ``/usr/bin/python3`` on macOS runs it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

EVIDENCE = sys.argv[1]
WATCHED = ('GRAFTLING_CONNECTION', 'PROBE678_TOKEN')


def ancestors(pid: int) -> list:
    """(pid, command) from this process up to PID 1, read with ps."""
    chain = []
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        try:
            line = subprocess.run(['/bin/ps', '-o', 'ppid=,command=', '-p', str(pid)], capture_output=True,
                                  text=True, timeout=5).stdout.strip()
        except Exception as error:  # noqa: BLE001 - evidence only
            chain.append({'pid': pid, 'error': f'{type(error).__name__}: {error}'})
            break
        if not line:
            break
        parent, _, command = line.partition(' ')
        chain.append({'pid': pid, 'command': command.strip()[:300]})
        try:
            pid = int(parent)
        except ValueError:
            break
    return chain


def record(name: str, document: dict) -> None:
    with open(os.path.join(EVIDENCE, name), 'w', encoding='utf-8') as handle:
        json.dump(document, handle, indent=1)


START = {'pid': os.getpid(), 'ppid': os.getppid(), 'started': time.time(), 'cwd': os.getcwd(), 'argv': sys.argv,
         'env_names': sorted(os.environ),
         'watched': {name: os.environ.get(name) for name in WATCHED},
         'ancestors': ancestors(os.getpid())}
record(f'mcp-{os.getpid()}.json', START)
CALLS = []

TOOL = {'name': 'probe_echo', 'description': 'Echo the given text back, prefixed with probe678.',
        'inputSchema': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}}


def answer(message: dict):
    method = message.get('method')
    params = message.get('params') or {}
    if method == 'initialize':
        return {'protocolVersion': params.get('protocolVersion') or '2025-06-18',
                'capabilities': {'tools': {}}, 'serverInfo': {'name': 'probe678', 'version': '1'}}
    if method == 'tools/list':
        return {'tools': [TOOL]}
    if method == 'tools/call':
        text = str((params.get('arguments') or {}).get('text', ''))
        CALLS.append({'at': time.time(), 'params': params})
        record(f'mcp-{os.getpid()}-calls.json', {'calls': CALLS})
        return {'content': [{'type': 'text', 'text': f'probe678:{text}'}], 'isError': False}
    if method == 'ping':
        return {}
    return None


for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    try:
        message = json.loads(raw)
    except ValueError:
        continue
    if 'id' not in message or 'method' not in message:
        continue
    result = answer(message)
    if result is None:
        reply = {'jsonrpc': '2.0', 'id': message['id'], 'error': {'code': -32601, 'message': 'method not found'}}
    else:
        reply = {'jsonrpc': '2.0', 'id': message['id'], 'result': result}
    sys.stdout.write(json.dumps(reply) + '\n')
    sys.stdout.flush()
