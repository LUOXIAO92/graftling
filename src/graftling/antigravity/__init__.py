"""Google Antigravity as an interactive host only (657); never a child Runtime.

Public names are listed in ``PUBLIC_API.md`` section 1.3; submodules are internal.
"""
from graftling import _lazy_names

__getattr__ = _lazy_names({
    'AntigravityCalls': ('graftling.antigravity.host', 'AntigravityCalls'),
    'verify_hook_caller': ('graftling.antigravity.host', 'verify_hook_caller'),
    'antigravity_plugin': ('graftling.antigravity.plugin', 'antigravity_plugin'),
    'tool_target': ('graftling.antigravity.plugin', 'tool_target'),
    'AgentapiEnvironment': ('graftling.antigravity.push', 'AgentapiEnvironment'),
    'NoticePush': ('graftling.antigravity.push', 'NoticePush'),
})

__all__ = ['AntigravityCalls', 'verify_hook_caller', 'antigravity_plugin', 'tool_target', 'AgentapiEnvironment',
           'NoticePush']
