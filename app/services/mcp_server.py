"""
MCP Server Service
Model Context Protocol Server implementation
"""

import os
import asyncio
import logging
import json
from typing import Dict, List, Any, Optional, Callable
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)


class MCPMethod(Enum):
    INITIALIZE = "initialize"
    TOOLS_LIST = "tools/list"
    TOOLS_CALL = "tools/call"
    RESOURCES_LIST = "resources/list"
    RESOURCES_READ = "resources/read"
    PROMPTS_LIST = "prompts/list"
    PROMPTS_GET = "prompts/get"


@dataclass
class MCPTool:
    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: Optional[Callable] = None


@dataclass
class MCPResource:
    uri: str
    name: str
    description: str
    mime_type: str = "text/plain"


@dataclass
class MCPPrompt:
    name: str
    description: str
    arguments: List[Dict[str, str]]


class MCPServer:
    def __init__(self, terminal_manager=None, browser_manager=None, file_manager=None):
        # FIX #2: receive shared managers so tools reuse existing state/sessions
        self.terminal_manager = terminal_manager
        self.browser_manager = browser_manager
        self.file_manager = file_manager
        self.tools: Dict[str, MCPTool] = {}
        self.resources: Dict[str, MCPResource] = {}
        self.prompts: Dict[str, MCPPrompt] = {}
        self._running = False
        self._rpc_task: Optional[asyncio.Task] = None
        self._server = None
        self._initialize_tools()

    def _initialize_tools(self):
        self.tools = {
            "terminal_execute": MCPTool(
                name="terminal_execute",
                description="Execute a command in the terminal",
                input_schema={
                    "type": "object",
                    "properties": {
                        "command": {"type": "string"},
                        "timeout": {"type": "number", "default": 30},
                    },
                    "required": ["command"],
                },
            ),
            "file_read": MCPTool(
                name="file_read",
                description="Read contents of a file",
                input_schema={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            ),
            "file_write": MCPTool(
                name="file_write",
                description="Write content to a file",
                input_schema={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
            ),
            "browser_navigate": MCPTool(
                name="browser_navigate",
                description="Navigate browser to a URL",
                input_schema={
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
            ),
            "browser_screenshot": MCPTool(
                name="browser_screenshot",
                description="Take a screenshot of the browser",
                input_schema={
                    "type": "object",
                    "properties": {"full_page": {"type": "boolean", "default": False}},
                },
            ),
            "browser_click": MCPTool(
                name="browser_click",
                description="Click an element in the browser",
                input_schema={
                    "type": "object",
                    "properties": {"selector": {"type": "string"}},
                    "required": ["selector"],
                },
            ),
            "browser_type": MCPTool(
                name="browser_type",
                description="Type text into an element",
                input_schema={
                    "type": "object",
                    "properties": {
                        "selector": {"type": "string"},
                        "text": {"type": "string"},
                    },
                    "required": ["selector", "text"],
                },
            ),
            "search_web": MCPTool(
                name="search_web",
                description="Search the web for information",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
            ),
            "download_file": MCPTool(
                name="download_file",
                description="Download a file from URL",
                input_schema={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        "destination": {"type": "string"},
                    },
                    "required": ["url"],
                },
            ),
            "image_process": MCPTool(
                name="image_process",
                description="Process an image (remove background, resize, etc.)",
                input_schema={
                    "type": "object",
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": ["rmbg", "resize", "crop"],
                        },
                        "input_path": {"type": "string"},
                        "output_path": {"type": "string"},
                        "params": {"type": "object"},
                    },
                    "required": ["operation", "input_path"],
                },
            ),
            "run_python": MCPTool(
                name="run_python",
                description="Execute Python code",
                input_schema={
                    "type": "object",
                    "properties": {
                        "code": {"type": "string"},
                        "timeout": {"type": "number", "default": 30},
                    },
                    "required": ["code"],
                },
            ),
            "git_operation": MCPTool(
                name="git_operation",
                description="Perform git operations",
                input_schema={
                    "type": "object",
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": ["clone", "pull", "push", "commit", "status"],
                        },
                        "repo_url": {"type": "string"},
                        "path": {"type": "string"},
                        "message": {"type": "string"},
                    },
                    "required": ["operation"],
                },
            ),
        }

        self.resources = {
            "file://home": MCPResource(
                uri="file://home",
                name="home_directory",
                description="Access to home directory files",
            ),
            "config://env": MCPResource(
                uri="config://env",
                name="environment_variables",
                description="Access to environment configuration",
            ),
        }

        self.prompts = {
            "code_review": MCPPrompt(
                name="code_review",
                description="Review code for issues and improvements",
                arguments=[
                    {"name": "language", "description": "Programming language"},
                    {"name": "code", "description": "Code to review"},
                ],
            ),
            "debug_helper": MCPPrompt(
                name="debug_helper",
                description="Help debug an error",
                arguments=[
                    {"name": "error", "description": "Error message"},
                    {"name": "context", "description": "Additional context"},
                ],
            ),
        }

    async def start(self):
        self._running = True
        logger.info("MCP Server started")

    async def stop(self):
        self._running = False
        if self._rpc_task:
            self._rpc_task.cancel()
            try:
                await self._rpc_task
            except asyncio.CancelledError:
                pass
        logger.info("MCP Server stopped")

    async def handle_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        method = request.get("method")
        params = request.get("params", {})
        request_id = request.get("id")

        try:
            if method == "initialize":
                result = await self._handle_initialize(params)
            elif method == "tools/list":
                result = await self._handle_tools_list(params)
            elif method == "tools/call":
                result = await self._handle_tools_call(params)
            elif method == "resources/list":
                result = await self._handle_resources_list(params)
            elif method == "resources/read":
                result = await self._handle_resources_read(params)
            elif method == "prompts/list":
                result = await self._handle_prompts_list(params)
            elif method == "prompts/get":
                result = await self._handle_prompts_get(params)
            else:
                result = {"error": f"Unknown method: {method}"}

            return {"jsonrpc": "2.0", "id": request_id, "result": result}

        except Exception as e:
            logger.error(f"MCP request error: {e}")
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32603, "message": str(e)},
            }

    async def _handle_initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {"listChanged": True},
                "resources": {"subscribe": True, "listChanged": True},
                "prompts": {"listChanged": True},
            },
            "serverInfo": {"name": "manus-clone-mcp", "version": "2.0.28"},
        }

    async def _handle_tools_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        tools = []
        for name, tool in self.tools.items():
            tools.append(
                {
                    "name": tool.name,
                    "description": tool.description,
                    "inputSchema": tool.input_schema,
                }
            )
        return {"tools": tools}

    async def _handle_tools_call(self, params: Dict[str, Any]) -> Dict[str, Any]:
        tool_name = params.get("name")
        tool_args = params.get("arguments", {})

        tool = self.tools.get(tool_name)
        if not tool:
            raise ValueError(f"Unknown tool: {tool_name}")

        result = await self._execute_tool(tool_name, tool_args)

        return {
            "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
            "isError": result.get("isError", False),
        }

    async def _execute_tool(
        self, tool_name: str, args: Dict[str, Any]
    ) -> Dict[str, Any]:
        # FIX #2: use shared managers injected via __init__ — no new instances
        tm = self.terminal_manager
        bm = self.browser_manager
        fm = self.file_manager

        try:
            if tool_name == "terminal_execute":
                if tm is None:
                    return {"error": "terminal_manager not injected", "isError": True}
                term_id = tm.create_terminal()
                tm.write_to_terminal(term_id, args.get("command", "") + "\n")
                await asyncio.sleep(min(args.get("timeout", 5), 30))
                output = await tm.read_output_async(term_id)
                tm.close_terminal(term_id)
                return {"output": output}

            elif tool_name == "file_read":
                from pathlib import Path
                path = Path(args.get("path", ""))
                if path.exists():
                    return {"content": path.read_text(errors="replace")}
                return {"error": "File not found", "isError": True}

            elif tool_name == "file_write":
                from pathlib import Path
                path = Path(args.get("path", ""))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(args.get("content", ""))
                return {"success": True, "path": str(path)}

            elif tool_name == "browser_navigate":
                if bm is None:
                    return {"error": "browser_manager not injected", "isError": True}
                result = await bm.navigate(args.get("url", ""))
                return result

            elif tool_name == "browser_screenshot":
                if bm is None:
                    return {"error": "browser_manager not injected", "isError": True}
                result = await bm.execute_action(
                    "screenshot", {"full_page": args.get("full_page", False)}
                )
                return result

            elif tool_name == "browser_click":
                if bm is None:
                    return {"error": "browser_manager not injected", "isError": True}
                result = await bm.execute_action(
                    "click", {"selector": args.get("selector", "")}
                )
                return result

            elif tool_name == "browser_type":
                if bm is None:
                    return {"error": "browser_manager not injected", "isError": True}
                result = await bm.execute_action(
                    "type",
                    {"selector": args.get("selector", ""), "text": args.get("text", "")},
                )
                return result

            elif tool_name == "run_python":
                import io
                from contextlib import redirect_stdout, redirect_stderr

                code = args.get("code", "")
                stdout_capture = io.StringIO()
                stderr_capture = io.StringIO()
                exec_globals = {}
                exec_locals = {}

                try:
                    with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
                        exec(code, exec_globals, exec_locals)
                    return {
                        "stdout": stdout_capture.getvalue(),
                        "stderr": stderr_capture.getvalue(),
                        "result": exec_locals.get("result"),
                    }
                except Exception as e:
                    return {
                        "error": str(e),
                        "stdout": stdout_capture.getvalue(),
                        "isError": True,
                    }

            else:
                return {"error": f"Tool {tool_name} not implemented", "isError": True}

        except Exception as e:
            return {"error": str(e), "isError": True}

    async def _handle_resources_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        resources = []
        for uri, resource in self.resources.items():
            resources.append(
                {
                    "uri": resource.uri,
                    "name": resource.name,
                    "description": resource.description,
                    "mimeType": resource.mime_type,
                }
            )
        return {"resources": resources}

    async def _handle_resources_read(self, params: Dict[str, Any]) -> Dict[str, Any]:
        uri = params.get("uri", "")

        resource = self.resources.get(uri)
        if not resource:
            raise ValueError(f"Unknown resource: {uri}")

        if uri.startswith("file://"):
            path = uri.replace("file://", "")
            from pathlib import Path

            if Path(path).exists():
                content = Path(path).read_text()
                return {"contents": [{"mimeType": resource.mime_type, "text": content}]}

        elif uri.startswith("config://"):
            config_name = uri.replace("config://", "")
            if config_name == "env":
                import os

                return {
                    "contents": [
                        {
                            "mimeType": "application/json",
                            "text": json.dumps(dict(os.environ), indent=2),
                        }
                    ]
                }

        raise ValueError(f"Cannot read resource: {uri}")

    async def _handle_prompts_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        prompts = []
        for name, prompt in self.prompts.items():
            prompts.append(
                {
                    "name": prompt.name,
                    "description": prompt.description,
                    "arguments": prompt.arguments,
                }
            )
        return {"prompts": prompts}

    async def _handle_prompts_get(self, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments", {})

        prompt = self.prompts.get(name)
        if not prompt:
            raise ValueError(f"Unknown prompt: {name}")

        return {
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": f"Prompt: {name}\nArguments: {json.dumps(arguments, indent=2)}",
                    },
                }
            ]
        }
