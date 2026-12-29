"""Minimal MCP (Model Context Protocol) client for stdio servers.

Config format is the same as Claude Desktop / Claude Code:
    {"mcpServers": {"playwright": {"command": "npx", "args": ["@playwright/mcp@latest"], "env": {}}}}
Global servers: ~/.freecode/mcp.json (started automatically).
Project servers: <project>/.mcp.json or <project>/.freecode/mcp.json (started only after you approve them).
"""
from __future__ import annotations

import atexit
import itertools
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import HOME_DIR, IS_WINDOWS, TMP_DIR, ensure_dirs
from .shell import Shell
from .tools.base import Tool, ToolError, ToolResult

PROTOCOL_VERSION = "2025-06-18"


class MCPError(Exception):
    pass


class MCPServer:
    def __init__(self, name: str, spec: Dict[str, Any], cwd: Path, origin: str):
        self.name = name
        self.spec = spec
        self.cwd = cwd
        self.origin = origin
        self.proc: Optional[subprocess.Popen] = None
        self.tools: List[Dict[str, Any]] = []
        self.status = "stopped"
        self._ids = itertools.count(1)
        self._pending: Dict[int, Tuple[threading.Event, Dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()

    # ------------------------------------------------------------------ lifecycle
    def start(self, timeout: float = 90.0) -> None:
        if self.spec.get("url") and not self.spec.get("command"):
            self.status = "unsupported (only stdio servers are supported)"
            return
        command = self.spec.get("command")
        if not command:
            self.status = "error: no command"
            return
        exe = shutil.which(command) or command
        args = [str(a) for a in (self.spec.get("args") or [])]
        env = dict(os.environ)
        env.update({k: str(v) for k, v in (self.spec.get("env") or {}).items()})
        ensure_dirs()
        err_log = open(TMP_DIR / f"mcp_{re.sub(r'[^A-Za-z0-9_-]', '_', self.name)}.log", "wb")
        kwargs: Dict[str, Any] = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err_log,
                                      cwd=str(self.spec.get("cwd") or self.cwd), env=env)
        if IS_WINDOWS:
            kwargs["creationflags"] = 0x08000000 | 0x00000200  # no window, own process group
        else:
            kwargs["start_new_session"] = True
        self.status = "starting"
        try:
            self.proc = subprocess.Popen([exe] + args, **kwargs)
        except OSError as e:
            self.status = f"error: cannot start {command}: {e}"
            return
        threading.Thread(target=self._reader, daemon=True).start()
        try:
            self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                        "clientInfo": {"name": "freecode", "version": "1.0"}}, timeout=timeout)
            self.notify("notifications/initialized", {})
            tools: List[Dict[str, Any]] = []
            cursor = None
            for _ in range(20):
                res = self.request("tools/list", {"cursor": cursor} if cursor else {}, timeout=60)
                tools += res.get("tools") or []
                cursor = res.get("nextCursor")
                if not cursor:
                    break
            self.tools = tools
            self.status = "ready"
        except (MCPError, OSError) as e:
            self.status = f"error: {e}"
            self.stop()

    def stop(self) -> None:
        if self.proc is not None:
            Shell.kill_tree(self.proc)
            self.proc = None
        if self.status in ("ready", "starting"):
            self.status = "stopped"

    # ------------------------------------------------------------------ JSON-RPC
    def _send(self, msg: Dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise MCPError("server is not running")
        data = (json.dumps(msg) + "\n").encode("utf-8")
        with self._write_lock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise MCPError(f"server pipe closed: {e}")

    def notify(self, method: str, params: Dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: Dict[str, Any], timeout: float = 120.0) -> Dict[str, Any]:
        rid = next(self._ids)
        ev = threading.Event()
        box: Dict[str, Any] = {}
        with self._lock:
            self._pending[rid] = (ev, box)
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if not ev.wait(timeout):
            with self._lock:
                self._pending.pop(rid, None)
            raise MCPError(f"{method} timed out after {int(timeout)}s")
        if "error" in box:
            err = box["error"]
            raise MCPError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
        return box.get("result") or {}

    def _reader(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "id" in msg and ("result" in msg or "error" in msg) and "method" not in msg:
                with self._lock:
                    slot = self._pending.pop(msg["id"], None)
                if slot:
                    slot[1].update(msg)
                    slot[0].set()
            elif "method" in msg and "id" in msg:
                # server -> client request (ping, roots/list, sampling...): answer minimally
                if msg["method"] == "ping":
                    reply = {"jsonrpc": "2.0", "id": msg["id"], "result": {}}
                elif msg["method"] == "roots/list":
                    reply = {"jsonrpc": "2.0", "id": msg["id"],
                             "result": {"roots": [{"uri": Path(self.cwd).resolve().as_uri(), "name": "project"}]}}
                else:
                    reply = {"jsonrpc": "2.0", "id": msg["id"],
                             "error": {"code": -32601, "message": "Method not supported by FreeCode"}}
                try:
                    self._send(reply)
                except MCPError:
                    pass
        # process ended: fail all waiters
        with self._lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for ev, box in pending:
            box["error"] = {"message": "server exited"}
            ev.set()
        if self.status == "ready":
            self.status = "exited"

    def call_tool(self, name: str, arguments: Dict[str, Any], timeout: float = 300.0) -> Tuple[str, bool]:
        res = self.request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        parts = []
        for c in res.get("content") or []:
            t = c.get("type")
            if t == "text":
                parts.append(c.get("text", ""))
            elif t == "image":
                parts.append(f"[image returned ({c.get('mimeType', 'image')}), not shown]")
            elif t == "resource":
                r = c.get("resource") or {}
                parts.append(r.get("text") or f"[resource {r.get('uri', '')}]")
            else:
                parts.append(json.dumps(c)[:2000])
        if not parts and res.get("structuredContent") is not None:
            parts.append(json.dumps(res["structuredContent"], indent=1)[:20000])
        return "\n".join(parts) or "(no output)", bool(res.get("isError"))


# ----------------------------------------------------------------------------- tool wrapper

def _clean_schema(schema: Any) -> Dict[str, Any]:
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    s = {k: v for k, v in schema.items() if k not in ("$schema", "$id", "title")}
    s.setdefault("type", "object")
    if s.get("type") == "object":
        s.setdefault("properties", {})
    return s


def _tool_name(server: str, tool: str) -> str:
    name = f"mcp__{server}__{tool}"
    name = re.sub(r"[^A-Za-z0-9_-]", "_", name)
    return name[:64]


class MCPTool(Tool):
    def __init__(self, server: MCPServer, spec: Dict[str, Any]):
        self.server = server
        self.remote_name = spec.get("name", "")
        self.name = _tool_name(server.name, self.remote_name)
        desc = (spec.get("description") or "").strip()
        self.description = f"[MCP server '{server.name}'] {desc}"[:1200]
        self.parameters = _clean_schema(spec.get("inputSchema"))
        ann = spec.get("annotations") or {}
        self.category = "read" if ann.get("readOnlyHint") else "mcp"

    def title(self, args):
        brief = json.dumps(args, ensure_ascii=False)
        if len(brief) > 100:
            brief = brief[:97] + "..."
        return f"MCP {self.server.name}.{self.remote_name}({brief})"

    def preview(self, args, ctx):
        return ("command", json.dumps(args, indent=1, ensure_ascii=False)[:3000],
                f"MCP tool {self.server.name}.{self.remote_name}")

    def run(self, args, ctx):
        if self.server.status != "ready":
            raise ToolError(f"MCP server '{self.server.name}' is not running ({self.server.status})")
        try:
            text, is_err = self.server.call_tool(self.remote_name, args)
        except MCPError as e:
            raise ToolError(f"MCP call failed: {e}")
        return ToolResult(text, is_error=is_err, summary=("error" if is_err else f"{len(text)} chars"))


# ----------------------------------------------------------------------------- manager

def _read_config(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if servers is None and isinstance(data, dict) and "servers" in data:
        servers = data["servers"]
    return {k: v for k, v in (servers or {}).items() if isinstance(v, dict) and not v.get("disabled")}


class MCPManager:
    def __init__(self, cwd: Path):
        self.cwd = cwd
        self.servers: Dict[str, MCPServer] = {}
        atexit.register(self.stop_all)

    def global_config(self) -> Dict[str, Any]:
        return _read_config(HOME_DIR / "mcp.json")

    def project_config(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for p in (self.cwd / ".mcp.json", self.cwd / ".freecode" / "mcp.json"):
            out.update(_read_config(p))
        return out

    def start(self, configs: Dict[str, Tuple[Dict[str, Any], str]], on_ready) -> None:
        """Start servers in background threads; on_ready(server) is called when each is ready."""
        for name, (spec, origin) in configs.items():
            if name in self.servers and self.servers[name].status in ("ready", "starting"):
                continue
            srv = MCPServer(name, spec, self.cwd, origin)
            self.servers[name] = srv

            def run(s: MCPServer = srv) -> None:
                s.start()
                try:
                    on_ready(s)
                except Exception:
                    pass
            threading.Thread(target=run, daemon=True).start()

    def tools(self) -> Dict[str, Tool]:
        out: Dict[str, Tool] = {}
        for srv in self.servers.values():
            if srv.status == "ready":
                for t in srv.tools:
                    tool = MCPTool(srv, t)
                    out[tool.name] = tool
        return out

    def stop_all(self) -> None:
        for s in self.servers.values():
            try:
                s.stop()
            except Exception:
                pass
