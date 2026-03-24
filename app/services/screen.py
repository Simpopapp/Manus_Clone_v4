"""
Manus Clone v4 — Live Screen (Neko/noVNC equivalent)
Usuário vê o browser do agente ao vivo, exatamente como o "Manus's Computer".

Implementação:
- Xvfb cria display virtual :99
- Chromium roda no display virtual
- x11vnc expõe o display via VNC
- noVNC converte VNC para WebSocket (browser-accessible)
- Playwright conecta via CDP ao Chromium do display virtual

Resultado: usuário abre http://localhost:6080/vnc.html e vê o agente trabalhando.

Dependências do sistema:
  apt-get install -y xvfb x11vnc novnc websockify chromium-browser
"""

import asyncio
import logging
import os
import shutil
import signal
import time
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

DISPLAY = ":99"
VNC_PORT = 5900
NOVNC_PORT = 6080
CHROMIUM_DEBUG_PORT = 9222
SCREEN_RESOLUTION = "1280x900x24"


class LiveScreen:
    """
    Manages the virtual display stack: Xvfb + Chromium + x11vnc + noVNC.
    Once started, user can watch the agent at http://localhost:6080/vnc.html
    """

    def __init__(self):
        self._xvfb_proc = None
        self._chromium_proc = None
        self._x11vnc_proc = None
        self._novnc_proc = None
        self._running = False
        self._start_time = None

    @property
    def vnc_url(self) -> str:
        return f"http://localhost:{NOVNC_PORT}/vnc.html?autoconnect=true&resize=scale"

    @property
    def cdp_url(self) -> str:
        return f"ws://localhost:{CHROMIUM_DEBUG_PORT}"

    def is_available(self) -> bool:
        """Check if all required system tools are available."""
        required = ["Xvfb", "chromium-browser", "x11vnc"]
        for tool in required:
            if not shutil.which(tool) and not shutil.which(tool.lower()):
                logger.warning(f"Live screen: {tool} not found")
                return False
        return True

    async def start(self) -> Dict:
        """Start the full display stack."""
        if self._running:
            return {"success": True, "url": self.vnc_url, "already_running": True}

        if not self.is_available():
            return {
                "success": False,
                "error": "Required tools not installed",
                "install": "apt-get install -y xvfb x11vnc novnc websockify chromium-browser",
            }

        try:
            # 1. Start Xvfb
            self._xvfb_proc = await asyncio.create_subprocess_exec(
                "Xvfb", DISPLAY, "-screen", "0", SCREEN_RESOLUTION, "-ac",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.sleep(1.0)
            logger.info(f"Xvfb started on {DISPLAY}")

            # 2. Start Chromium on the virtual display
            ext_path = Path("/home/ubuntu/manus-helper")
            ext_args = []
            if ext_path.exists():
                ext_args = [
                    f"--load-extension={ext_path}",
                    f"--disable-extensions-except={ext_path}",
                ]

            chromium_cmd = [
                "chromium-browser",
                f"--display={DISPLAY}",
                f"--remote-debugging-port={CHROMIUM_DEBUG_PORT}",
                "--remote-debugging-address=0.0.0.0",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
                "--window-size=1280,900",
                "--start-maximized",
            ] + ext_args

            env = os.environ.copy()
            env["DISPLAY"] = DISPLAY

            self._chromium_proc = await asyncio.create_subprocess_exec(
                *chromium_cmd,
                env=env,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.sleep(2.0)
            logger.info(f"Chromium started with CDP on port {CHROMIUM_DEBUG_PORT}")

            # 3. Start x11vnc
            self._x11vnc_proc = await asyncio.create_subprocess_exec(
                "x11vnc", "-display", DISPLAY, "-port", str(VNC_PORT),
                "-nopw", "-shared", "-forever", "-quiet",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.sleep(0.5)
            logger.info(f"x11vnc started on port {VNC_PORT}")

            # 4. Start noVNC / websockify
            novnc_dir = self._find_novnc()
            if novnc_dir:
                self._novnc_proc = await asyncio.create_subprocess_exec(
                    "websockify", "--web", novnc_dir,
                    str(NOVNC_PORT), f"localhost:{VNC_PORT}",
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await asyncio.sleep(0.5)
                logger.info(f"noVNC started on port {NOVNC_PORT}")

            self._running = True
            self._start_time = time.time()

            return {
                "success": True,
                "vnc_url": self.vnc_url,
                "cdp_url": self.cdp_url,
                "display": DISPLAY,
                "message": f"Live screen ready — watch at: {self.vnc_url}",
            }

        except Exception as e:
            logger.error(f"Live screen start failed: {e}")
            await self.stop()
            return {"success": False, "error": str(e)}

    def _find_novnc(self) -> Optional[str]:
        """Find noVNC web directory."""
        candidates = [
            "/usr/share/novnc",
            "/usr/share/novnc/web",
            "/usr/local/share/novnc",
        ]
        for c in candidates:
            if Path(c).exists():
                return c
        return None

    async def stop(self):
        """Stop all screen processes."""
        for proc in [self._novnc_proc, self._x11vnc_proc, self._chromium_proc, self._xvfb_proc]:
            if proc:
                try:
                    proc.terminate()
                    await asyncio.sleep(0.2)
                    if proc.returncode is None:
                        proc.kill()
                except Exception:
                    pass

        self._xvfb_proc = None
        self._chromium_proc = None
        self._x11vnc_proc = None
        self._novnc_proc = None
        self._running = False
        logger.info("Live screen stopped")

    def status(self) -> Dict:
        return {
            "running": self._running,
            "vnc_url": self.vnc_url if self._running else None,
            "cdp_url": self.cdp_url if self._running else None,
            "uptime_s": int(time.time() - self._start_time) if self._start_time else 0,
            "available": self.is_available(),
        }


# Singleton
live_screen = LiveScreen()
