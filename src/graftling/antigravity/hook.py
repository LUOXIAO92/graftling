"""The hook command of an Antigravity host plugin: one hook event in, one decision out.

``python -m graftling.antigravity.hook --config <host configuration> [--plugin
<name>] [--server <key>] [--tool <name>]... <event>``, where ``<event>`` is
``SessionStart``, ``PreInvocation``, ``PreToolUse``, ``PostToolUse`` or ``Stop``. Antigravity
writes the event's JSON on stdin; this prints one JSON object on stdout and
exits 0. Only a call of this plugin's own server's tools is associated
(:func:`graftling.antigravity.tool_target`). When the authenticated host
accepts a ``PreToolUse`` ``prepare`` call, the hook answers
``{"decision": "allow"}`` if the reply omits ``decision``, or forwards a
controlled ``decision`` in ``("allow", "deny", "ask", "force_ask")`` (never
``"auto_approve"``) together with a non-empty string ``reason`` when present.
Any non-object reply, unsupported ``decision``, invalid ``reason`` type, or
host error fails closed with ``{"decision": "deny", "reason": ...}`` and a
diagnostic line on stderr. ``allow`` leaves the user's own approval rules in
force. Every other tool call gets ``allow`` (``{}`` after it), unchanged.

``SessionStart`` and ``PreInvocation`` ask the host whether to guide the
conversation to register ``agentapi`` (operation ``guide``); when it answers
with a text, the hook prints ``{"injectSteps": [{"systemMessage": <text>}]}``
(:func:`guidance`), else ``{}``. The outer ``systemMessage`` is an object
holding the text as ``systemMessage``, as Antigravity's hooks documentation
(protojson) requires; a plain string there is rejected.

The configuration names the host's ``channel_file`` and ``cwd``; a host such
as GraphTraj's passes its own configuration, plugin, server and tools.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from graftling.antigravity.host import managed_reason
from graftling.antigravity.plugin import HOOK_EVENTS, tool_target
from graftling.claude.host import REFUSAL_FILE, live_channel
from graftling.connection import connection_operation
from graftling.stdio import use_utf8_stdio
from graftling.tool import TOOL_NAME, AgentsError

# Documented PreToolUse decisions the hook may forward from an authenticated host.
# Never include 'auto_approve'.
PRE_TOOL_DECISIONS = ('allow', 'deny', 'ask', 'force_ask')


def subagent_of(event: dict) -> str | None:
    """The root or parent conversation when ``event`` comes from an Antigravity subagent, else ``None``.

    A ``rootConversationId`` that differs from ``conversationId``, or a non-empty
    ``parentConversationId``, marks one (spec D3; not in Antigravity's hook
    documentation, so a real run must confirm the names).
    """
    root, parent = event.get('rootConversationId'), event.get('parentConversationId')
    if root not in (None, '') and root != event.get('conversationId'):
        return str(root)
    return str(parent) if parent not in (None, '') else None


def working_directory(event: dict, project: Path) -> str:
    """The conversation's directory: its ``cwd``, else the first workspace inside ``project``, else the first one."""
    candidates = [event['cwd']] if isinstance(event.get('cwd'), str) else [
        path for path in event.get('workspacePaths') or [] if isinstance(path, str)]
    for path in candidates:
        if Path(path).resolve().is_relative_to(project.resolve()):
            return path
    return candidates[0] if candidates else ''


def missing_host(channel_file: Path) -> str:
    """Why no host answers: its recorded refusal, else that it is not running."""
    record = channel_file.parent.parent / REFUSAL_FILE
    try:
        reason = json.loads(record.read_text(encoding='utf-8'))
        return f"{reason['code']}: {reason['message']}"
    except (OSError, ValueError, KeyError, TypeError):
        return (f"The subagents host for this workspace is not running, so this call is not executed; see "
                f"{channel_file.parent.parent / 'host.log'}.")


def guidance(text: str) -> dict:
    """The hook output that adds ``text`` to the conversation as a system message step."""
    return {'injectSteps': [{'systemMessage': {'systemMessage': text}}]}


def handle(event_name: str, event: object, config: dict, plugin: str, server: str, tools: tuple[str, ...]) -> dict:
    """Return the hook's stdout document for one event."""
    pre = event_name == 'PreToolUse'
    quiet = {'decision': 'allow'} if pre else {}
    if not isinstance(event, dict):
        return {'decision': 'deny', 'reason': 'The hook input is not a JSON object.'} if pre else {}
    refused = managed_reason(os.environ)
    if refused is not None:
        # The host refuses such a caller too, where it can read the environment.
        reason = f'This hook command was not run by Antigravity itself: {refused}.'
        print(reason, file=sys.stderr)
        if refused.endswith('runs under a managed child Agent'):
            # A managed antigravity child (678) is an agy acp in the project, which loads the workspace plugin:
            # that plugin serves the parent's host, not the child. Step aside as for a tool this hook does not
            # target; the child's own MCP server judges its calls and agy's approval rules stay in force.
            return quiet
        return {'decision': 'deny', 'reason': reason} if pre else {}
    session = event.get('conversationId')
    if event_name in ('SessionStart', 'PreInvocation'):
        # agy gives a native subagent's conversation an empty lastUserInput in every hook (659); its start
        # and its PreToolUse (prompted, below) never make it the conversation the host serves, nor is it guided.
        prompted = event.get('lastUserInput') != ''
        documents = [{'operation': 'guide', 'session': session, 'prompted': prompted}]
        if event_name == 'SessionStart':
            documents.insert(0, {'operation': 'start', 'session': session, 'prompted': prompted})
        endpoint = live_channel(Path(config['channel_file']))
        try:
            if endpoint is None:
                raise AgentsError('host-unavailable', missing_host(Path(config['channel_file'])))
            replies = [connection_operation(endpoint['address'], document, authenticate=True)
                       for document in documents]
        except AgentsError as error:
            print(f'{error.code}: {error.message}', file=sys.stderr)
            return {}
        text = replies[-1].get('guide')
        return guidance(text) if isinstance(text, str) and text else {}
    if event_name == 'Stop':
        document = {'operation': 'stop', 'session': session}
    else:
        target = tool_target(event.get('toolCall'), plugin, server, tools)
        if target is None:
            return quiet
        tool, request = target
        if pre:
            document = {'operation': 'prepare', 'tool': tool, 'session': session,
                        'cwd': working_directory(event, Path(config['cwd'])), 'agent': subagent_of(event),
                        'request': request, 'prompted': event.get('lastUserInput') != ''}
        else:
            document = {'operation': 'end', 'tool': tool, 'session': session, 'request': request}
    channel_file = Path(config['channel_file'])
    endpoint = live_channel(channel_file)
    try:
        if endpoint is None:
            raise AgentsError('host-unavailable', missing_host(channel_file))
        reply = connection_operation(endpoint['address'], document, authenticate=True)
    except AgentsError as error:
        print(f'{error.code}: {error.message}', file=sys.stderr)
        return {'decision': 'deny', 'reason': error.message} if pre else {}
    if not pre:
        return quiet
    if not isinstance(reply, dict):
        message = f'The subagents host returned an invalid prepare reply ({type(reply).__name__}).'
        print(message, file=sys.stderr)
        return {'decision': 'deny', 'reason': message}
    reason = reply.get('reason')
    if reason is not None and not isinstance(reason, str):
        message = f'The subagents host returned an invalid prepare reason ({type(reason).__name__}).'
        print(message, file=sys.stderr)
        return {'decision': 'deny', 'reason': message}
    if 'decision' not in reply:
        return quiet
    decision = reply['decision']
    if not isinstance(decision, str) or decision not in PRE_TOOL_DECISIONS:
        message = (f'The subagents host returned an unsupported prepare decision ({type(decision).__name__}); '
                   f'expected one of: {", ".join(PRE_TOOL_DECISIONS)}.')
        print(message, file=sys.stderr)
        return {'decision': 'deny', 'reason': message}
    return {'decision': decision, 'reason': reason} if reason else {'decision': decision}


def main() -> None:
    """Read one hook event on stdin and print its decision; always exit 0."""
    use_utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('event', choices=HOOK_EVENTS)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--plugin', default='graftling')
    parser.add_argument('--server', default='graftling')
    parser.add_argument('--tool', action='append', default=[])
    options = parser.parse_args()
    try:
        event = json.loads(sys.stdin.read() or 'null')
    except ValueError:
        event = None
    try:
        config = json.loads(options.config.read_text(encoding='utf-8'))
        reply = handle(options.event, event, config, options.plugin, options.server, (TOOL_NAME, *options.tool))
    except Exception as error:  # noqa: BLE001 - a hook answers, it never crashes open
        reason = f'The graftling hook failed: {type(error).__name__}: {error}'
        print(reason, file=sys.stderr)
        reply = {'decision': 'deny', 'reason': reason} if options.event == 'PreToolUse' else {}
    sys.stdout.write(json.dumps(reply) + '\n')
    sys.stdout.flush()


if __name__ == '__main__':
    main()
