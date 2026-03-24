"""
Text Editor API Routes — POST /text_editor
Replica fiel do endpoint confirmado nos logs do Manus.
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

from app.services.text_editor import TextEditorRequest, text_editor_service

router = APIRouter()

@router.post("/text_editor")
async def text_editor(req: TextEditorRequest, request: Request):
    text_editor_service.set_session(
        getattr(request.app.state, "current_session_id", "default")
    )
    result = text_editor_service.execute(
        command=req.command,
        path=req.path,
        content=req.content,
        old_str=req.old_str,
        new_str=req.new_str,
        start_line=req.start_line,
        end_line=req.end_line,
    )
    return result


@router.post("/init-sandbox")
async def init_sandbox(request: Request):
    """Replica do /init-sandbox confirmado nos logs."""
    import json
    body = await request.json()
    session_id = body.get("session_id", "")
    sandbox_id = body.get("sandbox_id", "")

    # Update session tracking
    if hasattr(request.app.state, "__dict__"):
        request.app.state.current_session_id = session_id

    # Setup directories
    import subprocess
    subprocess.run(
        ["mkdir", "-p", "/home/ubuntu/.secrets", "/home/ubuntu/skills",
         "/home/ubuntu/projects", "/home/ubuntu/research"],
        capture_output=True
    )

    return {
        "success": True,
        "session_id": session_id,
        "sandbox_id": sandbox_id,
        "message": "Sandbox initialized"
    }


@router.post("/config/set-env")
async def set_env(request: Request):
    """
    Replica do /config/set-env confirmado nos logs.
    Recebe configs de connectors e escreve em ~/.user_env
    """
    from app.services.connector_manager import github_auth, gdrive_auth
    import asyncio

    body = await request.json()
    configs = body.get("configs", [])
    processed = []

    for cfg in configs:
        name = cfg.get("name", "")
        value = cfg.get("value", "")

        if "GH_TOKEN" in name:
            result = await github_auth.setup(value)
            processed.append({"name": name, "result": result})
        elif "GOOGLE_DRIVE" in name or "GOOGLE_WORKSPACE" in name:
            result = await gdrive_auth.setup(value)
            processed.append({"name": name, "result": result})
        else:
            # Generic env var
            from pathlib import Path
            env_path = Path("/home/ubuntu/.user_env")
            env_path.parent.mkdir(parents=True, exist_ok=True)
            content = env_path.read_text() if env_path.exists() else ""
            lines = [l for l in content.splitlines() if not l.startswith(f"export {name}=")]
            lines.append(f'export {name}="{value}"')
            env_path.write_text("\n".join(lines) + "\n")
            processed.append({"name": name, "result": "set"})

    return {"success": True, "processed": len(processed), "configs": processed}


@router.post("/refresh/turn_token")
async def refresh_turn_token(request: Request):
    """Refresh WebRTC TURN token (stub — neko not required locally)."""
    return {"success": True, "message": "Turn token refreshed"}


@router.post("/renew-presigned-urls")
async def renew_presigned_urls(request: Request):
    """Renew S3 presigned URLs for session files."""
    return {"success": True, "urls_renewed": 0}
