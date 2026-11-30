"""A STAND-IN for Antigravity's ``agentapi`` command (670). Never agentapi itself.

A test copies this file as an executable ``#!`` script named ``agentapi`` into a
directory of its own. Each run appends one JSON line to ``calls.jsonl`` beside
that copy: ``argv`` (the arguments after the program) and ``env`` (every
``ANTIGRAVITY_*`` variable it received). A ``mode`` file beside it chooses the
outcome: absent or ``ok`` exits 0, ``fail`` exits 3 and ``hang`` sleeps for a
minute, so the caller's timeout ends it. With a ``digest`` file beside it, ``env`` holds
the SHA-256 hex digest of each value instead of the value (674's scan for the token).
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

here = Path(__file__).resolve().parent
digest = (here / 'digest').exists()
record = {'argv': sys.argv[1:], 'env': {name: hashlib.sha256(value.encode()).hexdigest() if digest else value
                                        for name, value in os.environ.items()
                                        if name.upper().startswith('ANTIGRAVITY_')}}
with (here / 'calls.jsonl').open('a', encoding='utf-8') as stream:
    stream.write(json.dumps(record) + '\n')
mode = (here / 'mode').read_text(encoding='utf-8').strip() if (here / 'mode').exists() else 'ok'
if mode == 'hang':
    time.sleep(60)
sys.exit(3 if mode == 'fail' else 0)
