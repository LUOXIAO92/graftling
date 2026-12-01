"""Session v5 collection of an ``agy acp`` child (Google Antigravity) from its ACP traffic.

Each turn graftling runs becomes ``turn/start``, the prompt as ``user/message``, the agent's
thought and message chunks as ``assistant/message`` (reasoning and text blocks), each tool
call as ``tool/call`` and its final ``tool_call_update`` as ``tool/result``, and ``turn/end``.
The model the turn ran on (the one graftling selected, as agy's ``currentModelId`` names
it) is the message source; the ``session/prompt`` result's token usage is the last assistant
message's ``usage`` (input, cache reads, cache writes, output, reasoning, total) with agy's
own figures kept under ``native``.
Updates agy replays for ``session/load`` are already archived and are not collected again.
ACP carries no native timestamps, so event times are graftling's receipt times (``missing``).
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import time
from typing import Any, Mapping

from .archive import JsonlSessionStore, SessionArchive, archive_path
from .protocol import SESSION_FORMAT_VERSION

RUNTIME = 'antigravity'
PROVIDER = 'antigravity'
SOURCE = 'antigravity/acp/v1'
RECEIPT_TIME = [{'path': 'time', 'reason': 'ACP carries no native time; this is graftling\'s receipt time.'}]


def _now() -> int:
    """Now, in epoch milliseconds (graftling's receipt time)."""
    return int(time.time() * 1000)


def _text(content: Any) -> str:
    """The text of one ACP content block, or of a tool call's content list."""
    if isinstance(content, Mapping):
        if content.get('type') == 'text' and isinstance(content.get('text'), str):
            return content['text']
        if content.get('type') == 'content':
            return _text(content.get('content'))
        if content.get('type') == 'diff':
            return f"diff {content.get('path', '')}"
        return ''
    if isinstance(content, list):
        return '\n'.join(filter(None, (_text(item) for item in content)))
    return ''


def split_usage(native: Mapping[str, Any]) -> dict | None:
    """Session v5 usage from an ACP ``usage`` object; ``None`` without input and output counts.

    agy 1.5.20 reports input and cached reads disjoint (input + cached reads + output =
    ``totalTokens``; its ``thoughtTokens`` are part of output), as v5 keeps them, so each
    figure is copied under its v5 name unchanged.
    """
    if not isinstance(native, Mapping):
        return None
    given, output = native.get('inputTokens'), native.get('outputTokens')
    if type(given) is not int or type(output) is not int or given < 0 or output < 0:
        return None
    usage = {'inputTokens': given, 'outputTokens': output}
    for source, target in (('cachedReadTokens', 'cacheReadTokens'), ('cachedWriteTokens', 'cacheWriteTokens'),
                           ('thoughtTokens', 'reasoningTokens'), ('totalTokens', 'totalTokens')):
        if type(native.get(source)) is int and native[source] >= 0:
            usage[target] = native[source]
    return usage


class AcpArchive:
    """Collect one ``agy acp`` Session into the bound archive, one turn at a time."""

    def __init__(
        self,
        archive: SessionArchive,
        session: str,
        *,
        cwd: str,
        execution: str,
        extra_fields: Mapping[str, Any] | None = None,
    ) -> None:
        """Map the child Session's archive (an existing one is reused, never replaced)."""
        self.archive = archive
        self.session = session
        self.execution = execution
        self.key = archive.native_id(RUNTIME, session)
        header = {'version': SESSION_FORMAT_VERSION, 'id': self.key, 'createdAt': _now(), 'isSeeded': False,
                  'cwd': str(Path(cwd).resolve()),
                  'native': {'runtime': RUNTIME, 'sessionId': session, 'locator': 'header'}}
        if extra_fields is not None:
            header['extra_fields'] = deepcopy(dict(extra_fields))
        header['source'] = 'child'
        header['origin'] = 'subagent'
        path = archive_path(archive.root, self.key)
        if path.is_file():
            retained = JsonlSessionStore(path).header
            if retained.get('native', {}).get('sessionId') != session:
                raise ValueError('Antigravity archive identity does not match its Session.')
            header = retained
        archive.map_session(header)
        self.turns = 0
        self.turn: dict | None = None

    # -- the turn -----------------------------------------------------------

    def begin_turn(self, prompt: str, model: str | None) -> None:
        """Start collecting one turn: its prompt and the model it runs on."""
        self.turns += 1
        self.turn = {'key': f'{self.execution}/{self.turns}', 'prompt': prompt, 'model': model or 'unknown',
                     'at': _now(), 'items': []}

    def update(self, update: Mapping[str, Any]) -> None:
        """Keep one ``session/update`` of the running turn, in arrival order."""
        if self.turn is not None:
            self.turn['items'].append((_now(), deepcopy(dict(update))))

    def end_turn(self, reason: str, result: Mapping[str, Any] | None, *, error: str | None = None) -> None:
        """Publish the turn with agy's stop reason and ``session/prompt`` result (or its error)."""
        if self.turn is None:
            return
        self.turn.update(reason=reason, result=deepcopy(dict(result)) if result else None, error=error,
                         ended=_now())
        self._publish()
        self.turn = None

    def close(self) -> None:
        """Publish a turn that never ended (its process stopped) as aborted."""
        if self.turn is not None:
            self.end_turn('cancelled', None)

    # -- mapping ------------------------------------------------------------

    def _publish(self) -> None:
        """Append this turn's events after the archive's committed ones (archiving on only)."""
        store = self.archive.store(self.key)
        if store is None:
            return
        events = list(store.committed())
        number = sum(event['type'] == 'turn/start' for event in events)
        mapped = self._events(len(events), number)
        store.publish(events + mapped, source=SOURCE + '/' + self.execution, position=self.turns)

    def _events(self, seq: int, number: int) -> list[dict]:
        """The v5 events of the current turn, numbered from ``seq`` as turn ``number``."""
        turn = self.turn
        key, model = turn['key'], turn['model']
        out: list[dict] = []
        locator = [0]

        def add(
            kind: str,
            data: dict,
            at: int,
            *,
            surface: bool = False,
            record: Any = None,
        ) -> dict:
            """Append one event with its native locator and receipt-time note."""
            native = {'runtime': RUNTIME, 'sessionId': self.session, 'locator': f'{key}/{locator[0]}'}
            if record is not None:
                native['record'] = record
            locator[0] += 1
            event = {'type': kind, 'seq': seq + len(out), 'time': at, 'data': data, 'native': native,
                     'missing': deepcopy(RECEIPT_TIME)}
            if surface:
                event['surfaceOp'] = 'append'
            out.append(event)
            return event

        step = 0
        assistant: dict | None = None
        last_assistant: dict | None = None

        def flush() -> None:
            """Emit the assistant text and reasoning gathered since the last tool call."""
            nonlocal assistant, last_assistant, step
            if assistant is None:
                return
            content = [{'type': block['type'], 'text': block['text']} for block in assistant['blocks']]
            event = add('assistant/message', {
                'turn': number, 'step': step, 'stream': [],
                'message': {'id': f'{key}/assistant/{step}', 'role': 'assistant', 'content': content,
                            'source': {'kind': 'model', 'provider': PROVIDER, 'model': model}},
            }, assistant['at'], surface=True)
            last_assistant = event
            assistant = None

        add('turn/start', {'turn': number}, turn['at'])
        add('user/message', {'id': f'{key}/user', 'role': 'user', 'content': [{'type': 'text', 'text': turn['prompt']}],
                             'source': {'kind': 'user'}}, turn['at'], surface=True)
        calls: dict[str, dict] = {}
        for at, update in turn['items']:
            kind = update.get('sessionUpdate')
            if kind in ('agent_message_chunk', 'agent_thought_chunk'):
                text = _text(update.get('content'))
                block = 'text' if kind == 'agent_message_chunk' else 'reasoning'
                if assistant is None:
                    assistant = {'at': at, 'blocks': []}
                blocks = assistant['blocks']
                if blocks and blocks[-1]['type'] == block:
                    blocks[-1]['text'] += text
                else:
                    blocks.append({'type': block, 'text': text})
            elif kind == 'tool_call':
                flush()
                identity = str(update.get('toolCallId') or f'{key}/tool/{len(calls)}')
                calls[identity] = {'update': update, 'step': step}
                arguments = update.get('rawInput', {})
                add('tool/call', {'turn': number, 'step': step, 'callId': identity,
                                  'name': str(update.get('name') or update.get('title') or update.get('kind')
                                              or 'tool'),
                                  'arguments': json.dumps(arguments, ensure_ascii=False)}, at, record=update)
                step += 1
            elif kind == 'tool_call_update' and update.get('status') in ('completed', 'failed'):
                identity = str(update.get('toolCallId') or '')
                if identity not in calls or calls[identity].get('done'):
                    continue
                calls[identity]['done'] = True
                failed = update.get('status') == 'failed'
                text = _text(update.get('content')) or (json.dumps(update['rawOutput'], ensure_ascii=False)
                                                        if 'rawOutput' in update else '')
                message = {'id': f'{key}/tool-result/{identity}', 'role': 'tool',
                           'content': [{'type': 'text', 'text': text}],
                           'source': {'kind': 'tool', 'callId': identity}, 'toolCallId': identity}
                if failed:
                    message['isError'] = True
                add('tool/result', {'turn': number, 'step': calls[identity]['step'], 'message': message}, at,
                    surface=True, record=update)
        flush()
        result = turn.get('result') or {}
        usage = split_usage(result.get('usage'))
        if usage is not None:
            if last_assistant is None:
                last_assistant = add('assistant/message', {
                    'turn': number, 'step': step, 'stream': [],
                    'message': {'id': f'{key}/assistant/{step}', 'role': 'assistant', 'content': [],
                                'source': {'kind': 'model', 'provider': PROVIDER, 'model': model}},
                }, turn['ended'], surface=True)
            last_assistant['data']['usage'] = usage
            last_assistant['native']['record'] = {'usage': deepcopy(result['usage'])}
        reason = turn['reason']
        if turn.get('error'):
            end = {'kind': 'error', 'error': {'message': turn['error'], 'code': 'agy-acp'}}
        elif reason == 'cancelled':
            end = {'kind': 'aborted', 'reason': {'kind': 'interrupted'}}
        else:
            end = {'kind': 'stop' if reason == 'end_turn' else reason}
        add('turn/end', {'turn': number, 'reason': end}, turn['ended'], record={'stopReason': reason})
        return out
