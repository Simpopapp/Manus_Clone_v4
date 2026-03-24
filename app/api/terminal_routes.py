"""
Terminal API Routes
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

router = APIRouter()


class WriteRequest(BaseModel):
    # FIX #3: accept both 'data' and 'input' — clients use either field name
    data: Optional[str] = None
    input: Optional[str] = None

    @property
    def text(self) -> str:
        return self.data or self.input or ""


class ResizeRequest(BaseModel):
    rows: int = 24
    cols: int = 80


@router.post("/{terminal_id}/write")
async def write_to_terminal(
    terminal_id: str, request_data: WriteRequest, request: Request
):
    tm = request.app.state.get("terminal_manager")
    if not tm:
        from app.services.terminal import TerminalManager

        tm = TerminalManager()
        await tm.initialize()

    if terminal_id not in tm.terminals:
        tm.create_terminal()

    # FIX #3: use .text property that handles both field names
    success = tm.write_to_terminal(terminal_id, request_data.text)

    return {"success": success, "terminal_id": terminal_id}


@router.get("/{terminal_id}/view")
async def view_terminal(terminal_id: str, request: Request):
    tm = request.app.state.get("terminal_manager")
    if not tm:
        from app.services.terminal import TerminalManager

        tm = TerminalManager()
        await tm.initialize()

    if terminal_id not in tm.terminals:
        return {"error": "Terminal not found"}, 404

    output = await tm.read_output_async(terminal_id)
    info = tm.get_terminal_info(terminal_id)

    return {"terminal_id": terminal_id, "output": output, "info": info}


@router.post("/{terminal_id}/kill")
async def kill_terminal(terminal_id: str, request: Request):
    tm = request.app.state.get("terminal_manager")
    if not tm:
        from app.services.terminal import TerminalManager

        tm = TerminalManager()
        await tm.initialize()

    success = tm.kill_terminal(terminal_id)
    return {"success": success, "terminal_id": terminal_id}


@router.post("/{terminal_id}/reset")
async def reset_terminal(terminal_id: str, request: Request):
    tm = request.app.state.get("terminal_manager")
    if not tm:
        from app.services.terminal import TerminalManager

        tm = TerminalManager()
        await tm.initialize()

    new_id = tm.reset_terminal(terminal_id)
    return {"success": True, "old_id": terminal_id, "new_id": new_id}


@router.post("/reset-all")
async def reset_all_terminals(request: Request):
    tm = request.app.state.get("terminal_manager")
    if not tm:
        from app.services.terminal import TerminalManager

        tm = TerminalManager()
        await tm.initialize()

    tm.reset_all_terminals()
    return {"success": True, "message": "All terminals reset"}
