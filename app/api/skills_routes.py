"""
Skills API Routes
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
from pathlib import Path
import zipfile
import json
try:
    import httpx
except ImportError:
    httpx = None
try:
    import boto3
except ImportError:
    boto3 = None
from app.core.config import settings

router = APIRouter()


class SyncSkillsRequest(BaseModel):
    skills: Optional[List[str]] = None


class PackageSkillRequest(BaseModel):
    skill_path: str
    version: Optional[str] = None


async def download_skill_from_s3(skill_name: str, version: str) -> Optional[Path]:
    try:
        s3_client = boto3.client("s3")

        key = f"{settings.s3_bucket_skills_path}/{skill_name}/{version}/{skill_name}.skill"

        skills_dir = settings.skills_dir
        skills_dir.mkdir(parents=True, exist_ok=True)

        local_path = skills_dir / f"{skill_name}.skill"

        s3_client.download_file(settings.s3_bucket, key, str(local_path))

        return local_path
    except Exception as e:
        print(f"Failed to download skill from S3: {e}")
        return None


def extract_skill(skill_path: Path) -> Optional[dict]:
    try:
        extract_dir = settings.skills_dir / skill_path.stem
        extract_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(skill_path, "r") as zip_ref:
            zip_ref.extractall(extract_dir)

        skill_md = extract_dir / "SKILL.md"
        if skill_md.exists():
            skill_info = {
                "name": skill_path.stem,
                "path": str(extract_dir),
                "description": skill_md.read_text()[:500],
            }
            return skill_info

        return None
    except Exception as e:
        print(f"Failed to extract skill: {e}")
        return None


@router.post("/sync-skills")
async def sync_skills(request_data: SyncSkillsRequest, request: Request):
    skills_dir = settings.skills_dir
    skills_dir.mkdir(parents=True, exist_ok=True)

    installed_skills = []

    for skill_dir in skills_dir.iterdir():
        if skill_dir.is_dir():
            skill_md = skill_dir / "SKILL.md"
            if skill_md.exists():
                installed_skills.append(
                    {"name": skill_dir.name, "path": str(skill_dir), "installed": True}
                )

    return {"success": True, "skills": installed_skills, "skills_dir": str(skills_dir)}


@router.post("/package-skill")
async def package_skill(request_data: PackageSkillRequest, request: Request):
    try:
        skill_path = Path(request_data.skill_path)

        if not skill_path.exists():
            return {"success": False, "error": "Skill path not found"}

        version = request_data.version or "1.0.0"
        output_path = settings.skills_dir / f"{skill_path.name}.skill"

        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(skill_path):
                for file in files:
                    file_path = Path(root) / file
                    arcname = file_path.relative_to(skill_path)
                    zipf.write(file_path, arcname)

        return {"success": True, "skill_path": str(output_path), "version": version}
    except Exception as e:
        return {"success": False, "error": str(e)}


import os
