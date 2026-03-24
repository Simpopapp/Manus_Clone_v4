"""
Manus Clone v3 — Connector Manager
Replica app.tools.github_auth_manager e app.tools.google_drive_auth_manager
confirmados nos logs do Manus.

Logs confirmaram:
- "Processing GitHub authentication..."
- "GH_TOKEN is empty, logging out from GitHub..."
- "GitHub CLI logout completed"
- "Processing Google Drive authentication..."
- "GOOGLE_DRIVE_TOKEN is empty, clearing Google Drive auth..."
- "Clearing Google Drive authentication via rclone..."

Tokens chegam via POST /config/set-env → escritos em ~/.user_env
Cada sandbox carrega ~/.user_env antes de executar comandos (source ~/.user_env && ...)
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

USER_ENV_PATH = Path.home() / ".user_env"
SECRETS_DIR = Path.home() / ".secrets"


class GithubAuthManager:
    """
    Gerencia autenticação GitHub via gh CLI.
    Token injetado como GH_TOKEN env var.
    """

    async def setup(self, gh_token: str) -> dict:
        if not gh_token:
            return await self.logout()

        # Write token to user env
        self._write_user_env("GH_TOKEN", gh_token)

        # Configure gh CLI
        proc = await asyncio.create_subprocess_exec(
            "gh", "auth", "login", "--with-token",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate(input=gh_token.encode())

        if proc.returncode == 0:
            logger.info("GitHub authentication configured")

            # Configure git credential helper
            await asyncio.create_subprocess_exec(
                "git", "config", "--global", "credential.helper",
                "!gh auth git-credential",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            return {"success": True, "message": "GitHub authenticated"}
        else:
            logger.warning(f"GitHub login failed: {stderr.decode()}")
            return {"success": False, "error": stderr.decode()}

    async def logout(self) -> dict:
        logger.info("Logging out from GitHub...")

        # gh logout
        proc = await asyncio.create_subprocess_exec(
            "gh", "auth", "logout", "--hostname", "github.com", "-y",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

        # Clean git config
        for cmd in [
            ["git", "config", "--global", "--unset", "credential.helper"],
            ["git", "config", "--global", "--unset", "user.email"],
        ]:
            p = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
            )
            await p.communicate()

        self._write_user_env("GH_TOKEN", "")
        logger.info("GitHub CLI logout completed")
        return {"success": True, "message": "GitHub logged out"}

    def _write_user_env(self, key: str, value: str):
        """Update a single key in ~/.user_env"""
        USER_ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
        content = USER_ENV_PATH.read_text() if USER_ENV_PATH.exists() else ""
        lines = content.splitlines()
        key_line = f"export {key}=\"{value}\""
        prefix = f"export {key}="
        updated = [l for l in lines if not l.startswith(prefix)]
        updated.append(key_line)
        USER_ENV_PATH.write_text("\n".join(updated) + "\n")
        USER_ENV_PATH.chmod(0o644)


class GoogleDriveAuthManager:
    """
    Gerencia autenticação Google Drive via rclone.
    Token injetado como GOOGLE_DRIVE_TOKEN env var.
    """

    RCLONE_CONFIG = Path.home() / ".config" / "rclone" / "rclone.conf"

    async def setup(self, token: str) -> dict:
        if not token:
            return await self.clear()

        # Write rclone config with token
        self.RCLONE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        self.RCLONE_CONFIG.write_text(f"""[gdrive]
type = drive
token = {token}
scope = drive
""")
        self._write_user_env("GOOGLE_DRIVE_TOKEN", token)

        # Test the connection
        proc = await asyncio.create_subprocess_exec(
            "rclone", "lsd", "gdrive:",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()

        if proc.returncode == 0:
            logger.info("Google Drive authentication configured")
            return {"success": True, "message": "Google Drive authenticated"}
        else:
            logger.warning(f"Google Drive config failed: {stderr.decode()}")
            return {"success": False, "error": stderr.decode()}

    async def clear(self) -> dict:
        logger.info("Clearing Google Drive authentication...")

        if self.RCLONE_CONFIG.exists():
            self.RCLONE_CONFIG.unlink()
            logger.info("Rclone config removed")
        else:
            logger.info("Rclone config file does not exist, nothing to remove")

        self._write_user_env("GOOGLE_DRIVE_TOKEN", "")
        self._write_user_env("GOOGLE_WORKSPACE_CLI_TOKEN", "")
        logger.info("Google Drive authentication cleared")
        return {"success": True, "message": "Google Drive auth cleared"}

    def _write_user_env(self, key: str, value: str):
        USER_ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
        content = USER_ENV_PATH.read_text() if USER_ENV_PATH.exists() else ""
        lines = content.splitlines()
        key_line = f"export {key}=\"{value}\""
        prefix = f"export {key}="
        updated = [l for l in lines if not l.startswith(prefix)]
        updated.append(key_line)
        USER_ENV_PATH.write_text("\n".join(updated) + "\n")
        USER_ENV_PATH.chmod(0o644)

    async def list_files(self, path: str = "") -> dict:
        """List files in Google Drive via rclone."""
        remote_path = f"gdrive:{path}"
        proc = await asyncio.create_subprocess_exec(
            "rclone", "lsjson", remote_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode == 0:
            import json
            return {"success": True, "files": json.loads(stdout.decode())}
        return {"success": False, "error": stderr.decode()}

    async def download(self, remote_path: str, local_path: str) -> dict:
        """Download file from Google Drive."""
        proc = await asyncio.create_subprocess_exec(
            "rclone", "copy", f"gdrive:{remote_path}", str(Path(local_path).parent),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode == 0:
            return {"success": True, "local_path": local_path}
        return {"success": False, "error": stderr.decode()}


# Singletons
github_auth = GithubAuthManager()
gdrive_auth = GoogleDriveAuthManager()
