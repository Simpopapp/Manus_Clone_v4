"""
Browser API Routes
"""

try:
    from fastapi import APIRouter, Request, HTTPException, UploadFile, File, WebSocket
    from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
except ImportError:
    # Stub for testing without fastapi installed
    class _Stub:
        def __init__(self, *a, **kw): pass
        def __call__(self, *a, **kw): return self
        def get(self, *a, **kw): return lambda f: f
        def post(self, *a, **kw): return lambda f: f
        def delete(self, *a, **kw): return lambda f: f
        def websocket(self, *a, **kw): return lambda f: f
    APIRouter = _Stub
    Request = _Stub
    HTTPException = Exception
    UploadFile = _Stub
    File = _Stub
    WebSocket = _Stub
    StreamingResponse = _Stub
    JSONResponse = _Stub
    FileResponse = _Stub

try:
    from pydantic import BaseModel
except ImportError:
    from dataclasses import dataclass as _dc, field
    class BaseModel:
        """Minimal BaseModel shim using dataclasses."""
        def __init_subclass__(cls, **kw):
            super().__init_subclass__(**kw)
            _dc(cls)
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)
        @classmethod
        def model_validate(cls, data):
            return cls(**data)

from typing import Optional, Dict, Any

router = APIRouter()


class BrowserActionRequest(BaseModel):
    action: str
    params: Optional[Dict[str, Any]] = None


@router.get("/status")
async def get_browser_status(request: Request):
    bm = request.app.state.get("browser_manager")
    if not bm:
        from app.services.browser import BrowserManager

        bm = BrowserManager()

    status = await bm.get_browser_status()
    return status


@router.post("/action")
async def browser_action(request_data: BrowserActionRequest, request: Request):
    bm = request.app.state.get("browser_manager")
    if not bm:
        from app.services.browser import BrowserManager

        bm = BrowserManager()

    result = await bm.execute_action(request_data.action, request_data.params or {})
    return result
