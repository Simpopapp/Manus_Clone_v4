"""
Slide API Routes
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

from typing import Optional, List, Dict, Any
from pathlib import Path
import json

router = APIRouter()


class InitSlideRequest(BaseModel):
    project_name: str
    template: Optional[str] = "default"


class ModifySlideRequest(BaseModel):
    slide_id: str
    changes: Dict[str, Any]


class UpdateStateRequest(BaseModel):
    slide_id: str
    state: Dict[str, Any]


@router.post("/init-project")
async def init_slide_project(request_data: InitSlideRequest, request: Request):
    project_path = Path.home() / "slides" / request_data.project_name
    project_path.mkdir(parents=True, exist_ok=True)

    slide_data = {"name": request_data.project_name, "slides": [], "current_slide": 0}

    (project_path / "slides.json").write_text(json.dumps(slide_data, indent=2))

    return {"success": True, "project_path": str(project_path), "slides": []}


@router.post("/present")
async def present_slides(slide_id: str, request: Request):
    return {
        "success": True,
        "slide_id": slide_id,
        "presentation_url": f"http://localhost:8080/slides/{slide_id}/present",
    }


@router.post("/upload-resources")
async def upload_slide_resources(request: Request):
    return {"success": True, "resources": []}


@router.post("/update-state")
async def update_slide_state(request_data: UpdateStateRequest, request: Request):
    return {"success": True, "slide_id": request_data.slide_id}


@router.post("/modify")
async def modify_slide(request_data: ModifySlideRequest, request: Request):
    return {"success": True, "slide_id": request_data.slide_id}


@router.get("/notes/{slide_id}")
async def get_slide_notes(slide_id: str, request: Request):
    return {"slide_id": slide_id, "notes": ""}


@router.post("/upload_template_image")
async def upload_template_image(request: Request):
    return {"success": True, "url": ""}
