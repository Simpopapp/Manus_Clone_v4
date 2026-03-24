"""
Utility API Routes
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
import os
import json
from pathlib import Path

router = APIRouter()


class MountRequest(BaseModel):
    operation: str
    path: Optional[str] = None


class InitSandboxRequest(BaseModel):
    config: Optional[Dict[str, Any]] = None


@router.get("/")
async def utility_root():
    return {"message": "Utility API", "endpoints": ["/mount", "/init-sandbox"]}


@router.post("/mount")
async def mount_operation(request_data: MountRequest, request: Request):
    if request_data.operation == "list":
        return {
            "mounts": [
                {"path": "/home/ubuntu", "type": "home"},
                {"path": "/tmp", "type": "temp"},
                {"path": "/projects", "type": "projects"},
            ]
        }
    return {"success": True, "operation": request_data.operation}


@router.post("/init-sandbox")
async def init_sandbox(request_data: InitSandboxRequest, request: Request):
    return {"success": True, "sandbox_id": "clone-sandbox", "initialized": True}


@router.get("/config/github-auth-status")
async def github_auth_status(request: Request):
    return {"authenticated": False, "username": None}


@router.post("/config/set-env")
async def set_env(request: Request):
    return {"success": True}


@router.post("/refresh/turn_token")
async def refresh_turn_token(request: Request):
    return {"success": True, "ice_servers": []}


@router.post("/renew-presigned-urls")
async def renew_presigned_urls(request: Request):
    return {"success": True, "urls": []}


@router.post("/notify-manus-browser-config-update")
async def notify_browser_config_update(request: Request):
    return {"success": True}


@router.post("/clear-browser-data")
async def clear_browser_data(request: Request):
    return {"success": True}
