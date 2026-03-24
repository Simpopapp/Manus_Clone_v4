"""
Agent API Routes
Expõe o agent loop via HTTP com streaming SSE.
"""

import asyncio
import json
import logging
from typing import Optional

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


from app.core.config import settings
from app.services.agent import agent_registry

logger = logging.getLogger(__name__)

router = APIRouter()


# ─────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────

class RunTaskRequest(BaseModel):
    task: str
    stream: bool = True


class StopRequest(BaseModel):
    session_id: str


# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def _sse_event(data: dict) -> str:
    """Format a dict as an SSE event."""
    return f"data: {json.dumps(data)}\n\n"


async def _stream_agent(session_id: str):
    """Generator that streams agent events as SSE."""
    session = agent_registry.get(session_id)
    if not session:
        yield _sse_event({"type": "error", "message": "Session not found"})
        return

    tm = None
    bm = None
    fm = None

    # Get managers from the app state (injected by lifespan)
    # We'll pull them from the registry via a stored reference on the session
    async for event in session.run():
        yield _sse_event(event)
        if event.get("type") in ("done", "error", "timeout"):
            break


# ─────────────────────────────────────────────
# ENDPOINTS
# ─────────────────────────────────────────────

@router.post("/run")
async def run_task(request_data: RunTaskRequest, request: Request):
    """
    Start an agent task.
    If stream=True: returns SSE stream of events.
    If stream=False: runs synchronously and returns final result.
    """
    api_key = settings.anthropic_api_key
    if not api_key:
        return {"success": False, "error": "ANTHROPIC_API_KEY not configured"}

    # Get shared managers from app state
    tm = getattr(request.app.state, "terminal_manager", None)
    bm = getattr(request.app.state, "browser_manager", None)
    fm = getattr(request.app.state, "file_manager", None)

    if not tm or not bm or not fm:
        return {"success": False, "error": "Services not initialized"}

    from app.services.agent import AgentSession
    session = AgentSession(
        task=request_data.task,
        terminal_manager=tm,
        browser_manager=bm,
        file_manager=fm,
        anthropic_api_key=api_key,
    )

    # Store in registry
    from app.services.agent import agent_registry
    agent_registry._sessions[session.session_id] = session

    if request_data.stream:
        async def event_generator():
            async for event in session.run():
                yield _sse_event(event)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "X-Session-Id": session.session_id,
            }
        )
    else:
        # Collect all events, return final result
        result = None
        async for event in session.run():
            if event.get("type") == "done":
                result = event.get("result")
            elif event.get("type") == "error":
                return {"success": False, "error": event.get("message"), "session_id": session.session_id}

        return {
            "success": True,
            "session_id": session.session_id,
            "result": result,
        }


@router.get("/sessions")
async def list_sessions(request: Request):
    """List all agent sessions."""
    return {
        "sessions": agent_registry.list_all()
    }


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, request: Request):
    """Get status of a specific session."""
    session = agent_registry.get(session_id)
    if not session:
        return {"error": "Session not found"}

    return {
        "session_id": session_id,
        "status": session.status,
        "task": session.task,
        "result": session.result,
        "stats": session.context.stats(),
    }


@router.post("/sessions/{session_id}/stop")
async def stop_session(session_id: str, request: Request):
    """Stop a running session."""
    session = agent_registry.get(session_id)
    if not session:
        return {"error": "Session not found"}

    session.status = "stopped"
    await session.executor.cleanup()
    return {"success": True, "session_id": session_id}


@router.delete("/sessions/cleanup")
async def cleanup_sessions(request: Request):
    """Remove old completed sessions."""
    await agent_registry.cleanup_completed(max_age_s=3600)
    return {"success": True}
