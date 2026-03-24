"""Live screen and scheduler API routes."""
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

@router.post("/screen/start")
async def start_screen(request: Request):
    from app.services.screen import live_screen
    result = await live_screen.start()
    return result

@router.get("/screen/status")
async def screen_status(request: Request):
    from app.services.screen import live_screen
    return live_screen.status()

@router.post("/screen/stop")
async def stop_screen(request: Request):
    from app.services.screen import live_screen
    await live_screen.stop()
    return {"success": True}

class ScheduleRequest(BaseModel):
    task: str
    name: str = ""
    interval_seconds: Optional[int] = None
    run_at: Optional[float] = None
    cron: Optional[str] = None

@router.post("/scheduler/schedule")
async def schedule_task(req: ScheduleRequest, request: Request):
    from app.services.scheduler import scheduler
    return scheduler.schedule(
        task=req.task, name=req.name,
        interval_seconds=req.interval_seconds,
        run_at=req.run_at, cron=req.cron,
    )

@router.get("/scheduler/schedules")
async def list_schedules(request: Request):
    from app.services.scheduler import scheduler
    return {"schedules": scheduler.list_schedules()}

@router.delete("/scheduler/schedules/{schedule_id}")
async def unschedule(schedule_id: str, request: Request):
    from app.services.scheduler import scheduler
    return {"success": scheduler.unschedule(schedule_id)}

@router.get("/memory/stats")
async def memory_stats(request: Request):
    from app.services.memory import memory_store
    return memory_store.stats()
