"""
Browser Manager Service
Manages Playwright browser automation with CDP support
"""

import os
import asyncio
import logging
import json
from typing import Optional, Dict, List, Any
from pathlib import Path
from dataclasses import dataclass
import base64
from PIL import Image
import io

logger = logging.getLogger(__name__)


@dataclass
class BrowserContext:
    page_id: str
    browser_type: str = "chromium"
    viewport_width: int = 1280
    viewport_height: int = 1029
    user_agent: Optional[str] = None


class BrowserManager:
    def __init__(self):
        self.playwright = None
        self.browser = None
        self.contexts: Dict[str, BrowserContext] = {}
        self._initialized = False
        self._lock = asyncio.Lock()

    async def initialize(self):
        if self._initialized:
            return

        async with self._lock:
            if self._initialized:
                return

            try:
                from playwright.async_api import async_playwright

                self.playwright = await async_playwright().start()

                self.browser = await self.playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-blink-features=AutomationControlled",
                        "--disable-features=DestroyProfileOnBrowserClose,Translate",
                    ],
                )

                self._initialized = True
                logger.info("Browser Manager initialized with Playwright")

            except Exception as e:
                logger.error(f"Failed to initialize browser: {e}")
                raise

    async def create_context(
        self,
        context_id: str,
        viewport_width: int = 1280,
        viewport_height: int = 1029,
        user_agent: Optional[str] = None,
    ) -> BrowserContext:
        await self.initialize()

        context = BrowserContext(
            page_id=context_id,
            viewport_width=viewport_width,
            viewport_height=viewport_height,
            user_agent=user_agent,
        )
        self.contexts[context_id] = context
        return context

    async def navigate(self, url: str, context_id: str = "default") -> Dict[str, Any]:
        await self.initialize()

        try:
            context = await self.browser.new_context(
                viewport={"width": 1280, "height": 1029},
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            )

            page = await context.new_page()

            response = await page.goto(url, wait_until="networkidle")

            result = {
                "url": page.url,
                "status": response.status if response else None,
                "title": await page.title(),
                "success": True,
            }

            await context.close()
            return result

        except Exception as e:
            logger.error(f"Navigation error: {e}")
            return {"success": False, "error": str(e)}

    async def execute_action(
        self, action: str, params: Dict[str, Any]
    ) -> Dict[str, Any]:
        await self.initialize()

        try:
            context = await self.browser.new_context(
                viewport={"width": 1280, "height": 1029}
            )
            page = await context.new_page()

            result = {"success": True}

            if action == "goto":
                url = params.get("url", "")
                result["url"] = await page.goto(url)

            elif action == "click":
                selector = params.get("selector", "")
                await page.click(selector)

            elif action == "type":
                selector = params.get("selector", "")
                text = params.get("text", "")
                await page.fill(selector, text)

            elif action == "screenshot":
                full_page = params.get("full_page", False)
                screenshot_bytes = await page.screenshot(full_page=full_page)
                result["screenshot"] = base64.b64encode(screenshot_bytes).decode()

            elif action == "get_html":
                result["html"] = await page.content()

            elif action == "evaluate":
                script = params.get("script", "")
                result["result"] = await page.evaluate(script)

            elif action == "extract_dom":
                result["dom"] = await self._extract_dom(page)

            elif action == "wait_for_selector":
                selector = params.get("selector", "")
                timeout = params.get("timeout", 30000)
                await page.wait_for_selector(selector, timeout=timeout)

            elif action == "get_element":
                selector = params.get("selector", "")
                result["element"] = await self._get_element_info(page, selector)

            elif action == "scroll":
                x = params.get("x", 0)
                y = params.get("y", 0)
                await page.evaluate(f"window.scrollTo({x}, {y})")

            await context.close()
            return result

        except Exception as e:
            logger.error(f"Action error: {e}")
            return {"success": False, "error": str(e)}

    async def _extract_dom(self, page) -> Dict[str, Any]:
        dom_script = """
        () => {
            function buildElementTree(el, parent = null, depth = 0) {
                if (!el || el.nodeType !== Node.ELEMENT_NODE) return null;
                
                const tagName = el.tagName.toUpperCase();
                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                
                let directText = '';
                for (let node of el.childNodes) {
                    if (node.nodeType === Node.TEXT_NODE) {
                        const text = node.textContent.trim();
                        if (text) directText += text + ' ';
                    }
                }
                directText = directText.trim();
                
                const children = [];
                for (let child of el.children) {
                    const childData = buildElementTree(child, el, depth + 1);
                    if (childData) children.push(childData);
                }
                
                const isImportant = ['IMG', 'SVG', 'CANVAS', 'VIDEO', 'IFRAME', 'TABLE', 
                                    'TR', 'TD', 'TH', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6'].includes(tagName);
                
                const hasValidSize = rect.height > 0 && rect.width > 0;
                const shouldRecord = isImportant || directText.length > 0 || children.length > 0;
                
                if (!shouldRecord && !hasValidSize) return null;
                
                let className = '';
                if (el.className) {
                    className = typeof el.className === 'string' ? el.className : el.className.baseVal || '';
                }
                
                return {
                    tag: tagName,
                    top: Math.round(rect.top),
                    bottom: Math.round(rect.bottom),
                    height: Math.round(rect.height),
                    width: Math.round(rect.width),
                    className: className.trim(),
                    id: el.id || '',
                    directText: directText || (tagName === 'IMG' ? (el.alt || 'no alt') : ''),
                    depth: depth,
                    children: children
                };
            }
            
            const tree = buildElementTree(document.body);
            const bodyRect = document.body.getBoundingClientRect();
            
            return {
                tree: tree,
                bodyHeight: Math.round(bodyRect.height),
                viewportHeight: window.innerHeight
            };
        }
        """

        return await page.evaluate(dom_script)

    async def _get_element_info(self, page, selector: str) -> Dict[str, Any]:
        script = f"""
        () => {{
            const el = document.querySelector('{selector}');
            if (!el) return null;
            
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            
            let className = '';
            if (el.className) {{
                className = typeof el.className === 'string' ? el.className : el.className.baseVal || '';
            }}
            
            return {{
                tag: el.tagName,
                top: Math.round(rect.top),
                bottom: Math.round(rect.bottom),
                left: Math.round(rect.left),
                right: Math.round(rect.right),
                width: Math.round(rect.width),
                height: Math.round(rect.height),
                className: className.trim(),
                id: el.id || '',
                text: el.textContent?.trim().substring(0, 500) || '',
                href: el.href || '',
                src: el.src || '',
                visible: style.display !== 'none' && style.visibility !== 'hidden'
            }};
        }}
        """

        return await page.evaluate(script)

    async def get_browser_status(self) -> Dict[str, Any]:
        return {
            "initialized": self._initialized,
            "browser_type": "chromium",
            "contexts_count": len(self.contexts),
            "viewport": {"width": 1280, "height": 1029},
        }

    async def cleanup(self):
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
        self._initialized = False
        logger.info("Browser Manager cleaned up")
