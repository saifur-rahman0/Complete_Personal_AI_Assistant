"""Isolated MCPNamespaceServer with schema validation, confirm-token gates & progress callbacks."""

from __future__ import annotations

import inspect
import json
import logging
from typing import Any, Callable, Dict, List, Optional, Type
from pydantic import BaseModel, ValidationError

from mcp_core.protocol import (
    ERR_CONFIRM_REQUIRED,
    ERR_INTERNAL,
    ERR_INVALID_PARAMS,
    ERR_METHOD_NOT_FOUND,
    METHOD_INITIALIZE,
    METHOD_PING,
    METHOD_TOOLS_CALL,
    METHOD_TOOLS_LIST,
    JsonRpcError,
    JsonRpcRequest,
    JsonRpcResponse,
    MCPStreamEvent,
    ToolCallResult,
    ToolDefinition,
)

logger = logging.getLogger("mcp_core.server")

ConfirmTokenVerifier = Callable[[str, str, Dict[str, Any]], tuple[bool, str]]
EventCallback = Callable[[MCPStreamEvent], None]


def _format_tool_output_text(raw_out: Any) -> str:
    """Formats MCP tool outputs into clean, concise human-readable text for chat & agents."""
    if isinstance(raw_out, str):
        return raw_out
    if isinstance(raw_out, dict):
        explicit = raw_out.get("message") or raw_out.get("summary") or raw_out.get("result_summary")
        if explicit:
            return str(explicit)
        if isinstance(raw_out.get("formatted_context"), str) and raw_out["formatted_context"].strip():
            return raw_out["formatted_context"].strip()
        # Handle search_indexed_files payload cleanly (never dump raw JSON!)
        if isinstance(raw_out.get("results"), list) and (
            not raw_out["results"] or (isinstance(raw_out["results"][0], dict) and "file" in raw_out["results"][0])
        ):
            hits = raw_out["results"]
            if not hits:
                return f"No indexed files matched '{raw_out.get('query', '')}'."
            lines = [f"Found {len(hits)} indexed file(s):"]
            for h in hits[:8]:
                fobj = h.get("file") if isinstance(h, dict) else {}
                if not isinstance(fobj, dict):
                    continue
                fname = fobj.get("file_name") or "file"
                fpath = fobj.get("file_path") or ""
                chunk = " ".join(str(h.get("matched_chunk") or "").split())[:140]
                line = f"- {fname} ({fpath})"
                if chunk:
                    line += f" — {chunk}"
                lines.append(line)
            return "\n".join(lines)
        # Handle get_tier_documents payload
        if isinstance(raw_out.get("documents"), dict) and isinstance(raw_out.get("counts"), dict):
            counts = raw_out["counts"]
            docs = raw_out["documents"]
            lines = [
                f"Memory overview — Long-Term: {counts.get('long_term', 0)}, "
                f"Short-Term: {counts.get('short_term', 0)}, "
                f"Working: {counts.get('working', 0)}, "
                f"Archived: {counts.get('archival', 0)}."
            ]
            for key, label in (
                ("long_term", "Long-Term"),
                ("short_term", "Short-Term"),
                ("working", "Working"),
                ("archival", "Archived"),
            ):
                block = str(docs.get(key) or "").strip()
                if block:
                    preview = [ln.strip() for ln in block.splitlines() if ln.strip()][:3]
                    lines.append(f"{label}: " + "; ".join(p[:80] for p in preview))
            return "\n".join(lines)
        # Handle recall_memory payload with tier lists
        if any(isinstance(raw_out.get(k), list) for k in ("working", "short_term", "long_term", "archival")):
            sections = []
            for key, label in (
                ("long_term", "Long-Term"),
                ("short_term", "Short-Term"),
                ("working", "Working"),
                ("archival", "Archived"),
            ):
                items = raw_out.get(key) or []
                if isinstance(items, list) and items:
                    snippets = [
                        str(it.get("content") if isinstance(it, dict) else it).strip()[:90]
                        for it in items[:4]
                    ]
                    snippets = [s for s in snippets if s]
                    if snippets:
                        sections.append(f"{label} ({len(items)}): " + "; ".join(snippets))
            return "\n".join(sections) if sections else "No matching memories found."
        if raw_out.get("content"):
            tier = raw_out.get("tier")
            prefix = f"Saved ({tier}): " if tier else ""
            return f"{prefix}{raw_out['content']}"
        if raw_out.get("title"):
            st = raw_out.get("status")
            return f"{raw_out['title']}" + (f" [{st}]" if st else "")
        return json.dumps(raw_out, ensure_ascii=False)[:350]
    return str(raw_out)


class _RegisteredTool:
    def __init__(
        self,
        definition: ToolDefinition,
        handler: Callable[..., Any],
        args_model: Optional[Type[BaseModel]] = None,
    ) -> None:
        self.definition = definition
        self.handler = handler
        self.args_model = args_model


class MCPNamespaceServer:
    """
    Hosts an isolated domain MCP namespace (e.g. `filesystem`, `desktop`, `tasks`).
    Validates arguments with Pydantic, enforces optional confirm-token verification,
    attaches taint metadata, and emits structured progress events.
    """

    def __init__(
        self,
        namespace: str,
        *,
        description: str = "",
        confirm_verifier: Optional[ConfirmTokenVerifier] = None,
        on_event: Optional[EventCallback] = None,
    ) -> None:
        self.namespace = namespace.strip().lower()
        self.description = description
        self._confirm_verifier = confirm_verifier
        self._on_event = on_event
        self._tools: Dict[str, _RegisteredTool] = {}

    def register_tool(
        self,
        name: str,
        description: str,
        handler: Callable[..., Any],
        *,
        args_model: Optional[Type[BaseModel]] = None,
        input_schema: Optional[Dict[str, Any]] = None,
        requires_confirm_token: bool = False,
        taint_output: str = "trusted",
        read_only: bool = False,
    ) -> None:
        schema = input_schema or (
            args_model.model_json_schema()
            if args_model is not None
            else {"type": "object", "properties": {}}
        )
        definition = ToolDefinition(
            name=name,
            namespace=self.namespace,
            description=description,
            input_schema=schema,
            requires_confirm_token=requires_confirm_token,
            taint_output=taint_output,
            read_only=read_only,
        )
        self._tools[name] = _RegisteredTool(definition=definition, handler=handler, args_model=args_model)

    def list_tools(self) -> List[ToolDefinition]:
        return [t.definition for t in self._tools.values()]

    def _emit(
        self,
        event_type: str,
        *,
        tool: Optional[str] = None,
        correlation_id: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not self._on_event:
            return
        try:
            self._on_event(
                MCPStreamEvent(
                    event_type=event_type,
                    namespace=self.namespace,
                    tool=tool,
                    correlation_id=correlation_id,
                    payload=payload or {},
                )
            )
        except Exception as e:
            logger.debug("MCP event callback failed: %s", e)

    def handle_jsonrpc(
        self,
        req: JsonRpcRequest,
        *,
        correlation_id: Optional[str] = None,
    ) -> JsonRpcResponse:
        if req.jsonrpc != "2.0":
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(code=-32600, message="Invalid jsonrpc version; expected '2.0'."),
            )

        if req.method == METHOD_INITIALIZE:
            return JsonRpcResponse(
                id=req.id,
                result={
                    "protocolVersion": "2025-03-26",
                    "serverInfo": {"name": f"mcp-{self.namespace}", "version": "0.1.0"},
                    "capabilities": {"tools": {"listChanged": False}},
                },
            )

        if req.method == METHOD_PING:
            return JsonRpcResponse(id=req.id, result={})

        if req.method == METHOD_TOOLS_LIST:
            return JsonRpcResponse(
                id=req.id,
                result={"tools": [t.to_mcp_dict() for t in self.list_tools()]},
            )

        if req.method == METHOD_TOOLS_CALL:
            return self._handle_tool_call(req, correlation_id=correlation_id)

        return JsonRpcResponse(
            id=req.id,
            error=JsonRpcError(code=ERR_METHOD_NOT_FOUND, message=f"Method '{req.method}' not found."),
        )

    def _handle_tool_call(
        self,
        req: JsonRpcRequest,
        *,
        correlation_id: Optional[str] = None,
    ) -> JsonRpcResponse:
        tool_name = str(req.params.get("name") or "").strip()
        raw_args = req.params.get("arguments") or {}
        if not isinstance(raw_args, dict):
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(code=ERR_INVALID_PARAMS, message="'arguments' must be an object."),
            )

        entry = self._tools.get(tool_name)
        if not entry:
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(
                    code=ERR_METHOD_NOT_FOUND,
                    message=f"Tool '{tool_name}' not found in namespace '{self.namespace}'.",
                ),
            )

        # Enforce confirm-token gate for privileged/destructive tools
        if entry.definition.requires_confirm_token:
            token = str(req.params.get("confirm_token") or raw_args.get("confirm_token") or "").strip()
            if not token:
                return JsonRpcResponse(
                    id=req.id,
                    error=JsonRpcError(
                        code=ERR_CONFIRM_REQUIRED,
                        message=f"Tool '{self.namespace}.{tool_name}' requires a valid confirm_token.",
                    ),
                )
            if self._confirm_verifier is not None:
                ok, reason = self._confirm_verifier(token, tool_name, raw_args)
                if not ok:
                    return JsonRpcResponse(
                        id=req.id,
                        error=JsonRpcError(
                            code=ERR_CONFIRM_REQUIRED,
                            message=f"Confirm token rejected for '{self.namespace}.{tool_name}': {reason}",
                        ),
                    )

        validated_args: Any = raw_args
        if entry.args_model is not None:
            try:
                clean_args = {k: v for k, v in raw_args.items() if k != "confirm_token"}
                validated_args = entry.args_model(**clean_args)
            except ValidationError as ve:
                return JsonRpcResponse(
                    id=req.id,
                    error=JsonRpcError(
                        code=ERR_INVALID_PARAMS,
                        message=f"Invalid parameters for '{tool_name}'.",
                        data=ve.errors(include_url=False),
                    ),
                )

        self._emit("tool_started", tool=tool_name, correlation_id=correlation_id, payload={"keys": sorted(raw_args.keys())})
        try:
            sig = inspect.signature(entry.handler)
            kwargs: Dict[str, Any] = {}
            if "correlation_id" in sig.parameters:
                kwargs["correlation_id"] = correlation_id
            if entry.args_model is not None:
                raw_out = entry.handler(validated_args, **kwargs)
            else:
                raw_out = entry.handler(raw_args, **kwargs)

            if isinstance(raw_out, ToolCallResult):
                result_obj = raw_out.model_copy(
                    update={"namespace": self.namespace, "tool": tool_name, "correlation_id": correlation_id}
                )
                if entry.definition.taint_output == "untrusted":
                    result_obj.taint_level = "untrusted"
            else:
                text_val = _format_tool_output_text(raw_out)
                result_obj = ToolCallResult(
                    ok=True,
                    namespace=self.namespace,
                    tool=tool_name,
                    data=raw_out,
                    text=text_val[:2000],
                    taint_level=entry.definition.taint_output,
                    correlation_id=correlation_id,
                )
            self._emit("tool_completed", tool=tool_name, correlation_id=correlation_id, payload={"ok": result_obj.ok})
            result = result_obj.model_dump(mode="json")
            # The two fields every MCP client reads; the others are extras for this project's own agents.
            result["content"] = [{"type": "text", "text": result_obj.text or result_obj.error or ""}]
            result["isError"] = not result_obj.ok
            return JsonRpcResponse(id=req.id, result=result)
        except Exception as e:
            logger.warning("MCP tool '%s.%s' failed: %s", self.namespace, tool_name, e)
            self._emit("tool_failed", tool=tool_name, correlation_id=correlation_id, payload={"error": str(e)[:200]})
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(code=ERR_INTERNAL, message=str(e)),
            )
