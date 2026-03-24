"""
Deploy API Routes — using real DeployService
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

from typing import Optional
from app.services.deploy import deploy_service

router = APIRouter()


class CreateProjectRequest(BaseModel):
    project_name: str
    framework: Optional[str] = "static"
    git_url: Optional[str] = None
    template: Optional[str] = None


class DeployRequest(BaseModel):
    project_path: str
    version: Optional[str] = None
    target: Optional[str] = "local"  # local | s3 | wasmer


class SwitchVersionRequest(BaseModel):
    project_name: str
    version: str


@router.post("/create-webdev-project")
async def create_webdev_project(request_data: CreateProjectRequest, request: Request):
    return await deploy_service.create_project(
        project_name=request_data.project_name,
        framework=request_data.framework or "static",
        git_url=request_data.git_url,
        template=request_data.template,
    )


@router.post("/zip-and-upload")
async def zip_and_upload(request_data: DeployRequest, request: Request):
    return await deploy_service.deploy(
        project_path=request_data.project_path,
        version=request_data.version,
        target=request_data.target or "local",
    )


@router.post("/switch-version")
async def switch_version(request_data: SwitchVersionRequest, request: Request):
    return await deploy_service.switch_version(
        request_data.project_name,
        request_data.version,
    )


@router.get("/list")
async def list_deployments(request: Request):
    projects = deploy_service.list_projects()
    return {
        "projects": [
            {
                "name": p,
                "versions": deploy_service.list_versions(p)
            }
            for p in projects
        ]
    }
