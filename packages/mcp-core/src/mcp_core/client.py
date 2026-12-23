"""MCPClientHub with dynamic discovery, namespace/tool allowlists, correlation IDs & external registration."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4
import httpx
from core_security.http_tls import shared_ssl_context

from mcp_core.protocol import (
    METHOD_TOOLS_CALL,
    METHOD_TOOLS_LIST,
    JsonRpcRequest,
    JsonRpcResponse,
    ToolCallResult,
    ToolDefinition,
)
from mcp_core.server import MCPNamespaceServer

logger = logging.getLogger("mcp_core.client")


class MCPAccessDeniedError(PermissionError):
    """Raised when an agent attempts to access a disallowed MCP namespace or tool."""


class MCPClientHub:
    """
    Client gateway enforcing strict per-agent namespace & tool allowlists.
    Supports both remote Streamable HTTP MCP Hub endpoints and in-process
    `MCPNamespaceServer` mounts (handy for unit tests or embedded plugins),
    plus optional external HTTP/stdio MCP server descriptors.
    """

    def __init__(
        self,
        hub_base_url: str = "http://127.0.0.1:8005",
        *,
        timeout_s: float = 45.0,
    ) -> None:
        self.hub_base_url = hub_base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._local_servers: Dict[str, MCPNamespaceServer] = {}
        self._external_servers: Dict[str, Dict[str, Any]] = {}

    def mount_local(self, server: MCPNamespaceServer) -> None:
        """Mounts an in-process MCPNamespaceServer (used in tests or embedded hubs)."""
        self._local_servers[server.namespace] = server

    def register_external_server(
        self,
        name: str,
        *,
        transport: str,
        endpoint: str,
        allowed_tools: Optional[List[str]] = None,
    ) -> None:
        """Registers an optional external HTTP or stdio MCP server descriptor."""
        t = transport.strip().lower()
        if t not in ("http", "stdio"):
            raise ValueError(f"Unsupported MCP transport '{transport}'. Expected 'http' or 'stdio'.")
        self._external_servers[name.strip().lower()] = {
            "name": name,
            "transport": t,
            "endpoint": endpoint,
            "allowed_tools": list(allowed_tools or []),
        }

    def list_external_servers(self) -> List[Dict[str, Any]]:
        return list(self._external_servers.values())

    @staticmethod
    def _enforce_policy(
        namespace: str,
        tool_name: Optional[str],
        *,
        allowed_namespaces: Optional[Set[str]],
        allowed_tools: Optional[Set[str]],
    ) -> None:
        ns = namespace.strip().lower()
        if allowed_namespaces is not None and ns not in allowed_namespaces:
            raise MCPAccessDeniedError(
                f"Access denied: namespace '{ns}' is outside allowed namespaces {sorted(allowed_namespaces)}."
            )
        if tool_name is not None and allowed_tools is not None:
            fqn = f"{ns}.{tool_name}"
            if tool_name not in allowed_tools and fqn not in allowed_tools:
                raise MCPAccessDeniedError(
                    f"Access denied: tool '{fqn}' is outside allowed tools {sorted(allowed_tools)}."
                )

    def _rpc(
        self,
        namespace: str,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        correlation_id: Optional[str] = None,
    ) -> JsonRpcResponse:
        ns = namespace.strip().lower()
        corr_id = correlation_id or f"corr_{uuid4().hex[:10]}"
        req = JsonRpcRequest(id=uuid4().hex[:8], method=method, params=params or {})

        if ns in self._local_servers:
            return self._local_servers[ns].handle_jsonrpc(req, correlation_id=corr_id)

        url = f"{self.hub_base_url}/mcp/{ns}"
        headers = {"Content-Type": "application/json", "X-Correlation-ID": corr_id}
        with httpx.Client(verify=shared_ssl_context(), timeout=self.timeout_s, trust_env=False) as client:
            resp = client.post(url, json=req.model_dump(mode="json"), headers=headers)
            resp.raise_for_status()
            return JsonRpcResponse(**resp.json())

    def discover_tools(
        self,
        namespaces: List[str],
        *,
        allowed_namespaces: Optional[Set[str]] = None,
        allowed_tools: Optional[Set[str]] = None,
        correlation_id: Optional[str] = None,
    ) -> List[ToolDefinition]:
        """Dynamically discovers tools from one or more MCP namespaces respecting allowlists."""
        out: List[ToolDefinition] = []
        for ns in namespaces:
            self._enforce_policy(ns, None, allowed_namespaces=allowed_namespaces, allowed_tools=None)
            rpc_res = self._rpc(ns, METHOD_TOOLS_LIST, correlation_id=correlation_id)
            if rpc_res.error is not None:
                logger.warning("Failed discovering tools in '%s': %s", ns, rpc_res.error.message)
                continue
            raw_tools = (rpc_res.result or {}).get("tools") or []
            for raw in raw_tools:
                meta = raw.get("metadata") or {}
                tdef = ToolDefinition(
                    name=str(raw.get("name") or ""),
                    namespace=str(raw.get("namespace") or ns),
                    description=str(raw.get("description") or ""),
                    input_schema=raw.get("inputSchema") or {"type": "object", "properties": {}},
                    requires_confirm_token=bool(meta.get("requires_confirm_token", False)),
                    taint_output=str(meta.get("taint_output") or "trusted"),
                    read_only=bool(meta.get("read_only", False)),
                )
                if allowed_tools is not None:
                    fqn = f"{tdef.namespace}.{tdef.name}"
                    if tdef.name not in allowed_tools and fqn not in allowed_tools:
                        continue
                out.append(tdef)
        return out

    def call_tool(
        self,
        namespace: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        allowed_namespaces: Optional[Set[str]] = None,
        allowed_tools: Optional[Set[str]] = None,
        confirm_token: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> ToolCallResult:
        """Calls a namespaced MCP tool with strict allowlist enforcement and correlation propagation."""
        self._enforce_policy(
            namespace,
            tool_name,
            allowed_namespaces=allowed_namespaces,
            allowed_tools=allowed_tools,
        )
        corr_id = correlation_id or f"corr_{uuid4().hex[:10]}"
        params: Dict[str, Any] = {"name": tool_name, "arguments": dict(arguments or {})}
        if confirm_token:
            params["confirm_token"] = confirm_token

        rpc_res = self._rpc(namespace, METHOD_TOOLS_CALL, params=params, correlation_id=corr_id)
        if rpc_res.error is not None:
            return ToolCallResult(
                ok=False,
                namespace=namespace,
                tool=tool_name,
                error=rpc_res.error.message,
                text=rpc_res.error.message,
                correlation_id=corr_id,
            )
        return ToolCallResult(**(rpc_res.result or {"ok": False, "namespace": namespace, "tool": tool_name}))
