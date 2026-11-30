"""The Antigravity workspace plugin of a host, and which tool call names its MCP tools.

Antigravity's CLI (``agy``), 2.0 desktop app and IDE share one plugin layout
(``<project>/.agents/plugins/<plugin>/``: ``plugin.json``, ``mcp_config.json``,
``hooks.json``). Their documentation, not a run on this machine, is the source
of the names used here; ``docs/install/antigravity.md`` lists each such fact.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from typing import Iterable, Mapping

from graftling.tool import TOOL_NAME

# Antigravity's built-in tool through which a model calls an MCP tool that is not registered
# eagerly (arguments ServerName, ToolName, Arguments).
CALL_MCP_TOOL = 'call_mcp_tool'
# The field the agy CLI adds to every tool call's hook ``args`` (a one-line description of the call;
# seen in Task 659's real session) and that the MCP ``tools/call`` arguments do not carry. It is
# Antigravity's own, never a tool argument: it is dropped before matching and before dispatch.
TOOL_SUMMARY = 'toolSummary'
# The hook events the plugin registers, in the order Antigravity fires them. PreInvocation (before each
# model invocation) is named by Task 674's specification; no real run has shown it yet.
HOOK_EVENTS = ('SessionStart', 'PreInvocation', 'PreToolUse', 'PostToolUse', 'Stop')
_NAME = re.compile(r'[a-z0-9]+(-[a-z0-9]+)*')
_SERVER = re.compile(r'[A-Za-z0-9_-]+')


def server_names(plugin: str, server: str) -> tuple[str, str]:
    """Return the names Antigravity may give the plugin's MCP server ``server``.

    Its documentation names a plugin's server ``<plugin>_<server>``; the plain
    key is kept as well in case a surface does not add the plugin's name.
    """
    return f'{plugin}_{server}', server


def tool_target(tool_call: object, plugin: str, server: str, tools: Iterable[str] = (TOOL_NAME,)) -> tuple[str, object] | None:
    """Return ``(tool, arguments)`` when a hook's ``toolCall`` calls one of ``tools`` on this plugin's server.

    Parameters
    ----------
    tool_call
        The hook input's ``toolCall`` (``{"name", "args"}``).
    plugin, server
        The plugin's name and its ``mcp_config.json`` key of the server.
    tools
        The tool names that server serves.

    Returns
    -------
    The tool name and the arguments the MCP ``tools/call`` will carry, or
    ``None`` for any other call: another server's tool of the same name, an
    unrelated tool, or a malformed call. Two forms match exactly:
    ``mcp_<server name>_<tool>`` and ``call_mcp_tool`` with ``ServerName`` and
    ``ToolName``, where the server name is either form of :func:`server_names`.
    ``Arguments`` given as JSON text are parsed. Antigravity's own
    ``toolSummary`` (:data:`TOOL_SUMMARY`) is not part of the returned arguments.
    """
    if not isinstance(tool_call, Mapping) or not isinstance(tool_call.get('name'), str):
        return None
    name, args, names, tools = tool_call['name'], tool_call.get('args'), server_names(plugin, server), tuple(tools)
    for tool in tools:
        if name in (f'mcp_{each}_{tool}' for each in names):
            return tool, without_summary(args)
    if name != CALL_MCP_TOOL or not isinstance(args, Mapping):
        return None
    if args.get('ServerName') not in names or args.get('ToolName') not in tools:
        return None
    arguments = args.get('Arguments')
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    return args['ToolName'], without_summary(arguments)


def without_summary(arguments: object) -> object:
    """``arguments`` without Antigravity's own top-level ``toolSummary``; anything else unchanged."""
    if isinstance(arguments, Mapping) and TOOL_SUMMARY in arguments:
        return {key: value for key, value in arguments.items() if key != TOOL_SUMMARY}
    return arguments


def tool_matcher(plugin: str, server: str, tools: Iterable[str]) -> str:
    """The ``PreToolUse``/``PostToolUse`` matcher: every name :func:`tool_target` can match, and nothing broader."""
    names = [f'mcp_{each}_{tool}' for tool in tools for each in server_names(plugin, server)]
    return '|'.join([*names, CALL_MCP_TOOL])


def shell_command(argv: list[str]) -> str:
    """Quote ``argv`` for the system shell Antigravity runs a hook command with."""
    return subprocess.list2cmdline(argv) if sys.platform == 'win32' else shlex.join(argv)


def antigravity_plugin(
    directory: Path,
    name: str,
    description: str,
    server_entry: Mapping[str, object],
    hook_argv: list[str],
    *,
    server: str = 'graftling',
    tools: Iterable[str] = (),
) -> dict[str, object]:
    """Return a host plugin's files, keyed by absolute path; nothing is written.

    ``plugin.json``, ``mcp_config.json``, ``hooks.json`` and, on POSIX, the text of
    ``register_agentapi.py`` (:mod:`graftling.antigravity.register_script`), the
    standard-library-only agentapi registration the hooks guide a conversation to run.

    Parameters
    ----------
    directory
        The plugin directory, normally ``<project>/.agents/plugins/<name>``.
    name, description
        ``plugin.json``'s fields; ``name`` is lowercase kebab-case.
    server_entry
        The ``mcp_config.json`` entry that starts the host (``command``, ``args``,
        optional ``cwd`` and ``env``). Each served tool is registered eagerly, so
        the model sees it as ``mcp_<server name>_<tool>``.
    hook_argv
        The hook command; each event's handler runs it with the event name added.
    server
        The ``mcp_config.json`` key of the server.
    tools
        Tools served beside ``TOOL_NAME`` on that server.

    Raises
    ------
    ValueError
        A plugin name that is not kebab-case, a server or tool name that is not
        letters, digits, ``_`` or ``-``, a repeated tool, or ``TOOL_NAME`` in ``tools``.
    """
    served = (TOOL_NAME, *tools)
    if not _NAME.fullmatch(name) or not _SERVER.fullmatch(server):
        raise ValueError(f'Invalid plugin name {name!r} or server name {server!r}.')
    if len(set(served)) != len(served) or not all(_SERVER.fullmatch(tool) for tool in served):
        raise ValueError(f'Invalid or repeated tool names: {list(served)!r}.')
    directory = Path(os.path.abspath(directory))

    def handler(event: str) -> dict:
        return {'type': 'command', 'command': shell_command([*hook_argv, event]), 'timeout': 30}

    matcher = tool_matcher(name, server, served)
    files = {
        str(directory / 'plugin.json'): {'name': name, 'description': description},
        str(directory / 'mcp_config.json'): {'mcpServers': {server: {
            **server_entry, 'tools': {tool: {'eager': True} for tool in served}}}},
        str(directory / 'hooks.json'): {name: {
            'SessionStart': [handler('SessionStart')],
            'PreInvocation': [handler('PreInvocation')],
            'PreToolUse': [{'matcher': matcher, 'hooks': [handler('PreToolUse')]}],
            'PostToolUse': [{'matcher': matcher, 'hooks': [handler('PostToolUse')]}],
            'Stop': [handler('Stop')],
        }},
    }
    if os.name != 'nt':
        # The stdlib-only agentapi registration the hooks guide a conversation to run (674).
        from .handshake import SCRIPT_NAME, registration_script
        files[str(directory / SCRIPT_NAME)] = registration_script()
    return files
