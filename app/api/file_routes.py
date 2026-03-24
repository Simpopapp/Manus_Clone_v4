"""
File API Routes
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

from typing import List, Dict, Any, Optional

router = APIRouter()


class FileExistRequest(BaseModel):
    paths: List[str]


class BatchReadRequest(BaseModel):
    files: List[Dict[str, Any]]


class UploadToS3Request(BaseModel):
    path: str
    bucket: Optional[str] = "vida-private"
    key: Optional[str] = None


class UploadFilesToS3Request(BaseModel):
    files: List[Dict[str, str]]
    bucket: Optional[str] = "vida-private"


class MultipartUploadRequest(BaseModel):
    path: str
    bucket: Optional[str] = "vida-private"
    key: Optional[str] = None
    part_size: Optional[int] = 5242880


class StoreParallelTaskRequest(BaseModel):
    task_id: str
    results: Dict[str, Any]


@router.post("/files_exist")
async def check_files_exist(request_data: FileExistRequest, request: Request):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    results = await file_manager.check_files_exist(request_data.paths)
    return {"results": results}


@router.post("/files_exist_abs")
async def check_files_exist_abs(request_data: FileExistRequest, request: Request):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    results = await file_manager.check_files_exist_abs(request_data.paths)
    return {"results": results}


@router.post("/batch_read")
async def batch_read_files(request_data: BatchReadRequest, request: Request):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    results = await file_manager.batch_read(request_data.files)
    return {"results": results}


@router.post("/upload_to_s3")
async def upload_to_s3(request_data: UploadToS3Request, request: Request):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    result = await file_manager.upload_to_s3(
        request_data.path, request_data.bucket, request_data.key
    )
    return result


@router.post("/upload_files_to_s3")
async def upload_files_to_s3(request_data: UploadFilesToS3Request, request: Request):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    results = await file_manager.upload_files_to_s3(
        request_data.files, request_data.bucket
    )
    return {"results": results}


@router.post("/multipart_upload_to_s3")
async def multipart_upload_to_s3(
    request_data: MultipartUploadRequest, request: Request
):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    result = await file_manager.multipart_upload_to_s3(
        request_data.path, request_data.bucket, request_data.key, request_data.part_size
    )
    return result


@router.post("/store_parallel_tasks_result")
async def store_parallel_task(request_data: StoreParallelTaskRequest, request: Request):
    file_manager = request.app.state.get("file_manager")
    if not file_manager:
        from app.services.file import FileManager

        file_manager = FileManager()

    result = await file_manager.store_parallel_tasks_result(
        request_data.task_id, request_data.results
    )
    return result


@router.get("/")
async def file_root():
    return {
        "message": "File API",
        "endpoints": ["/file/files_exist", "/file/batch_read", "/file/upload_to_s3"],
    }
