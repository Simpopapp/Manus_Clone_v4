"""
Authentication API Routes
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

from app.core.config import settings

router = APIRouter()
router_neko = APIRouter()
router_vnc = APIRouter()


@router.get("/pre-auth")
async def code_server_pre_auth(request: Request):
    return JSONResponse(
        {
            "authenticated": True,
            "domain": settings.code_server_domain,
            "port": settings.code_server_port,
        }
    )


@router.get("/auth")
async def code_server_auth(request: Request):
    return {
        "authenticated": True,
        "password": settings.code_server_password,
        "domain": settings.code_server_domain,
    }


@router_neko.get("/pre-auth")
async def neko_pre_auth(request: Request):
    return JSONResponse(
        {
            "authenticated": True,
            "admin_password": settings.neko_admin_password,
            "user_password": settings.neko_user_password,
        }
    )


@router_vnc.get("/pre-auth")
async def vnc_pre_auth(request: Request):
    return JSONResponse({"authenticated": True, "display": ":0"})
