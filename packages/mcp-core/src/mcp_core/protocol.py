"""Core MCP protocol models (JSON-RPC 2.0 over Streamable HTTP + SSE)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union
from uuid import uuid4
from pydantic import BaseModel, Field

METHOD_TOOLS_LIST = "tools/list"
METHOD_TOOLS_CALL = "tools/call"
METHOD_INITIALIZE = "initialize"
METHOD_PING = "ping"
NOTIFICATION_PREFIX = "notifications/"

# Standard JSON-RPC 2.0 error codes
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603

# Domain security/policy error codes
ERR_ACCESS_DENIED = -32001
ERR_CONFIRM_REQUIRED = -32002
ERR_TIMEOUT = -32003


class ToolDefinition(BaseModel):
    name: str
    namespace: str
    description: str
    input_schema: Dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})
    requires_confirm_token: bool = False
    taint_output: str = Field(default="trusted", description="trusted | untrusted")
    read_only: bool = False

    def to_mcp_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "namespace": self.namespace,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {"readOnlyHint": self.read_only},
            "metadata": {
                "requires_confirm_token": self.requires_confirm_token,
                "taint_output": self.taint_output,
                "read_only": self.read_only,
            },
        }


class ToolCallResult(BaseModel):
    ok: bool = True
    status: str = "completed"  # completed | failed | pending | running | awaiting_approval | cancelled
    namespace: str
    tool: str
    data: Any = None
    text: str = ""
    taint_level: str = "trusted"
    error: Optional[str] = None
    correlation_id: Optional[str] = None
    final_answer: bool = False  # the text already answers the request in full and must be shown unchanged


class MCPStreamEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"mcp_{uuid4().hex[:10]}")
    event_type: str  # tool_started | tool_completed | tool_failed | workflow_updated
    namespace: str
    tool: Optional[str] = None
    correlation_id: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class JsonRpcError(BaseModel):
    code: int
    message: str
    data: Optional[Any] = None


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: Optional[Union[str, int]] = None
    method: str
    params: Dict[str, Any] = Field(default_factory=dict)


class JsonRpcResponse(BaseModel):
    jsonrpc: str = "2.0"
    id: Optional[Union[str, int]] = None
    result: Optional[Any] = None
    error: Optional[JsonRpcError] = None
