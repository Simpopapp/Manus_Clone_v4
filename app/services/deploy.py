"""
Manus Clone — Real Deploy Service
Substitui os mocks de deploy por implementação real:
- Static file server local (desenvolvimento)
- S3 + CloudFront (produção)
- Wasmer edge (quando configurado)
"""

import asyncio
import hashlib
import json
import logging
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

DEPLOYMENTS_DIR = Path.home() / "deployments"
DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)


class DeploymentRecord:
    def __init__(self, project_name: str, version: str, path: str, url: str):
        self.project_name = project_name
        self.version = version
        self.path = path
        self.url = url
        self.deployed_at = time.time()
        self.active = True

    def to_dict(self) -> Dict:
        return {
            "project_name": self.project_name,
            "version": self.version,
            "path": self.path,
            "url": self.url,
            "deployed_at": self.deployed_at,
            "active": self.active,
        }


class DeployService:
    """Handles real deployment of web projects."""

    def __init__(self):
        self._deployments: Dict[str, List[DeploymentRecord]] = {}
        self._active_server: Optional[asyncio.subprocess.Process] = None
        self._server_port = 8080
        self._load_registry()

    def _registry_path(self) -> Path:
        return DEPLOYMENTS_DIR / "registry.json"

    def _load_registry(self):
        p = self._registry_path()
        if p.exists():
            try:
                data = json.loads(p.read_text())
                self._deployments = data
            except Exception:
                self._deployments = {}

    def _save_registry(self):
        data = {
            k: [d.to_dict() if isinstance(d, DeploymentRecord) else d for d in v]
            for k, v in self._deployments.items()
        }
        self._registry_path().write_text(json.dumps(data, indent=2))

    # ── CREATE PROJECT ────────────────────────────────────────────────────────

    async def create_project(
        self,
        project_name: str,
        framework: str = "static",
        git_url: Optional[str] = None,
        template: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Initialize a new web project."""
        project_path = Path.home() / "projects" / project_name

        if project_path.exists():
            return {
                "success": True,
                "project_path": str(project_path),
                "note": "Project already exists",
                "url": f"http://localhost:{self._server_port}/projects/{project_name}/",
            }

        project_path.mkdir(parents=True, exist_ok=True)

        if git_url:
            proc = await asyncio.create_subprocess_exec(
                "git", "clone", git_url, str(project_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode != 0:
                return {"success": False, "error": stderr.decode()}
        else:
            # Create framework scaffold
            await self._scaffold(project_path, project_name, framework, template)

        # Init git if not already
        git_dir = project_path / ".git"
        if not git_dir.exists():
            await asyncio.create_subprocess_exec(
                "git", "-C", str(project_path), "init",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )

        return {
            "success": True,
            "project_path": str(project_path),
            "framework": framework,
            "url": f"http://localhost:{self._server_port}/projects/{project_name}/",
        }

    async def _scaffold(self, path: Path, name: str, framework: str, template: Optional[str]):
        """Create project files based on framework."""
        if framework in ("react", "vue", "next"):
            # Basic HTML shell that can be expanded
            (path / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{name}</title>
  <style>
    body {{ font-family: system-ui; max-width: 800px; margin: 2rem auto; padding: 0 1rem; }}
  </style>
</head>
<body>
  <h1>{name}</h1>
  <p>Project created with Manus Clone ({framework})</p>
  <div id="app"></div>
</body>
</html>""")
            (path / "package.json").write_text(json.dumps({
                "name": name.lower().replace(" ", "-"),
                "version": "1.0.0",
                "scripts": {"dev": "python3 -m http.server 3000", "build": "echo 'add build step'"}
            }, indent=2))
        else:
            # Static site
            (path / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>{name}</title>
  <style>body {{ font-family: system-ui; max-width: 800px; margin: 2rem auto; }}</style>
</head>
<body><h1>{name}</h1></body>
</html>""")

        (path / "README.md").write_text(f"# {name}\n\nCreated by Manus Clone.\n")

    # ── DEPLOY ────────────────────────────────────────────────────────────────

    async def deploy(
        self,
        project_path: str,
        version: Optional[str] = None,
        target: str = "local",  # local | s3 | wasmer
    ) -> Dict[str, Any]:
        """Deploy a project."""
        path = Path(project_path)
        if not path.exists():
            return {"success": False, "error": f"Project path not found: {project_path}"}

        project_name = path.name
        version = version or f"v{int(time.time())}"

        if target == "s3" and settings.aws_access_key_id:
            return await self._deploy_s3(path, project_name, version)
        elif target == "wasmer":
            return await self._deploy_wasmer(path, project_name, version)
        else:
            return await self._deploy_local(path, project_name, version)

    async def _deploy_local(self, path: Path, name: str, version: str) -> Dict[str, Any]:
        """Deploy to local directory and start/update file server."""
        deploy_path = DEPLOYMENTS_DIR / name / version
        deploy_path.mkdir(parents=True, exist_ok=True)

        # Copy project files
        if deploy_path.exists():
            shutil.rmtree(deploy_path)
        shutil.copytree(str(path), str(deploy_path), dirs_exist_ok=True)

        # Update symlink for "latest"
        latest_link = DEPLOYMENTS_DIR / name / "latest"
        if latest_link.exists() or latest_link.is_symlink():
            latest_link.unlink()
        latest_link.symlink_to(deploy_path)

        # Record deployment
        url = f"http://localhost:{self._server_port}/{name}/{version}/"
        record = DeploymentRecord(name, version, str(deploy_path), url)
        self._deployments.setdefault(name, []).append(record.to_dict())
        self._save_registry()

        # Ensure file server is running
        await self._ensure_file_server()

        return {
            "success": True,
            "project": name,
            "version": version,
            "path": str(deploy_path),
            "url": url,
            "latest_url": f"http://localhost:{self._server_port}/{name}/latest/",
        }

    async def _deploy_s3(self, path: Path, name: str, version: str) -> Dict[str, Any]:
        """Deploy to S3 bucket."""
        try:
            try:
                import boto3
            except ImportError:
                boto3 = None

            if boto3 is None:
                return {"success": False, "error": "boto3 not installed"}
            s3 = boto3.client("s3")
            bucket = settings.s3_bucket
            prefix = f"deployments/{name}/{version}/"

            uploaded = []
            for file in path.rglob("*"):
                if file.is_file():
                    key = prefix + str(file.relative_to(path))
                    content_type = self._guess_content_type(file)
                    s3.upload_file(
                        str(file), bucket, key,
                        ExtraArgs={"ContentType": content_type}
                    )
                    uploaded.append(key)

            url = f"https://{bucket}.s3.amazonaws.com/{prefix}index.html"
            record = DeploymentRecord(name, version, f"s3://{bucket}/{prefix}", url)
            self._deployments.setdefault(name, []).append(record.to_dict())
            self._save_registry()

            return {
                "success": True,
                "project": name,
                "version": version,
                "url": url,
                "files_uploaded": len(uploaded),
                "target": "s3",
            }
        except Exception as e:
            logger.error(f"S3 deploy failed: {e}")
            return {"success": False, "error": str(e)}

    async def _deploy_wasmer(self, path: Path, name: str, version: str) -> Dict[str, Any]:
        """Deploy to Wasmer edge (requires wasmer CLI)."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "wasmer", "deploy", "--publish",
                "--app-name", name,
                "--dir", str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()

            if proc.returncode == 0:
                url = f"https://{name}.wasmer.app"
                return {"success": True, "project": name, "url": url, "target": "wasmer"}
            else:
                return {"success": False, "error": stderr.decode(), "target": "wasmer"}
        except FileNotFoundError:
            return {"success": False, "error": "wasmer CLI not found — install from wasmer.io"}

    async def _ensure_file_server(self):
        """Start a simple HTTP file server for local deployments if not running."""
        if self._active_server and self._active_server.returncode is None:
            return  # already running

        try:
            self._active_server = await asyncio.create_subprocess_exec(
                "python3", "-m", "http.server", str(self._server_port),
                "--directory", str(DEPLOYMENTS_DIR),
                "--bind", "0.0.0.0",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            logger.info(f"File server started on port {self._server_port}")
            await asyncio.sleep(0.5)
        except Exception as e:
            logger.warning(f"Could not start file server: {e}")

    # ── VERSION MANAGEMENT ────────────────────────────────────────────────────

    async def switch_version(self, project_name: str, version: str) -> Dict[str, Any]:
        """Switch a project's 'latest' symlink to a specific version."""
        deploy_path = DEPLOYMENTS_DIR / project_name / version
        if not deploy_path.exists():
            return {"success": False, "error": f"Version {version} not found"}

        latest_link = DEPLOYMENTS_DIR / project_name / "latest"
        if latest_link.exists() or latest_link.is_symlink():
            latest_link.unlink()
        latest_link.symlink_to(deploy_path)

        return {
            "success": True,
            "project": project_name,
            "active_version": version,
            "url": f"http://localhost:{self._server_port}/{project_name}/latest/",
        }

    def list_versions(self, project_name: str) -> List[Dict]:
        return self._deployments.get(project_name, [])

    def list_projects(self) -> List[str]:
        return list(self._deployments.keys())

    # ── GIT OPERATIONS ────────────────────────────────────────────────────────

    async def git_push(
        self,
        repo_path: str,
        message: str,
        branch: str = "main",
    ) -> Dict[str, Any]:
        """Stage, commit, and push changes."""
        path = repo_path

        async def run_git(*args):
            proc = await asyncio.create_subprocess_exec(
                "git", "-C", path, *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await proc.communicate()
            return proc.returncode, out.decode(), err.decode()

        rc, out, err = await run_git("add", ".")
        if rc != 0:
            return {"success": False, "step": "add", "error": err}

        rc, out, err = await run_git("commit", "-m", message)
        if rc != 0 and "nothing to commit" not in out + err:
            return {"success": False, "step": "commit", "error": err}

        rc, out, err = await run_git("push", "origin", branch)
        if rc != 0:
            return {"success": False, "step": "push", "error": err}

        return {"success": True, "message": message, "branch": branch, "output": out}

    async def git_status(self, repo_path: str) -> Dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            "git", "-C", repo_path, "status", "--porcelain",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate()
        if proc.returncode != 0:
            return {"error": err.decode()}

        changes = [l for l in out.decode().strip().split("\n") if l]
        return {
            "clean": len(changes) == 0,
            "changes": changes,
            "change_count": len(changes),
        }

    # ── UTILS ─────────────────────────────────────────────────────────────────

    def _guess_content_type(self, path: Path) -> str:
        ext = path.suffix.lower()
        types = {
            ".html": "text/html",
            ".css": "text/css",
            ".js": "application/javascript",
            ".json": "application/json",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".svg": "image/svg+xml",
            ".woff2": "font/woff2",
        }
        return types.get(ext, "application/octet-stream")


# Singleton
deploy_service = DeployService()
