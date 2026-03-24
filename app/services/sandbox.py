"""
Manus Clone — Sandbox Isolation
Um container Docker por sessão de agente.
Fallback: processo local quando Docker não disponível.
"""

import asyncio
import logging
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

SANDBOX_IMAGE = "manus-sandbox:latest"
SANDBOX_MEMORY = "512m"
SANDBOX_CPUS = "1.0"
SANDBOX_TIMEOUT = 3600  # 1 hora max por sessão


@dataclass
class SandboxConfig:
    session_id: str
    work_dir: str = "/home/ubuntu"
    memory: str = SANDBOX_MEMORY
    cpus: str = SANDBOX_CPUS
    timeout_s: int = SANDBOX_TIMEOUT
    env_vars: Dict[str, str] = field(default_factory=dict)
    mounts: List[str] = field(default_factory=list)


class DockerSandbox:
    """
    Wraps a Docker container as an isolated execution environment.
    Each AgentSession gets its own container with:
    - Isolated filesystem (no cross-session contamination)
    - Resource limits (memory + CPU)
    - Auto-cleanup on session end
    - Network access (for browser tools)
    """

    def __init__(self, config: SandboxConfig):
        self.config = config
        self.container_id: Optional[str] = None
        self.available = False

    async def start(self) -> bool:
        """Start the sandbox container. Returns True if successful."""
        if not await self._docker_available():
            logger.warning("Docker not available — running without isolation")
            return False

        try:
            # Build docker run command
            cmd = [
                "docker", "run", "-d",
                "--name", f"manus-{self.config.session_id[:12]}",
                "--memory", self.config.memory,
                "--cpus", self.config.cpus,
                "--network", "bridge",
                "--workdir", self.config.work_dir,
                "--rm",  # auto-remove on stop
            ]

            # Environment variables
            for k, v in self.config.env_vars.items():
                cmd += ["-e", f"{k}={v}"]

            # Volume mounts (read-only skills dir)
            skills_dir = Path("/mnt/skills")
            if skills_dir.exists():
                cmd += ["-v", f"{skills_dir}:/mnt/skills:ro"]

            cmd.append(SANDBOX_IMAGE)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()

            if proc.returncode == 0:
                self.container_id = stdout.decode().strip()
                self.available = True
                logger.info(f"Sandbox started: {self.container_id[:12]}")
                return True
            else:
                logger.error(f"Docker run failed: {stderr.decode()}")
                return False

        except Exception as e:
            logger.error(f"Sandbox start failed: {e}")
            return False

    async def exec(self, command: str, timeout: float = 30) -> Dict:
        """Execute a command in the sandbox container."""
        if not self.container_id:
            return await self._local_exec(command, timeout)

        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "exec", self.container_id,
                "/bin/bash", "-c", command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                return {"stdout": "", "stderr": "Command timed out", "returncode": -1}

            return {
                "stdout": stdout.decode(errors="replace"),
                "stderr": stderr.decode(errors="replace"),
                "returncode": proc.returncode,
            }
        except Exception as e:
            return {"stdout": "", "stderr": str(e), "returncode": -1}

    async def stop(self):
        """Stop and remove the sandbox container."""
        if not self.container_id:
            return

        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "stop", self.container_id,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.communicate()
            logger.info(f"Sandbox stopped: {self.container_id[:12]}")
        except Exception as e:
            logger.warning(f"Sandbox stop error: {e}")
        finally:
            self.container_id = None
            self.available = False

    async def _docker_available(self) -> bool:
        """Check if Docker daemon is accessible."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "info",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.communicate()
            return proc.returncode == 0
        except FileNotFoundError:
            return False

    async def _local_exec(self, command: str, timeout: float = 30) -> Dict:
        """Fallback: execute locally without Docker isolation."""
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd="/home/ubuntu",
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                return {"stdout": "", "stderr": "timeout", "returncode": -1}

            return {
                "stdout": stdout.decode(errors="replace"),
                "stderr": stderr.decode(errors="replace"),
                "returncode": proc.returncode,
            }
        except Exception as e:
            return {"stdout": "", "stderr": str(e), "returncode": -1}


class SandboxManager:
    """Manages sandbox lifecycle for all agent sessions."""

    def __init__(self):
        self._sandboxes: Dict[str, DockerSandbox] = {}

    async def create(self, session_id: str, **kwargs) -> DockerSandbox:
        config = SandboxConfig(session_id=session_id, **kwargs)
        sandbox = DockerSandbox(config)
        await sandbox.start()
        self._sandboxes[session_id] = sandbox
        return sandbox

    async def get(self, session_id: str) -> Optional[DockerSandbox]:
        return self._sandboxes.get(session_id)

    async def destroy(self, session_id: str):
        sandbox = self._sandboxes.pop(session_id, None)
        if sandbox:
            await sandbox.stop()

    async def destroy_all(self):
        for session_id in list(self._sandboxes.keys()):
            await self.destroy(session_id)

    def active_count(self) -> int:
        return len(self._sandboxes)


# Singleton
sandbox_manager = SandboxManager()


# ─────────────────────────────────────────────
# DOCKERFILE for the sandbox image
# Build with: docker build -t manus-sandbox:latest -f Dockerfile.sandbox .
# ─────────────────────────────────────────────

DOCKERFILE_CONTENT = """
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
ENV TERM=xterm-256color

RUN apt-get update && apt-get install -y \\
    python3 python3-pip python3-venv \\
    nodejs npm \\
    git curl wget \\
    libreoffice \\
    poppler-utils pdftk \\
    pandoc \\
    tesseract-ocr \\
    ffmpeg \\
    chromium-browser \\
    xvfb \\
    gcc \\
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --break-system-packages \\
    anthropic playwright \\
    pypdf pdfplumber reportlab \\
    python-pptx openpyxl pandas \\
    Pillow numpy \\
    fastapi uvicorn \\
    pydantic pydantic-settings \\
    boto3 aiofiles \\
    cryptography

RUN playwright install chromium --with-deps

RUN useradd -m -s /bin/bash ubuntu
WORKDIR /home/ubuntu
USER ubuntu

CMD ["/bin/bash"]
"""


def write_dockerfile(path: str = "./Dockerfile.sandbox"):
    """Write the sandbox Dockerfile to disk."""
    Path(path).write_text(DOCKERFILE_CONTENT.lstrip())
    print(f"Dockerfile written to {path}")
    print("Build with: docker build -t manus-sandbox:latest -f Dockerfile.sandbox .")
