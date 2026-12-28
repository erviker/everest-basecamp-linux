"""AI hook integration, human-readable macro DSL, and built-in stdio MCP server."""

from .hooks import (
    AiActionPlan,
    AiDisplayKeyPlan,
    AiMacroPlan,
    AiRemapPlan,
    apply_action_plan,
    build_hook_payload,
    build_system_prompt,
    invoke_command_hook,
    invoke_openai_hook,
    parse_action_plan,
    request_ai_plan,
)
from .macro_dsl import (
    build_capability_schema,
    compile_macro_sequence,
    resolve_action_value,
    resolve_key_entry,
    text_to_macro_steps,
)
from .mcp_server import MCP_PROTOCOL_VERSION, handle_jsonrpc_message, serve_mcp_stdio

__all__ = [
    "AiActionPlan",
    "AiDisplayKeyPlan",
    "AiMacroPlan",
    "AiRemapPlan",
    "MCP_PROTOCOL_VERSION",
    "apply_action_plan",
    "build_capability_schema",
    "build_hook_payload",
    "build_system_prompt",
    "compile_macro_sequence",
    "handle_jsonrpc_message",
    "invoke_command_hook",
    "invoke_openai_hook",
    "parse_action_plan",
    "request_ai_plan",
    "resolve_action_value",
    "resolve_key_entry",
    "serve_mcp_stdio",
    "text_to_macro_steps",
]
