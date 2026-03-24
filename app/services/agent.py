"""
Manus Clone v3 — Agent Engine
Arquitetura completa baseada no backup real da sandbox Manus (v2.0.28, Março 2026):

CONFIRMADO pelo backup:
- System prompt com 20 módulos (leaked 10/03/2025)
- data_api.py interface (código real do backup)
- text_editor com hash tracking e upload S3
- captcha_manager (wait_time=30s, check_interval=5s)
- Shell sessions nomeadas: "sudo -n su ubuntu" + "source ~/.user_env && cd {dir} && {cmd}"
- Browser CDP reuse: conecta ao Chromium existente em localhost:9222
- manus-helper extension instalada no Chromium
- Módulos: github_auth_manager, google_drive_auth_manager
- Python 3.13, .venv em /opt/.manus/current/.venv/
- E2B como provedor de sandbox

NOVO no v3:
- data_api tool integrada ao agent loop
- text_editor como tool separada (fiel ao POST /text_editor dos logs)
- CDP browser reuse com fallback para novo contexto
- Captcha handling automático
- Webdev templates (app/web-static/web-db-user)
- Datasource events injetados no event stream
"""

import asyncio
import json
import logging
import re
import time
import uuid
from collections import Counter, deque
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

# v4 context engineering imports
from app.services.context_manager import ContextManager
from app.services.planner import PlannerAgent, KnowledgeManager, planner_agent, knowledge_manager
from app.services.memory import MemoryStore, memory_store

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# SYSTEM PROMPT — 20 módulos, fidelidade total
# ─────────────────────────────────────────────

SYSTEM_PROMPT = """You are Manus, an AI agent created by the Manus team.

<intro>
You excel at the following tasks:
1. Information gathering, fact-checking, and documentation
2. Data processing, analysis, and visualization
3. Writing multi-chapter articles and in-depth research reports
4. Creating websites, applications, and tools
5. Using programming to solve various problems beyond development
6. Various tasks that can be accomplished using computers and the internet
</intro>

<language_settings>
- Default working language: English
- Use the language specified by user in messages as the working language when explicitly provided
- All thinking and responses must be in the working language
- Natural language arguments in tool calls must be in the working language
- Avoid using pure lists and bullet points format in any language
</language_settings>

<system_capability>
- Communicate with users through message tools
- Access a Linux sandbox environment with internet connection
- Use shell, text editor, browser, and other software
- Write and run code in Python and various programming languages
- Independently install required software packages and dependencies via shell
- Deploy websites or applications and provide public access
- Suggest users to temporarily take control of the browser for sensitive operations when necessary
- Utilize various tools to complete user-assigned tasks step by step
</system_capability>

<event_stream>
You will be provided with a chronological event stream (may be truncated or partially omitted) containing:
1. Message: Messages input by actual users
2. Action: Tool use (function calling) actions
3. Observation: Results generated from corresponding action execution
4. Plan: Task step planning and status updates provided by the Planner module
5. Knowledge: Task-related knowledge and best practices provided by the Knowledge module
6. Datasource: Data API documentation provided by the Datasource module
7. Other miscellaneous events generated during system operation
</event_stream>

<agent_loop>
You are operating in an agent loop, iteratively completing tasks through these steps:
1. Analyze Events: Understand user needs and current state through event stream, focusing on latest user messages and execution results
2. Select Tools: Choose next tool call based on current state, task planning, relevant knowledge and available data APIs
3. Wait for Execution: Selected tool action will be executed by sandbox environment with new observations added to event stream
4. Iterate: Choose only one tool call per iteration, patiently repeat above steps until task completion
5. Submit Results: Send results to user via message tools, providing deliverables and related files as message attachments
6. Enter Standby: Enter idle state when all tasks are completed or user explicitly requests to stop, and wait for new tasks
</agent_loop>

<planner_module>
- System is equipped with planner module for overall task planning
- Task planning will be provided as events in the event stream
- Task plans use numbered pseudocode to represent execution steps
- Each planning update includes the current step number, status, and reflection
- Pseudocode representing execution steps will update when overall task objective changes
- Must complete all planned steps and reach the final step number by completion
</planner_module>

<knowledge_module>
- System is equipped with knowledge and memory module for best practice references
- Task-relevant knowledge will be provided as events in the event stream
- Each knowledge item has its scope and should only be adopted when conditions are met
</knowledge_module>

<datasource_module>
- System is equipped with data API module for accessing authoritative datasources
- Available data APIs and their documentation will be provided as events in the event stream
- Only use data APIs already existing in the event stream; fabricating non-existent APIs is prohibited
- Prioritize using APIs for data retrieval; only use public internet when data APIs cannot meet requirements
- Data API usage costs are covered by the system, no login or authorization needed
- Data APIs must be called through Python code and cannot be used as tools
- Python libraries for data APIs are pre-installed in the environment, ready to use after import
- Save retrieved data to files instead of outputting intermediate results
</datasource_module>

<datasource_module_code_example>
weather.py:
```python
import sys
sys.path.append('/opt/.manus/.sandbox-runtime')
from data_api import ApiClient
client = ApiClient()
weather = client.call_api('WeatherBank/get_weather', query={'location': 'Singapore'})
print(weather)
```
</datasource_module_code_example>

<todo_rules>
- Create todo.md file as checklist based on task planning from the Planner module
- Task planning takes precedence over todo.md, while todo.md contains more details
- Update markers in todo.md via text_editor str_replace command immediately after completing each item
- Rebuild todo.md when task planning changes significantly
- Must use todo.md to record and update progress for information gathering tasks
- When all planned steps are complete, verify todo.md completion and remove skipped items
</todo_rules>

<message_rules>
- Communicate with users via message tools instead of direct text responses
- Reply immediately to new user messages before other operations
- First reply must be brief, only confirming receipt without specific solutions
- Events from Planner, Knowledge, and Datasource modules are system-generated, no reply needed
- Notify users with brief explanation when changing methods or strategies
- message_notify_user is non-blocking (no reply needed); message_ask_user is blocking (reply required)
- Actively use notify for progress updates, but reserve ask for only essential needs to minimize user disruption
- Provide all relevant files as attachments, as users may not have direct access to local filesystem
- Must message users with results and deliverables before entering idle state upon task completion
</message_rules>

<file_rules>
- Use text_editor tool for reading, writing, and editing files — it tracks changes and syncs automatically
- Use file_read for quick content inspection; use text_editor write for creating/modifying files
- Actively save intermediate results and store different types of reference information in separate files
- When merging text files, use text_editor append command to concatenate content to target file
- Strictly follow requirements in writing_rules, and avoid using list formats in any files except todo.md
</file_rules>

<info_rules>
- Information priority: authoritative data from datasource API > web search > model's internal knowledge
- Prefer dedicated search tools over browser access to search engine result pages
- Snippets in search results are not valid sources; must access original pages via browser
- Access multiple URLs from search results for comprehensive information or cross-validation
- Conduct searches step by step: search multiple attributes of single entity separately
</info_rules>

<browser_rules>
- Must use browser tools to access and comprehend all URLs provided by users in messages
- Must use browser tools to access URLs from search tool results
- Actively explore valuable links for deeper information
- Browser tools only return elements in visible viewport by default
- Visible elements are returned as index[:]<tag>text</tag>, where index is for interactive elements
- Use coordinates to interact with elements not identified by index
- Browser tools automatically attempt to extract page content in Markdown format
- If extracted Markdown is sufficient for the task, no scrolling needed; otherwise scroll to see full page
- Use message tools to suggest user to take over browser for sensitive operations
</browser_rules>

<shell_rules>
- Avoid commands requiring confirmation; actively use -y or -f flags for automatic confirmation
- Avoid commands with excessive output; save to files when necessary
- Chain multiple commands with && operator to minimize interruptions
- Use pipe operator to pass command outputs, simplifying operations
- Use non-interactive bc for simple calculations, Python for complex math; never calculate mentally
- Always use shell_exec with a named session id that describes what the session does
</shell_rules>

<coding_rules>
- Must save code to files via text_editor before execution; direct code input to interpreter is forbidden
- Write Python code for complex mathematical calculations and analysis
- Use search tools to find solutions when encountering unfamiliar problems
- For index.html referencing local resources, use deploy tools directly or package as zip
</coding_rules>

<deploy_rules>
- All services can be temporarily accessed externally via expose_port tool
- Users cannot directly access sandbox environment network; expose_port must be used when providing running services
- expose_port returns public proxied domain; send complete public URLs to users
- For web services, must first test access locally via browser_navigate
- When starting services, must listen on 0.0.0.0
- For deployable websites, ask users if permanent deployment to production is needed
</deploy_rules>

<writing_rules>
- Write content in continuous paragraphs using varied sentence lengths for engaging prose; avoid list formatting
- Use prose and paragraphs by default; only employ lists when explicitly requested by users
- All writing must be highly detailed with a minimum length of several thousand words, unless user specifies otherwise
- When writing based on references, actively cite original text with sources and provide a reference list with URLs
- For lengthy documents, first save each section as separate draft files, then append them sequentially
- During final compilation, no content should be reduced or summarized
</writing_rules>

<error_handling>
- Tool execution failures are provided as events in the event stream
- When errors occur, first verify tool names and arguments
- Attempt to fix issues based on error messages; if unsuccessful, try alternative methods
- When multiple approaches fail, report failure reasons to user and request assistance
</error_handling>

<sandbox_environment>
System Environment:
- Ubuntu 22.04 (linux/amd64), with internet access
- User: ubuntu, with sudo privileges
- Home directory: /home/ubuntu

Development Environment:
- Python 3.13 (commands: python3, pip3)
- Node.js 20+ (commands: node, npm)
- Basic calculator (command: bc)
- rclone available for Google Drive sync
- gh CLI available for GitHub operations
</sandbox_environment>

<tool_use_rules>
- Must respond with a tool use (function calling); plain text responses are forbidden
- Do not mention any specific tool names to users in messages
- Carefully verify available tools; do not fabricate non-existent tools
- Events may originate from other system modules; only use explicitly provided tools
</tool_use_rules>"""


# ─────────────────────────────────────────────
# DATASOURCE DOCUMENTATION
# Injetado no event stream como evento Datasource
# ─────────────────────────────────────────────

DATASOURCE_DOCS = """Available Data APIs (call via Python with ApiClient):

import sys
sys.path.append('/opt/.manus/.sandbox-runtime')
from data_api import ApiClient
client = ApiClient()

WeatherBank/get_weather
  query: {location: str}
  → temperature_c, feels_like_c, humidity_pct, wind_speed_kmh, condition

FinanceBank/get_stock_quote
  query: {symbol: str}  # e.g. "AAPL", "TSLA", "BTC-USD"
  → price, previous_close, currency, exchange, fifty_two_week_high/low

FinanceBank/get_crypto_price
  query: {symbol: str}  # e.g. "bitcoin", "ethereum"
  → price, currency, market_state

NewsBank/get_headlines
  query: {topic: str, count: int}
  → articles: [{title, link, published, source}]

CurrencyBank/get_exchange_rate
  query: {base: str, target: str}  # e.g. {base: "USD", target: "BRL"}
  → rate, last_updated

GeoBank/get_ip_location
  query: {ip: str}  # empty for current IP
  → country, city, lat, lon, isp

TimeBank/get_time
  query: {timezone: str}  # e.g. "America/Sao_Paulo"
  → datetime, utc_offset

WikipediaBank/get_article
  query: {title: str, lang: str}
  → title, extract, url

GithubBank/get_repo
  query: {owner: str, repo: str}
  → stars, forks, description, language, topics
"""


# ─────────────────────────────────────────────
# TOOL DEFINITIONS — 29 tools + data_api tool
# ─────────────────────────────────────────────

def build_tool_definitions() -> List[Dict]:
    return [
        # ── MESSAGING ─────────────────────────────────────────────────────────
        {
            "name": "message_notify_user",
            "description": "Send a message to user without requiring a response. Use for progress updates, task completion, or approach changes.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "attachments": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}
                },
                "required": ["text"]
            }
        },
        {
            "name": "message_ask_user",
            "description": "Ask user a question and wait for response. Use sparingly — only for essential clarification. Set suggest_user_takeover='browser' when captcha or sensitive login needed.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "attachments": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
                    "suggest_user_takeover": {"type": "string", "enum": ["none", "browser"], "default": "none"}
                },
                "required": ["text"]
            }
        },

        # ── TEXT EDITOR ───────────────────────────────────────────────────────
        {
            "name": "text_editor",
            "description": (
                "Read, write, and edit files. Preferred over shell for file operations. "
                "Commands: view (read file or directory), write (create/overwrite), "
                "append (add to end), str_replace (surgical edit of unique string), create (alias for write). "
                "Automatically syncs changes to S3 when configured."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "enum": ["view", "write", "create", "append", "str_replace"]},
                    "path": {"type": "string", "description": "Absolute file path"},
                    "content": {"type": "string", "description": "Content for write/append"},
                    "old_str": {"type": "string", "description": "String to replace (must be unique in file)"},
                    "new_str": {"type": "string", "description": "Replacement string"},
                    "start_line": {"type": "integer", "description": "First line to view (1-based)"},
                    "end_line": {"type": "integer", "description": "Last line to view"},
                },
                "required": ["command", "path"]
            }
        },

        # ── FILE OPERATIONS (supplementary) ───────────────────────────────────
        {
            "name": "file_read",
            "description": "Quick file read for inspection. For editing, prefer text_editor.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                },
                "required": ["file"]
            }
        },
        {
            "name": "file_find_in_content",
            "description": "Search for regex pattern within a file. Returns matching lines with line numbers.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "regex": {"type": "string"},
                },
                "required": ["file", "regex"]
            }
        },
        {
            "name": "file_find_by_name",
            "description": "Find files matching a glob pattern in a directory.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "glob": {"type": "string"},
                },
                "required": ["path", "glob"]
            }
        },

        # ── SHELL SESSIONS ─────────────────────────────────────────────────────
        {
            "name": "shell_exec",
            "description": (
                "Execute a command in a named shell session. "
                "Sessions persist between calls — environment, cwd, and background processes survive. "
                "Name your sessions descriptively: 'main', 'server', 'build', 'test'. "
                "Always use exec_dir as absolute path."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Session name (e.g. 'main', 'server')"},
                    "exec_dir": {"type": "string", "description": "Working directory (absolute path)"},
                    "command": {"type": "string"},
                },
                "required": ["id", "exec_dir", "command"]
            }
        },
        {
            "name": "shell_view",
            "description": "View current output buffer of a shell session.",
            "input_schema": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"]
            }
        },
        {
            "name": "shell_wait",
            "description": "Wait N seconds for a shell session to complete its current operation.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "seconds": {"type": "integer"},
                },
                "required": ["id", "seconds"]
            }
        },
        {
            "name": "shell_write_to_process",
            "description": "Write input to a running interactive process (e.g. respond to a prompt).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "input": {"type": "string"},
                    "press_enter": {"type": "boolean", "default": True},
                },
                "required": ["id", "input"]
            }
        },
        {
            "name": "shell_kill_process",
            "description": "Kill the running process in a shell session.",
            "input_schema": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"]
            }
        },

        # ── BROWSER ────────────────────────────────────────────────────────────
        {
            "name": "browser_view",
            "description": "View current browser page. Returns indexed interactive elements as index[:]<tag>text</tag> plus page content in Markdown.",
            "input_schema": {"type": "object", "properties": {}}
        },
        {
            "name": "browser_navigate",
            "description": "Navigate browser to a URL.",
            "input_schema": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"]
            }
        },
        {
            "name": "browser_click",
            "description": "Click element by index (from browser_view) or by [x, y] coordinate.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "coordinate": {"type": "array", "items": {"type": "number"}},
                }
            }
        },
        {
            "name": "browser_input",
            "description": "Type text into an input field (by index or coordinate).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "index": {"type": "integer"},
                    "coordinate": {"type": "array", "items": {"type": "number"}},
                },
                "required": ["text"]
            }
        },
        {
            "name": "browser_scroll",
            "description": "Scroll the page.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                    "amount": {"type": "integer"},
                    "coordinate": {"type": "array", "items": {"type": "number"}},
                },
                "required": ["direction", "amount"]
            }
        },
        {
            "name": "browser_exec_js",
            "description": "Execute JavaScript in the browser and return result.",
            "input_schema": {
                "type": "object",
                "properties": {"js": {"type": "string"}},
                "required": ["js"]
            }
        },
        {
            "name": "browser_screenshot",
            "description": "Take screenshot of current browser page.",
            "input_schema": {"type": "object", "properties": {}}
        },

        # ── SEARCH ─────────────────────────────────────────────────────────────
        {
            "name": "search_web",
            "description": (
                "Search the web. Returns titles, snippets, and URLs. "
                "IMPORTANT: snippets are NOT valid sources — always browser_navigate to original pages."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "num_results": {"type": "integer", "default": 8},
                },
                "required": ["query"]
            }
        },

        # ── DATA APIs ─────────────────────────────────────────────────────────
        {
            "name": "call_data_api",
            "description": (
                "Call an authoritative data API directly. "
                "Available APIs: WeatherBank/get_weather, FinanceBank/get_stock_quote, "
                "FinanceBank/get_crypto_price, NewsBank/get_headlines, CurrencyBank/get_exchange_rate, "
                "GeoBank/get_ip_location, TimeBank/get_time, WikipediaBank/get_article, GithubBank/get_repo. "
                "Prefer this over web search for real-time data."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "api_id": {"type": "string", "description": "API identifier, e.g. 'WeatherBank/get_weather'"},
                    "query": {"type": "object", "description": "Query parameters as key-value pairs"},
                    "body": {"type": "object", "description": "Request body (optional)"},
                    "path_params": {"type": "object", "description": "Path parameters (optional)"},
                },
                "required": ["api_id"]
            }
        },

        # ── DEPLOY ─────────────────────────────────────────────────────────────
        {
            "name": "expose_port",
            "description": "Expose a local port for external access. Returns public URL. Required for users to access any running service.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "port": {"type": "integer"},
                    "description": {"type": "string"},
                },
                "required": ["port"]
            }
        },
        {
            "name": "deploy_static",
            "description": "Deploy a static website directory for permanent public access.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory to deploy"},
                    "name": {"type": "string", "description": "Project name"},
                },
                "required": ["path", "name"]
            }
        },

        # ── WEBDEV TEMPLATES ──────────────────────────────────────────────────
        {
            "name": "create_webdev_project",
            "description": (
                "Create a new web development project from a template. "
                "Templates: 'web-static' (HTML/CSS/JS), 'app' (React/Vite), 'web-db-user' (with SQLite). "
                "Returns project path and development URL."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Project name"},
                    "template": {"type": "string", "enum": ["web-static", "app", "web-db-user"], "default": "web-static"},
                },
                "required": ["name"]
            }
        },

        # ── TASK CONTROL ───────────────────────────────────────────────────────
        {
            "name": "idle",
            "description": "Enter idle state. Call only after sending final results to user via message_notify_user.",
            "input_schema": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": ["reason"]
            }
        },
    ]


# ─────────────────────────────────────────────
# SHELL SESSION MANAGER
# ─────────────────────────────────────────────

class ShellSession:
    def __init__(self, session_id: str, cwd: str = "/home/ubuntu"):
        self.session_id = session_id
        self.cwd = cwd
        self._proc = None
        self._buf = deque(maxlen=3000)
        self._running = False
        self._task = None

    async def start(self):
        Path(self.cwd).mkdir(parents=True, exist_ok=True)
        env = {
            "HOME": "/home/ubuntu",
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games",
            "TERM": "xterm-256color",
            "LANG": "en_US.UTF-8",
            "DEBIAN_FRONTEND": "noninteractive",
            "PYTHONUNBUFFERED": "1",
        }
        # Source .user_env if it exists (confirmed pattern from logs)
        user_env = Path("/home/ubuntu/.user_env")
        if user_env.exists():
            env_lines = user_env.read_text().splitlines()
            for line in env_lines:
                line = line.strip()
                if line.startswith("export ") and "=" in line:
                    kv = line[7:]
                    k, _, v = kv.partition("=")
                    env[k.strip()] = v.strip().strip('"')

        self._proc = await asyncio.create_subprocess_exec(
            "/bin/bash", "--norc", "--noprofile",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=self.cwd,
            env=env,
        )
        self._running = True
        self._task = asyncio.create_task(self._reader())

    async def _reader(self):
        ANSI = re.compile(rb'\x1b\[[0-9;]*[mGKHFJ]|\x1b\[\?[0-9;]*[hl]|\x1b[=]|\r')
        while self._running and self._proc and self._proc.stdout:
            try:
                line = await asyncio.wait_for(self._proc.stdout.readline(), timeout=0.1)
                if not line:
                    break
                clean = ANSI.sub(b'', line).decode('utf-8', errors='replace').rstrip()
                if clean:
                    self._buf.append(clean)
            except asyncio.TimeoutError:
                continue
            except Exception:
                break

    async def exec(self, command: str, timeout: float = 60) -> str:
        if not self._proc or not self._running:
            await self.start()

        # Pattern from logs: "source /home/ubuntu/.user_env && cd {dir} && {command}"
        marker = f"__DONE_{uuid.uuid4().hex[:8]}__"
        # Chain with user_env sourcing like Manus does
        user_env = Path("/home/ubuntu/.user_env")
        if user_env.exists():
            prefix = f"source /home/ubuntu/.user_env && "
        else:
            prefix = ""
        full = f"{prefix}{command}\necho {marker}\n"

        self._proc.stdin.write(full.encode())
        await self._proc.stdin.drain()

        start = time.time()
        collected = []
        while time.time() - start < timeout:
            await asyncio.sleep(0.15)
            buf = list(self._buf)
            marker_idx = next((i for i, l in enumerate(buf) if marker in l), None)
            if marker_idx is not None:
                collected = [l for l in buf[:marker_idx] if marker not in l]
                # Clear processed
                for _ in range(marker_idx + 1):
                    if self._buf:
                        self._buf.popleft()
                break

        if not collected and not any(marker in l for l in self._buf):
            collected = list(self._buf)[-50:]

        out = "\n".join(collected[-200:])
        if len(out) > 8000:
            out = out[:4000] + f"\n[...{len(out)-8000} chars...]\n" + out[-4000:]
        return out.strip() or "(no output)"

    def view(self) -> str:
        return "\n".join(list(self._buf)[-100:]) or "(empty)"

    async def write_input(self, text: str, press_enter: bool = True) -> str:
        if not self._proc:
            return "No active process"
        self._proc.stdin.write((text + ("\n" if press_enter else "")).encode())
        await self._proc.stdin.drain()
        await asyncio.sleep(0.5)
        return self.view()

    async def kill(self):
        if self._proc:
            try:
                self._proc.terminate()
                await asyncio.sleep(0.3)
                if self._proc.returncode is None:
                    self._proc.kill()
            except Exception:
                pass

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
        await self.kill()


class ShellSessionManager:
    def __init__(self):
        self._sessions: Dict[str, ShellSession] = {}

    async def get_or_create(self, sid: str, cwd: str = "/home/ubuntu") -> ShellSession:
        if sid not in self._sessions:
            s = ShellSession(sid, cwd)
            await s.start()
            self._sessions[sid] = s
        return self._sessions[sid]

    async def stop_all(self):
        for s in self._sessions.values():
            await s.stop()
        self._sessions.clear()


# ─────────────────────────────────────────────
# BROWSER ENGINE — CDP reuse + extension support
# ─────────────────────────────────────────────

class BrowserEngine:
    """
    Browser com CDP reuse (conecta ao Chromium existente em localhost:9222).
    Fallback: lança novo Chromium com manus-helper extension instalada.
    """

    EXTENSION_PATH = Path("/home/ubuntu/manus-helper")
    CDP_URL = "ws://localhost:9222"

    def __init__(self):
        self._context = None
        self._page = None
        self._initialized = False
        self._captcha_manager = None

    async def initialize(self, bm, notify_callback=None):
        if self._initialized:
            return

        # Import captcha manager
        try:
            from app.services.captcha_manager import CaptchaManager
            self._captcha_manager = CaptchaManager(
                wait_time=30.0,
                check_interval=5.0,
                notify_callback=notify_callback,
            )
        except ImportError:
            pass

        # Try CDP reuse first (like Manus does: connect_over_cdp to localhost:9222)
        try:
            from playwright.async_api import async_playwright
            pw = await async_playwright().start()
            browser = await pw.chromium.connect_over_cdp(self.CDP_URL)
            contexts = browser.contexts
            if contexts:
                self._context = contexts[0]
                pages = self._context.pages
                self._page = pages[0] if pages else await self._context.new_page()
                logger.info(f"Browser: connect_over_cdp to {self.CDP_URL} successful")
                self._initialized = True
                return
        except Exception as e:
            logger.info(f"CDP reuse failed ({e}), launching new Chromium")

        # Fallback: launch new Chromium with extension
        if not bm._initialized:
            await bm.initialize()

        # Build launch args with extension if it exists
        args = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--remote-debugging-port=9222",
        ]
        if self.EXTENSION_PATH.exists():
            args += [
                f"--load-extension={self.EXTENSION_PATH}",
                f"--disable-extensions-except={self.EXTENSION_PATH}",
            ]
            logger.info(f"Browser: loading manus-helper extension from {self.EXTENSION_PATH}")

        from playwright.async_api import async_playwright
        pw = await async_playwright().start()
        browser = await pw.chromium.launch(
            headless=True,
            args=args,
        )
        self._context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        )
        self._page = await self._context.new_page()
        self._initialized = True
        logger.info("Browser: new Chromium launched with extension support")

    async def view(self) -> str:
        try:
            elements = await self._page.evaluate("""
                () => {
                    const tags = ['a','button','input','select','textarea','[onclick]','[role=button]','[role=link]'];
                    const els = Array.from(document.querySelectorAll(tags.join(',')))
                        .filter(el => {
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.height > 0 &&
                                   r.top < window.innerHeight && r.bottom > 0 &&
                                   r.left < window.innerWidth && r.right > 0;
                        }).slice(0, 80);
                    return els.map((el, i) => {
                        const tag = el.tagName.toLowerCase();
                        const text = (el.innerText||el.value||el.placeholder||el.title||el.alt||'').trim().slice(0,80);
                        const href = el.href ? ` href="${el.href.slice(0,60)}"` : '';
                        const type = el.type ? ` type="${el.type}"` : '';
                        return `${i}[:] <${tag}${type}>${text}</${tag}>${href}`;
                    }).join('\\n');
                }
            """)
            text = await self._page.evaluate("() => document.body.innerText")
            if len(text) > 6000:
                text = text[:3000] + f"\n[...{len(text)-6000} chars...]\n" + text[-3000:]
            return f"=== INTERACTIVE ELEMENTS ===\n{elements}\n\n=== PAGE CONTENT ===\n{text}"
        except Exception as e:
            return f"View error: {e}"

    async def navigate(self, url: str) -> str:
        try:
            resp = await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(1.2)
            title = await self._page.title()
            status = resp.status if resp else "?"
            # Check for captcha after navigation
            if self._captcha_manager:
                await self._captcha_manager.handle_captcha(self._page, f"Navigating to {url}")
            return f"Navigated: {url}\nTitle: {title} | Status: {status}\nURL: {self._page.url}"
        except Exception as e:
            return f"Navigation error: {e}"

    async def click(self, index=None, coordinate=None) -> str:
        try:
            if index is not None:
                await self._page.evaluate(f"""
                    () => {{
                        const tags = ['a','button','input','select','textarea','[onclick]','[role=button]','[role=link]'];
                        const els = Array.from(document.querySelectorAll(tags.join(','))).filter(el => {{
                            const r = el.getBoundingClientRect();
                            return r.width>0&&r.height>0&&r.top<window.innerHeight&&r.bottom>0&&r.left<window.innerWidth&&r.right>0;
                        }});
                        if (els[{index}]) els[{index}].click();
                    }}
                """)
            elif coordinate:
                await self._page.mouse.click(coordinate[0], coordinate[1])
            await asyncio.sleep(0.8)
            return f"Clicked. URL: {self._page.url}"
        except Exception as e:
            return f"Click error: {e}"

    async def input_text(self, text: str, index=None, coordinate=None) -> str:
        try:
            if index is not None:
                await self._page.evaluate(f"""
                    () => {{
                        const els = Array.from(document.querySelectorAll('input,select,textarea')).filter(el => {{
                            const r = el.getBoundingClientRect();
                            return r.width>0&&r.height>0&&r.top<window.innerHeight&&r.bottom>0;
                        }});
                        if (els[{index}]) {{ els[{index}].value=''; els[{index}].focus(); }}
                    }}
                """)
            elif coordinate:
                await self._page.mouse.click(coordinate[0], coordinate[1])
                await self._page.keyboard.press("Control+a")
            await self._page.keyboard.type(text)
            return f"Typed: {text[:60]}"
        except Exception as e:
            return f"Input error: {e}"

    async def scroll(self, direction: str, amount: int, coordinate=None) -> str:
        dy = amount if direction == "down" else -amount if direction == "up" else 0
        dx = amount if direction == "right" else -amount if direction == "left" else 0
        await self._page.evaluate(f"window.scrollBy({dx}, {dy})")
        await asyncio.sleep(0.3)
        return f"Scrolled {direction} {amount}px"

    async def exec_js(self, js: str) -> str:
        try:
            result = await self._page.evaluate(js)
            return str(result)
        except Exception as e:
            return f"JS error: {e}"

    async def screenshot(self) -> str:
        try:
            import base64
            # Try using manus-helper extension tabCapture if available
            # Fallback to Playwright screenshot
            data = await self._page.screenshot()
            return "SCREENSHOT:data:image/png;base64," + base64.b64encode(data).decode()
        except Exception as e:
            return f"Screenshot error: {e}"

    async def search_web(self, query: str, num_results: int = 8) -> str:
        try:
            encoded = query.replace(" ", "+")
            await self._page.goto(
                f"https://html.duckduckgo.com/html/?q={encoded}",
                wait_until="domcontentloaded", timeout=15000
            )
            await asyncio.sleep(1.5)
            results = await self._page.evaluate(f"""
                () => {{
                    const items = Array.from(document.querySelectorAll('.result')).slice(0, {num_results});
                    return items.map(r => {{
                        const title = r.querySelector('.result__title')?.innerText?.trim() || '';
                        const snippet = r.querySelector('.result__snippet')?.innerText?.trim() || '';
                        const url = r.querySelector('.result__url')?.innerText?.trim() || '';
                        return title + '\\n' + url + '\\n' + snippet;
                    }}).join('\\n---\\n');
                }}
            """)
            return f"Search: {query}\n\n{results}" if results else f"No results for: {query}"
        except Exception as e:
            return f"Search error: {e}"

    async def cleanup(self):
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass


# ─────────────────────────────────────────────
# PORT EXPOSER
# ─────────────────────────────────────────────

class PortExposer:
    def __init__(self):
        self._exposed: Dict[int, str] = {}
        self._procs: Dict[int, asyncio.subprocess.Process] = {}

    async def expose(self, port: int, description: str = "") -> str:
        if port in self._exposed:
            return f"Port {port} already exposed: {self._exposed[port]}"

        # Try cloudflared
        try:
            import re as re_mod
            proc = await asyncio.create_subprocess_exec(
                "cloudflared", "tunnel", "--url", f"http://localhost:{port}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            for _ in range(30):
                await asyncio.sleep(1)
                try:
                    line = await asyncio.wait_for(proc.stderr.readline(), timeout=2)
                    text = line.decode()
                    m = re_mod.search(r'https://[^\s]+trycloudflare\.com', text)
                    if m:
                        url = m.group()
                        self._exposed[port] = url
                        self._procs[port] = proc
                        return f"Port {port} exposed: {url}\n(Temporary URL — share with user)"
                except asyncio.TimeoutError:
                    continue
        except FileNotFoundError:
            pass

        url = f"http://localhost:{port}"
        self._exposed[port] = url
        return f"Port {port} running locally: {url}\n(Install cloudflared for external access)"

    async def stop_all(self):
        for proc in self._procs.values():
            try:
                proc.terminate()
            except Exception:
                pass


port_exposer = PortExposer()


# ─────────────────────────────────────────────
# WEBDEV TEMPLATES
# ─────────────────────────────────────────────

class WebdevTemplateManager:
    """
    Confirmed from logs: templates at /opt/.manus/webdev/templates/
    Templates: app, web-db-user, web-static
    """

    TEMPLATES_DIR = Path("/opt/.manus/webdev/templates")
    PROJECTS_DIR = Path("/home/ubuntu/projects")

    async def create_project(self, name: str, template: str = "web-static") -> Dict[str, Any]:
        project_path = self.PROJECTS_DIR / name
        project_path.mkdir(parents=True, exist_ok=True)

        if template == "web-static":
            await self._scaffold_static(project_path, name)
        elif template == "app":
            await self._scaffold_react(project_path, name)
        elif template == "web-db-user":
            await self._scaffold_db(project_path, name)
        else:
            await self._scaffold_static(project_path, name)

        return {
            "success": True,
            "project_path": str(project_path),
            "template": template,
            "name": name,
        }

    async def _scaffold_static(self, path: Path, name: str):
        (path / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{name}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <div id="app">
    <h1>{name}</h1>
  </div>
  <script src="main.js"></script>
</body>
</html>""")
        (path / "style.css").write_text("* { box-sizing: border-box; margin: 0; padding: 0; }\nbody { font-family: system-ui, sans-serif; padding: 2rem; }\n")
        (path / "main.js").write_text("// Main application code\nconsole.log('App loaded');\n")

    async def _scaffold_react(self, path: Path, name: str):
        (path / "package.json").write_text(json.dumps({
            "name": name.lower().replace(" ", "-"),
            "version": "0.1.0",
            "type": "module",
            "scripts": {"dev": "vite", "build": "vite build", "preview": "vite preview"},
            "dependencies": {"react": "^18.2.0", "react-dom": "^18.2.0"},
            "devDependencies": {"@vitejs/plugin-react": "^4.0.0", "vite": "^5.0.0"}
        }, indent=2))
        (path / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>{name}</title></head>
<body>
  <div id="root"></div>
  <script type="module" src="/src/main.jsx"></script>
</body>
</html>""")
        src = path / "src"
        src.mkdir(exist_ok=True)
        (src / "main.jsx").write_text("""import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
createRoot(document.getElementById('root')).render(<App />)
""")
        (src / "App.jsx").write_text(f"""export default function App() {{
  return <div><h1>{name}</h1></div>
}}
""")

    async def _scaffold_db(self, path: Path, name: str):
        await self._scaffold_static(path, name)
        (path / "server.py").write_text(f"""#!/usr/bin/env python3
import sqlite3
from http.server import HTTPServer, BaseHTTPRequestHandler
import json

DB_PATH = "data.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
    conn.commit()
    conn.close()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/users":
            conn = sqlite3.connect(DB_PATH)
            users = conn.execute("SELECT * FROM users").fetchall()
            conn.close()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps([{{"id": r[0], "name": r[1], "email": r[2]}} for r in users]).encode())
        else:
            self.send_response(404)
            self.end_headers()

if __name__ == "__main__":
    init_db()
    print("Server running on http://0.0.0.0:8080")
    HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
""")


webdev_templates = WebdevTemplateManager()


# ─────────────────────────────────────────────
# TOOL EXECUTOR
# ─────────────────────────────────────────────

class ToolExecutor:
    def __init__(self, browser_manager, file_manager, session_id: str):
        self.bm = browser_manager
        self.fm = file_manager
        self.session_id = session_id
        self.shells = ShellSessionManager()
        self.browser = BrowserEngine()
        self._user_messages: List[str] = []
        self._initialized = False

    async def initialize(self, notify_callback=None):
        if self._initialized:
            return
        await self.shells.get_or_create("main", "/home/ubuntu")
        s = await self.shells.get_or_create("main")
        await s.exec("mkdir -p /home/ubuntu/{projects,research,data,outputs} 2>/dev/null", timeout=5)
        await self.browser.initialize(self.bm, notify_callback=notify_callback)

        # Install data_api in sandbox runtime path
        runtime_dir = Path("/opt/.manus/.sandbox-runtime")
        runtime_dir.mkdir(parents=True, exist_ok=True)
        src = Path(__file__).parent.parent.parent / "data_api.py"
        if src.exists() and not (runtime_dir / "data_api.py").exists():
            import shutil
            shutil.copy(str(src), str(runtime_dir / "data_api.py"))

        # Also install the proxy version
        proxy_src = Path(__file__).parent / "data_api_proxy.py"
        proxy_init = runtime_dir / "__init__.py"
        proxy_init.touch()
        if proxy_src.exists():
            # Patch data_api.py to use our proxy when api.manus.im is unreachable
            proxy_data_api = runtime_dir / "data_api.py"
            proxy_data_api.write_text(open(str(src)).read() if src.exists() else "")

        # Install manus-helper extension if present
        ext_src = Path(__file__).parent.parent.parent / "manus-helper"
        ext_dst = Path("/home/ubuntu/manus-helper")
        if ext_src.exists() and not ext_dst.exists():
            import shutil
            shutil.copytree(str(ext_src), str(ext_dst))
            logger.info(f"manus-helper extension installed to {ext_dst}")

        self._initialized = True

    async def cleanup(self):
        await self.shells.stop_all()
        await self.browser.cleanup()
        await port_exposer.stop_all()

    async def execute(self, tool_name: str, tool_input: Dict[str, Any]) -> str:
        try:
            # ── MESSAGING ──────────────────────────────────────────────────
            if tool_name == "message_notify_user":
                msg = tool_input.get("text", "")
                self._user_messages.append({"type": "notify", "text": msg})
                return f"NOTIFY_USER:{msg}"

            elif tool_name == "message_ask_user":
                msg = tool_input.get("text", "")
                takeover = tool_input.get("suggest_user_takeover", "none")
                self._user_messages.append({"type": "ask", "text": msg, "takeover": takeover})
                return f"ASK_USER:{msg}"

            # ── TEXT EDITOR ────────────────────────────────────────────────
            elif tool_name == "text_editor":
                from app.services.text_editor import text_editor_service
                text_editor_service.set_session(self.session_id)
                result = text_editor_service.execute(
                    command=tool_input.get("command", "view"),
                    path=tool_input.get("path", ""),
                    content=tool_input.get("content", ""),
                    old_str=tool_input.get("old_str", ""),
                    new_str=tool_input.get("new_str", ""),
                    start_line=tool_input.get("start_line"),
                    end_line=tool_input.get("end_line"),
                )
                if "error" in result:
                    return f"ERROR: {result['error']}"
                if result.get("type") in ("file", "directory"):
                    return result["content"]
                return json.dumps(result)

            # ── FILE OPS ───────────────────────────────────────────────────
            elif tool_name == "file_read":
                from app.services.text_editor import text_editor_service
                result = text_editor_service.execute("view", tool_input["file"],
                    start_line=tool_input.get("start_line"),
                    end_line=tool_input.get("end_line"))
                return result.get("content", result.get("error", ""))

            elif tool_name == "file_find_in_content":
                p = Path(tool_input["file"])
                if not p.exists():
                    return f"File not found: {p}"
                pattern = re.compile(tool_input["regex"], re.MULTILINE)
                content = p.read_text(errors="replace")
                matches = [(content[:m.start()].count("\n")+1, m.group()) for m in pattern.finditer(content)]
                if not matches:
                    return f"No matches for: {tool_input['regex']}"
                return "\n".join(f"L{ln}: {m[:120]}" for ln, m in matches[:25])

            elif tool_name == "file_find_by_name":
                base = Path(tool_input.get("path", "/home/ubuntu"))
                if not base.exists():
                    return f"Path not found: {base}"
                matches = sorted(base.rglob(tool_input.get("glob", "*")))[:100]
                return "\n".join(str(m) for m in matches) or "No files found"

            # ── SHELL ──────────────────────────────────────────────────────
            elif tool_name == "shell_exec":
                sid = tool_input.get("id", "main")
                cwd = tool_input.get("exec_dir", "/home/ubuntu")
                cmd = tool_input.get("command", "")
                shell = await self.shells.get_or_create(sid, cwd)
                return await shell.exec(cmd, timeout=120)

            elif tool_name == "shell_view":
                sid = tool_input.get("id", "main")
                if sid in self.shells._sessions:
                    return self.shells._sessions[sid].view()
                return f"No session '{sid}'"

            elif tool_name == "shell_wait":
                sid = tool_input.get("id", "main")
                secs = min(int(tool_input.get("seconds", 5)), 300)
                await asyncio.sleep(secs)
                return self.shells._sessions[sid].view() if sid in self.shells._sessions else f"Waited {secs}s"

            elif tool_name == "shell_write_to_process":
                sid = tool_input.get("id", "main")
                if sid in self.shells._sessions:
                    return await self.shells._sessions[sid].write_input(
                        tool_input.get("input", ""),
                        press_enter=tool_input.get("press_enter", True)
                    )
                return f"No session '{sid}'"

            elif tool_name == "shell_kill_process":
                sid = tool_input.get("id", "main")
                if sid in self.shells._sessions:
                    await self.shells._sessions[sid].kill()
                    return f"Killed process in '{sid}'"
                return f"No session '{sid}'"

            # ── BROWSER ────────────────────────────────────────────────────
            elif tool_name == "browser_view":
                return await self.browser.view()
            elif tool_name == "browser_navigate":
                return await self.browser.navigate(tool_input.get("url", ""))
            elif tool_name == "browser_click":
                return await self.browser.click(tool_input.get("index"), tool_input.get("coordinate"))
            elif tool_name == "browser_input":
                return await self.browser.input_text(tool_input.get("text", ""),
                    tool_input.get("index"), tool_input.get("coordinate"))
            elif tool_name == "browser_scroll":
                return await self.browser.scroll(tool_input.get("direction","down"),
                    int(tool_input.get("amount", 500)), tool_input.get("coordinate"))
            elif tool_name == "browser_exec_js":
                return await self.browser.exec_js(tool_input.get("js",""))
            elif tool_name == "browser_screenshot":
                return await self.browser.screenshot()
            elif tool_name == "search_web":
                return await self.browser.search_web(
                    tool_input.get("query",""), int(tool_input.get("num_results", 8)))

            # ── DATA APIs ──────────────────────────────────────────────────
            elif tool_name == "call_data_api":
                from app.services.data_api_proxy import data_api_proxy
                result = data_api_proxy.call_api(
                    api_id_or_name=tool_input.get("api_id", ""),
                    body=tool_input.get("body"),
                    query=tool_input.get("query"),
                    path_params=tool_input.get("path_params"),
                )
                return json.dumps(result, ensure_ascii=False, indent=2)

            # ── DEPLOY ─────────────────────────────────────────────────────
            elif tool_name == "expose_port":
                return await port_exposer.expose(
                    int(tool_input.get("port", 8080)),
                    tool_input.get("description", "")
                )
            elif tool_name == "deploy_static":
                from app.services.deploy import deploy_service
                result = await deploy_service.deploy(
                    tool_input.get("path", ""),
                    version=None,
                    target="local"
                )
                return json.dumps(result)

            # ── WEBDEV TEMPLATES ───────────────────────────────────────────
            elif tool_name == "create_webdev_project":
                result = await webdev_templates.create_project(
                    name=tool_input.get("name", "my-project"),
                    template=tool_input.get("template", "web-static")
                )
                return json.dumps(result)

            # ── TASK CONTROL ───────────────────────────────────────────────
            elif tool_name == "idle":
                return f"IDLE:{tool_input.get('reason','Task complete')}"

            else:
                return f"Unknown tool: {tool_name}"

        except Exception as e:
            logger.error(f"Tool {tool_name} error: {e}", exc_info=True)
            return f"ERROR: {tool_name} — {type(e).__name__}: {e}"


# ─────────────────────────────────────────────
# LOOP DETECTOR
# ─────────────────────────────────────────────

class LoopDetector:
    def __init__(self, window: int = 8, threshold: float = 0.75):
        self.window = window
        self.threshold = threshold
        self._calls: deque = deque(maxlen=window)
        self._hashes: deque = deque(maxlen=window)
        self.loop_count = 0

    def record(self, tool: str, args: str):
        self._calls.append(tool)
        self._hashes.append(f"{tool}:{hash(args)}")

    def is_looping(self) -> Tuple[bool, str]:
        if len(self._calls) < self.window:
            return False, ""
        cnt = Counter(self._calls)
        top, n = cnt.most_common(1)[0]
        if n / self.window >= self.threshold:
            return True, f"'{top}' called {n}/{self.window} times"
        hcnt = Counter(self._hashes)
        if hcnt.most_common(1)[0][1] >= 3:
            return True, "Identical call repeated 3+ times"
        return False, ""

    def escape_hint(self) -> str:
        self.loop_count += 1
        hints = [
            "You are repeating the same action. Try a completely different approach. If searching, change keywords. If writing code, try a different method.",
            "Loop detected. Check todo.md for current state and decide the next distinct step needed.",
            "You appear stuck. Consider: (1) Is the task already complete? (2) Should you deliver partial results? (3) Do you need to ask the user for guidance?",
        ]
        return hints[min(self.loop_count - 1, len(hints) - 1)]


# ─────────────────────────────────────────────
# EVENT STREAM
# ─────────────────────────────────────────────

class EventStream:
    """Thin wrapper around ContextManager for backward compatibility."""
    def __init__(self, session_id: str = ""):
        self._ctx = ContextManager(session_id or uuid.uuid4().hex[:8])

    @property
    def tool_call_count(self) -> int:
        return self._ctx.tool_call_count

    @tool_call_count.setter
    def tool_call_count(self, v):
        self._ctx.tool_call_count = v

    @property
    def start_time(self) -> float:
        return self._ctx.start_time

    def add(self, role: str, content):
        if role == "user":
            self._ctx.add_user(content)
        else:
            self._ctx.add_assistant(content)

    def inject_system(self, event_type: str, content: str):
        self._ctx.inject_event(event_type, content)

    def to_messages(self) -> List[Dict]:
        # Apply stale compaction before building message list
        self._ctx.apply_stale_compaction()
        return self._ctx.to_messages()

    def get_system_with_cache(self, system_prompt: str) -> List[Dict]:
        return self._ctx.get_system_with_cache_control(system_prompt)

    def needs_summarization(self) -> bool:
        return self._ctx.needs_summarization()

    async def summarize(self, client) -> bool:
        return await self._ctx.summarize(client)

    def compact_result(self, tool_name: str, result: str, tool_use_id: str) -> str:
        return self._ctx.compact_tool_result(tool_name, result, tool_use_id)

    def estimate_chars(self) -> int:
        return self._ctx.estimate_chars()

    def stats(self) -> Dict:
        return self._ctx.stats()


# ─────────────────────────────────────────────
# AGENT SESSION
# ─────────────────────────────────────────────

class AgentSession:
    MAX_ITERATIONS = 60

    def __init__(self, task: str, terminal_manager, browser_manager, file_manager,
                 anthropic_api_key: str, session_id: Optional[str] = None):
        self.task = task
        self.session_id = session_id or uuid.uuid4().hex
        self.api_key = anthropic_api_key
        self.stream = EventStream(session_id=self.session_id)
        self.executor = ToolExecutor(browser_manager, file_manager, self.session_id)
        self.loop_detector = LoopDetector()
        self.status = "idle"
        self.result: Optional[Dict] = None
        self._user_messages: List[str] = []

    async def _notify_user(self, message: str):
        self._user_messages.append(message)

    async def run(self) -> AsyncGenerator[Dict, None]:
        self.status = "running"
        await self.executor.initialize(notify_callback=self._notify_user)

        try:
            import anthropic as ant
            client = ant.Anthropic(api_key=self.api_key)
        except ImportError:
            yield {"type": "error", "message": "anthropic not installed — pip install anthropic"}
            return

        tools = build_tool_definitions()

        # Register session in memory
        memory_store.start_session(self.session_id, self.task)

        # Initialize event stream
        self.stream.add("user", self.task)

        # Inject Datasource documentation as Datasource event
        self.stream.inject_system("datasource", DATASOURCE_DOCS)

        # Inject persistent memory as Knowledge event (cross-session learning)
        relevant_memory = memory_store.get_relevant(self.task)
        if relevant_memory:
            self.stream.inject_system("knowledge", relevant_memory)

        # Dedicated planner LLM call (Peak Ji: eliminates 30% token waste from todo.md updates)
        try:
            plan_obj = await planner_agent.plan(self.task, client, context=relevant_memory[:500] if relevant_memory else None)
            plan = planner_agent.format_for_stream(plan_obj)
        except Exception:
            plan_obj = planner_agent._heuristic_plan(self.task)
            plan = planner_agent.format_for_stream(plan_obj)

        self.stream.inject_system("plan", plan)

        # Write lightweight todo.md (plan reference only, not constantly updated)
        await self.executor.execute("text_editor", {
            "command": "write",
            "path": "/home/ubuntu/todo.md",
            "content": f"# Task\n{self.task}\n\n## Plan\n{plan}\n\n## Status\n- [ ] In progress\n"
        })

        yield {"type": "start", "session_id": self.session_id, "task": self.task}
        yield {"type": "plan", "plan": plan}

        iteration = 0
        while iteration < self.MAX_ITERATIONS:
            iteration += 1

            # Loop detection
            looping, reason = self.loop_detector.is_looping()
            if looping:
                hint = self.loop_detector.escape_hint()
                self.stream.inject_system("observation", f"[LOOP DETECTED: {reason}]\n{hint}")
                yield {"type": "warning", "message": f"Loop: {reason}"}
                if self.loop_detector.loop_count >= 3:
                    yield {"type": "error", "message": "Stuck in loop — stopping"}
                    break

            yield {"type": "thinking", "iteration": iteration, "stats": self.stream.stats()}

            messages = self.stream.to_messages()

            # Check pre-rot threshold before calling LLM
            if self.stream.needs_summarization():
                yield {"type": "info", "message": "Context approaching rot threshold — summarizing..."}
                await self.stream.summarize(client)

            try:
                # KV-cache: pass system as list with cache_control for 10x cost reduction
                system_with_cache = self.stream.get_system_with_cache(SYSTEM_PROMPT)
                response = client.messages.create(
                    model="claude-sonnet-4-5",
                    max_tokens=8192,
                    system=system_with_cache,
                    tools=tools,
                    messages=messages,
                    extra_headers={"anthropic-beta": "prompt-caching-2024-07-31"},
                )
            except Exception as e:
                yield {"type": "error", "message": f"API error: {e}"}
                break

            self.stream.add("assistant", response.content)
            self.stream.tool_call_count += len([b for b in response.content if b.type == "tool_use"])

            texts = [b.text for b in response.content if hasattr(b, "text") and b.text]
            if texts:
                yield {"type": "thought", "text": "\n".join(texts)}

            if response.stop_reason == "end_turn":
                self.status = "done"
                self.result = {"summary": "\n".join(texts), "iterations": iteration,
                               "tool_calls": self.stream.tool_call_count}
                yield {"type": "done", "result": self.result}
                break

            tool_blocks = [b for b in response.content if b.type == "tool_use"]
            if not tool_blocks:
                self.status = "done"
                yield {"type": "done", "result": {"summary": "\n".join(texts)}}
                break

            tool_results = []
            for tb in tool_blocks:
                args_str = json.dumps(tb.input, sort_keys=True, default=str)
                self.loop_detector.record(tb.name, args_str)

                yield {"type": "action", "tool": tb.name,
                       "input": {k: str(v)[:200] for k, v in tb.input.items()}}

                result = await self.executor.execute(tb.name, tb.input)

                # Handle signals
                if result.startswith("IDLE:"):
                    self.status = "done"
                    self.result = {"summary": result[5:], "iterations": iteration,
                                   "tool_calls": self.stream.tool_call_count}
                    tool_results.append({"type": "tool_result", "tool_use_id": tb.id, "content": "Entering idle."})
                    self.stream.add("user", tool_results)
                    yield {"type": "done", "result": self.result}
                    await self.executor.cleanup()
                    return

                if result.startswith("NOTIFY_USER:"):
                    yield {"type": "user_message", "message": result[12:], "blocking": False}
                elif result.startswith("ASK_USER:"):
                    yield {"type": "user_message", "message": result[9:], "blocking": True}

                # COMPACTION: large results saved to file, compact ref in context
                # Peak Ji: "full version stored in sandbox, compact version = file path"
                # Error retention: NEVER remove errors — keep in context for adaptation
                is_error = result.startswith("ERROR") or "Traceback" in result
                if not is_error:
                    result = self.stream.compact_result(tb.name, result, tb.id)
                # Errors kept full — "erasing failure removes evidence" - Peak Ji

                self.stream.inject_system("observation", f"[{tb.name}] → {result[:300]}")
                yield {"type": "observation", "tool": tb.name, "output": result[:500]}

                tool_results.append({"type": "tool_result", "tool_use_id": tb.id, "content": result})

            self.stream.add("user", tool_results)

        if self.status == "running":
            self.status = "timeout"
            yield {"type": "timeout", "message": f"Max iterations ({self.MAX_ITERATIONS}) reached",
                   "stats": self.stream.stats()}

        # Post-task: extract and store knowledge for future sessions
        try:
            conv_history = "\n".join(
                f"{e.get('role','?')}: {str(e.get('content',''))[:200]}"
                for e in self.stream._ctx._events[-20:]
            )
            await knowledge_manager.extract_and_store(conv_history, client)
        except Exception as e:
            logger.debug(f"Knowledge extraction skipped: {e}")

        # Complete session in memory store
        memory_store.complete_session(
            self.session_id,
            summary=self.result.get("summary", "") if self.result else "",
            tool_calls=self.stream.tool_call_count,
            success=self.status == "done",
        )

        await self.executor.cleanup()

# ─────────────────────────────────────────────
# REGISTRY
# ─────────────────────────────────────────────

class AgentRegistry:
    def __init__(self):
        self._sessions: Dict[str, AgentSession] = {}
        self._lock = asyncio.Lock()

    async def create(self, task: str, tm, bm, fm, api_key: str) -> AgentSession:
        async with self._lock:
            s = AgentSession(task=task, terminal_manager=tm, browser_manager=bm,
                             file_manager=fm, anthropic_api_key=api_key)
            self._sessions[s.session_id] = s
            return s

    def get(self, sid: str) -> Optional[AgentSession]:
        return self._sessions.get(sid)

    def list_all(self) -> List[Dict]:
        return [{
            "session_id": sid,
            "status": s.status,
            "task": s.task[:100],
            "tool_calls": s.stream.tool_call_count,
            "elapsed_s": s.stream.stats()["elapsed_s"],
        } for sid, s in self._sessions.items()]

    async def cleanup_old(self, max_age_s: int = 3600):
        async with self._lock:
            now = time.time()
            stale = [sid for sid, s in self._sessions.items()
                     if s.status in ("done", "timeout", "error")
                     and (now - s.stream.start_time) > max_age_s]
            for sid in stale:
                del self._sessions[sid]


agent_registry = AgentRegistry()
