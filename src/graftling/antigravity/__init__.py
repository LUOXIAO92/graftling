"""Google Antigravity as an interactive host (657) and as a managed child Runtime on ``agy acp`` (678).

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
    'AgentapiHandshake': ('graftling.antigravity.handshake', 'AgentapiHandshake'),
    'register_agentapi': ('graftling.antigravity.handshake', 'register_agentapi'),
    'run_sidecar': ('graftling.antigravity.handshake', 'run_sidecar'),
    'handshake_paths': ('graftling.antigravity.handshake', 'handshake_paths'),
    'lock_byte': ('graftling.antigravity.handshake', 'lock_byte'),
    'registration_command': ('graftling.antigravity.handshake', 'registration_command'),
    'registration_interpreter': ('graftling.antigravity.handshake', 'registration_interpreter'),
    'registration_script': ('graftling.antigravity.handshake', 'registration_script'),
    'remove_registration_script': ('graftling.antigravity.handshake', 'remove_registration_script'),
    'executable_problem': ('graftling.antigravity.push', 'executable_problem'),
    'temporary_directories': ('graftling.antigravity.push', 'temporary_directories'),
    'sidecar_id': ('graftling.antigravity.handshake', 'sidecar_id'),
    'sidecar_material': ('graftling.antigravity.handshake', 'sidecar_material'),
    'remove_sidecar': ('graftling.antigravity.handshake', 'remove_sidecar'),
    'default_gemini_config_dir': ('graftling.antigravity.handshake', 'default_gemini_config_dir'),
    'AntigravityDriver': ('graftling.antigravity.driver', 'AntigravityDriver'),
    'AntigravityExecution': ('graftling.antigravity.acp', 'AntigravityExecution'),
    'antigravity_child_driver': ('graftling.antigravity.driver', 'antigravity_child_driver'),
    'archive_conversation': ('graftling.antigravity.acp', 'archive_conversation'),
    'delete_conversation': ('graftling.antigravity.acp', 'delete_conversation'),
})

__all__ = ['AntigravityCalls', 'verify_hook_caller', 'antigravity_plugin', 'tool_target', 'AgentapiEnvironment',
           'NoticePush', 'AgentapiHandshake', 'register_agentapi', 'run_sidecar', 'handshake_paths', 'sidecar_id',
           'sidecar_material', 'remove_sidecar', 'default_gemini_config_dir', 'lock_byte', 'executable_problem',
           'temporary_directories', 'registration_command', 'registration_interpreter', 'registration_script',
           'remove_registration_script', 'AntigravityDriver', 'AntigravityExecution',
           'antigravity_child_driver', 'archive_conversation', 'delete_conversation']
