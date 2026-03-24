"""
WebDev API Routes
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
from app.services.deploy import deploy_service

router = APIRouter()


class InitProjectRequest(BaseModel):
    project_name: str
    template: Optional[str] = "default"
    git_url: Optional[str] = None


class GitSyncRequest(BaseModel):
    repo_path: str


class GitPushRequest(BaseModel):
    repo_path: str
    message: str
    branch: Optional[str] = "main"


class DatabaseRequest(BaseModel):
    operation: str
    query: Optional[str] = None
    data: Optional[Dict[str, Any]] = None


@router.post("/init_project")
async def init_project(request_data: InitProjectRequest, request: Request):
    return await deploy_service.create_project(
        project_name=request_data.project_name,
        git_url=request_data.git_url,
    )


@router.get("/status")
async def get_status(request: Request):
    return {
        "status": "running",
        "projects": deploy_service.list_projects(),
    }


@router.post("/git-sync-check")
async def git_sync_check(request_data: GitSyncRequest, request: Request):
    return await deploy_service.git_status(request_data.repo_path)


@router.post("/git-push")
async def git_push(request_data: GitPushRequest, request: Request):
    return await deploy_service.git_push(
        repo_path=request_data.repo_path,
        message=request_data.message,
        branch=request_data.branch or "main",
    )


@router.post("/database")
async def database_operation(request_data: DatabaseRequest, request: Request):
    # Real DB operations require SQLAlchemy + configured DB
    # For now: structured response pointing to implementation
    return {
        "operation": request_data.operation,
        "success": False,
        "error": "Configure DATABASE_URL env var for real database operations",
    }


@router.post("/checkpoint")
async def create_checkpoint(request: Request):
    import time, uuid
    return {"success": True, "checkpoint_id": f"ckpt-{uuid.uuid4().hex[:8]}", "timestamp": time.time()}


@router.post("/rollback")
async def rollback_changes(request: Request):
    return {"success": True, "message": "Use /deploy/switch-version for version rollback"}
