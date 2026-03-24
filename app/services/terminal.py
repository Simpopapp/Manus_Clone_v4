"""
Terminal Manager Service
Manages pseudo-terminals for command execution
"""

import os
import asyncio
import logging
import uuid
import pty
import select
import termios
import tty
import fcntl
import struct
import signal
from typing import Dict, Optional, Tuple
from dataclasses import dataclass, field
from collections import deque

logger = logging.getLogger(__name__)


@dataclass
class Terminal:
    id: str
    pid: int
    master_fd: int
    slave_fd: int
    output_buffer: deque = field(default_factory=lambda: deque(maxlen=10000))
    is_alive: bool = True
    working_dir: str = "/home/ubuntu"


class TerminalManager:
    def __init__(self):
        self.terminals: Dict[str, Terminal] = {}
        self._cleanup_task: Optional[asyncio.Task] = None

    async def initialize(self):
        logger.info("Terminal Manager initialized")
        self._cleanup_task = asyncio.create_task(self._cleanup_loop())

    async def _cleanup_loop(self):
        while True:
            try:
                await asyncio.sleep(60)
                self._cleanup_dead_terminals()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Cleanup loop error: {e}")

    def _cleanup_dead_terminals(self):
        dead = []
        for tid, term in self.terminals.items():
            if term.is_alive:
                try:
                    os.kill(term.pid, 0)
                except OSError:
                    term.is_alive = False
                    dead.append(tid)

        for tid in dead:
            self.close_terminal(tid)

    def create_terminal(
        self, rows: int = 24, cols: int = 80, cwd: Optional[str] = None
    ) -> str:
        terminal_id = f"term-{uuid.uuid4().hex[:8]}"

        master_fd, slave_fd = pty.openpty()

        pid = os.fork()

        if pid == 0:
            os.close(master_fd)

            os.setsid()
            fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

            os.chdir(cwd or os.path.expanduser("~"))

            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"

            for fd in range(3):
                try:
                    os.dup2(slave_fd, fd)
                except OSError:
                    pass

            if slave_fd > 2:
                os.close(slave_fd)

            shell = os.environ.get("SHELL", "/bin/bash")
            os.execvpe(shell, [shell], env)

        else:
            os.close(slave_fd)

            tty.setraw(master_fd)

            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(master_fd, termios.TIOCSWINSZ, winsize)

            terminal = Terminal(
                id=terminal_id,
                pid=pid,
                master_fd=master_fd,
                slave_fd=-1,
                working_dir=cwd or os.path.expanduser("~"),
            )
            self.terminals[terminal_id] = terminal

            logger.info(f"Created terminal {terminal_id} with PID {pid}")
            return terminal_id

    def write_to_terminal(self, terminal_id: str, data: str) -> bool:
        terminal = self.terminals.get(terminal_id)
        if not terminal or not terminal.is_alive:
            return False

        try:
            os.write(terminal.master_fd, data.encode("utf-8"))
            return True
        except OSError as e:
            logger.error(f"Write error for {terminal_id}: {e}")
            terminal.is_alive = False
            return False

    def resize_terminal(self, terminal_id: str, rows: int, cols: int) -> bool:
        terminal = self.terminals.get(terminal_id)
        if not terminal:
            return False

        try:
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(terminal.master_fd, termios.TIOCSWINSZ, winsize)
            return True
        except OSError:
            return False

    def read_from_terminal(self, terminal_id: str, timeout: float = 0.1) -> str:
        terminal = self.terminals.get(terminal_id)
        if not terminal or not terminal.is_alive:
            return ""

        output = []

        try:
            while True:
                ready, _, _ = select.select([terminal.master_fd], [], [], timeout)
                if not ready:
                    break

                try:
                    data = os.read(terminal.master_fd, 4096)
                    if not data:
                        terminal.is_alive = False
                        break

                    text = data.decode("utf-8", errors="replace")
                    output.append(text)
                    terminal.output_buffer.append(text)

                except OSError:
                    terminal.is_alive = False
                    break

        except Exception as e:
            logger.error(f"Read error for {terminal_id}: {e}")

        return "".join(output)

    async def read_output_async(self, terminal_id: str, timeout: float = 0.5) -> str:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, self.read_from_terminal, terminal_id, timeout
        )

    def kill_terminal(self, terminal_id: str) -> bool:
        terminal = self.terminals.get(terminal_id)
        if not terminal:
            return False

        try:
            os.kill(terminal.pid, signal.SIGTERM)
            try:
                os.waitpid(terminal.pid, os.WNOHANG)
            except ChildProcessError:
                pass
            terminal.is_alive = False
            return True
        except OSError:
            return False

    def close_terminal(self, terminal_id: str):
        terminal = self.terminals.pop(terminal_id, None)
        if terminal:
            try:
                if terminal.master_fd >= 0:
                    os.close(terminal.master_fd)
            except OSError:
                pass

            if not terminal.is_alive:
                try:
                    os.waitpid(terminal.pid, os.WNOHANG)
                except ChildProcessError:
                    pass

    def reset_terminal(self, terminal_id: str) -> str:
        # FIX #4: preserve cwd from old terminal, then close it, create new one
        # and re-register it under the SAME terminal_id so clients don't lose track
        old_term = self.terminals.get(terminal_id)
        cwd = old_term.working_dir if old_term else "/home/ubuntu"

        self.kill_terminal(terminal_id)
        self.close_terminal(terminal_id)

        # create_terminal returns a new UUID-based id — we remap it to the original
        new_uuid_id = self.create_terminal(cwd=cwd)
        if new_uuid_id in self.terminals:
            self.terminals[terminal_id] = self.terminals.pop(new_uuid_id)
            self.terminals[terminal_id].id = terminal_id

        return terminal_id  # FIX: return the SAME id the caller already knows

    def reset_all_terminals(self):
        for terminal_id in list(self.terminals.keys()):
            self.close_terminal(terminal_id)
        self.terminals.clear()
        logger.info("All terminals reset")

    def get_terminal_info(self, terminal_id: str) -> Optional[dict]:
        terminal = self.terminals.get(terminal_id)
        if not terminal:
            return None

        return {
            "id": terminal.id,
            "pid": terminal.pid,
            "is_alive": terminal.is_alive,
            "working_dir": terminal.working_dir,
            "buffer_size": len(terminal.output_buffer),
        }

    async def cleanup(self):
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass

        self.reset_all_terminals()
