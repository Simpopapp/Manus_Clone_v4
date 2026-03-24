"""
Manus Clone v3 — Captcha Manager
Replica app.tools.browser.captcha_manager confirmado nos logs do Manus.
Log: "[CAPTCHA-MANAGER] Initialized with wait_time=30.0s, check_interval=5.0s"

Estratégia em camadas:
1. Detecção automática de captcha na página
2. Se 2captcha/anticaptcha configurado → resolve automaticamente
3. Caso contrário → notifica usuário para resolver manualmente (message_ask_user)
4. Timeout configurável com check_interval
"""

import asyncio
import logging
import os
import time
from typing import Any, Callable, Dict, Optional

import requests

logger = logging.getLogger(__name__)


class CaptchaManager:
    """
    Detecta e resolve captchas durante browser automation.
    Fallback: wait for human if no solver configured.
    """

    def __init__(
        self,
        wait_time: float = 30.0,
        check_interval: float = 5.0,
        solver_api_key: Optional[str] = None,
        notify_callback: Optional[Callable] = None,
    ):
        self.wait_time = wait_time
        self.check_interval = check_interval
        self.solver_api_key = solver_api_key or os.getenv("CAPTCHA_API_KEY", "")
        self.notify_callback = notify_callback  # called to ask user to solve
        logger.info(f"[CAPTCHA-MANAGER] Initialized with wait_time={wait_time}s, check_interval={check_interval}s")

    # ── DETECTION ─────────────────────────────────────────────────────────────

    CAPTCHA_SIGNALS = [
        # URL patterns
        "recaptcha", "hcaptcha", "captcha", "challenge",
        # Element selectors
        ".g-recaptcha", ".h-captcha", "#captcha",
        "iframe[src*='recaptcha']", "iframe[src*='hcaptcha']",
        "div[class*='captcha']", "div[id*='captcha']",
    ]

    async def is_captcha_present(self, page) -> bool:
        """Detect if current page has a captcha."""
        try:
            # Check URL
            url = page.url.lower()
            if any(s in url for s in ["recaptcha", "hcaptcha", "captcha", "challenge"]):
                return True

            # Check page content for captcha indicators
            found = await page.evaluate("""
                () => {
                    const signals = [
                        '.g-recaptcha', '.h-captcha', '#captcha',
                        'iframe[src*="recaptcha"]', 'iframe[src*="hcaptcha"]',
                        '[class*="captcha"]', '[id*="captcha"]',
                        'div[data-sitekey]', '.cf-challenge-running',
                    ];
                    return signals.some(s => {
                        try { return document.querySelector(s) !== null; }
                        catch { return false; }
                    });
                }
            """)
            return bool(found)
        except Exception:
            return False

    # ── SOLVING ───────────────────────────────────────────────────────────────

    async def handle_captcha(self, page, task_description: str = "") -> bool:
        """
        Main entry point. Returns True if captcha was solved/bypassed.
        """
        if not await self.is_captcha_present(page):
            return True  # No captcha, all good

        logger.info(f"[CAPTCHA-MANAGER] Captcha detected on: {page.url}")

        # Try automatic solving if API key available
        if self.solver_api_key:
            solved = await self._solve_automatically(page)
            if solved:
                logger.info("[CAPTCHA-MANAGER] Captcha solved automatically")
                return True

        # Fallback: ask user
        return await self._wait_for_human(page, task_description)

    async def _solve_automatically(self, page) -> bool:
        """Try to solve using 2captcha API (compatible with anti-captcha too)."""
        try:
            # Get sitekey from page
            sitekey = await page.evaluate("""
                () => {
                    const el = document.querySelector('[data-sitekey], .g-recaptcha, .h-captcha');
                    return el ? el.getAttribute('data-sitekey') : null;
                }
            """)

            if not sitekey:
                return False

            url = page.url

            # Submit to 2captcha
            resp = requests.post(
                "http://2captcha.com/in.php",
                data={
                    "key": self.solver_api_key,
                    "method": "userrecaptcha",
                    "googlekey": sitekey,
                    "pageurl": url,
                    "json": 1,
                },
                timeout=30
            ).json()

            if resp.get("status") != 1:
                logger.warning(f"[CAPTCHA-MANAGER] 2captcha submit failed: {resp}")
                return False

            task_id = resp["request"]
            logger.info(f"[CAPTCHA-MANAGER] Captcha submitted, task_id={task_id}")

            # Poll for result (max 120s)
            for _ in range(24):
                await asyncio.sleep(5)
                result = requests.get(
                    f"http://2captcha.com/res.php?key={self.solver_api_key}&action=get&id={task_id}&json=1",
                    timeout=10
                ).json()

                if result.get("status") == 1:
                    token = result["request"]
                    # Inject token into page
                    await page.evaluate(f"""
                        () => {{
                            const el = document.getElementById('g-recaptcha-response') ||
                                       document.querySelector('[id*="recaptcha-response"]');
                            if (el) {{ el.innerHTML = '{token}'; el.style.display = 'block'; }}
                            if (window.___grecaptcha_cfg) {{
                                const callbacks = Object.values(window.___grecaptcha_cfg.clients || {{}});
                                callbacks.forEach(c => {{
                                    if (c && c.S && c.S.callback) c.S.callback('{token}');
                                }});
                            }}
                        }}
                    """)
                    await asyncio.sleep(1)
                    return True

                if result.get("request") != "CAPCHA_NOT_READY":
                    logger.warning(f"[CAPTCHA-MANAGER] 2captcha error: {result}")
                    return False

            return False

        except Exception as e:
            logger.error(f"[CAPTCHA-MANAGER] Auto-solve failed: {e}")
            return False

    async def _wait_for_human(self, page, task_description: str) -> bool:
        """
        Notify user and wait for manual captcha solving.
        Like Manus's suggest_user_takeover='browser'.
        """
        if self.notify_callback:
            await self.notify_callback(
                f"A captcha was detected on the page ({page.url}). "
                f"Please solve it manually and I'll continue when done.\n"
                f"Task: {task_description}"
            )

        logger.info(f"[CAPTCHA-MANAGER] Waiting {self.wait_time}s for human to solve captcha...")
        deadline = time.time() + self.wait_time

        while time.time() < deadline:
            await asyncio.sleep(self.check_interval)
            if not await self.is_captcha_present(page):
                logger.info("[CAPTCHA-MANAGER] Captcha appears to be solved")
                return True

        logger.warning("[CAPTCHA-MANAGER] Captcha wait timeout — continuing anyway")
        return False


# Singleton
captcha_manager = CaptchaManager()
