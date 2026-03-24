"""
Email API Routes — using real EmailService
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

from typing import Optional, List
from app.services.email import email_service

router = APIRouter()
router_outlook = APIRouter()


class SendEmailRequest(BaseModel):
    to: str
    subject: str
    body: str
    cc: Optional[str] = None
    bcc: Optional[str] = None
    attachments: Optional[List[str]] = None
    save_draft: bool = False


@router.post("/send-or-save-draft")
async def gmail_send(request_data: SendEmailRequest, request: Request):
    return await email_service.send_gmail(
        to=request_data.to,
        subject=request_data.subject,
        body=request_data.body,
        cc=request_data.cc,
        bcc=request_data.bcc,
        attachments=request_data.attachments,
        save_draft=request_data.save_draft,
    )


@router_outlook.post("/send-or-save-draft")
async def outlook_send(request_data: SendEmailRequest, request: Request):
    return await email_service.send_outlook(
        to=request_data.to,
        subject=request_data.subject,
        body=request_data.body,
        cc=request_data.cc,
        attachments=request_data.attachments,
        save_draft=request_data.save_draft,
    )
