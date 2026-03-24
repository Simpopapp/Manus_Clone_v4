"""
Manus Clone v3 — Text Editor Service
Replica fiel do comportamento confirmado nos logs do Manus:
- Validação de path com normalização Unicode
- Hash tracking (não faz upload se conteúdo não mudou)
- Upload automático para S3 (ou filesystem local como fallback)
- Suporte a write, append, str_replace, view, create
"""

import hashlib
import logging
import mimetypes
import os
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Hash cache: path → last content hash
_hash_cache: Dict[str, str] = {}


class TextEditorService:
    """
    Implementa os comandos do text_editor do Manus.
    Cada write faz upload para S3 se configurado, ou salva localmente.
    """

    def __init__(self, s3_client=None, s3_bucket: str = ""):
        self.s3_client = s3_client
        self.s3_bucket = s3_bucket
        self.session_id = ""

    def set_session(self, session_id: str):
        self.session_id = session_id

    # ── CORE COMMANDS ─────────────────────────────────────────────────────────

    def execute(self, command: str, path: str, **kwargs) -> Dict[str, Any]:
        """
        Dispatch text editor command.
        Commands: view, write, str_replace, create, append
        """
        resolved = self._validate_path(path, command)
        if "error" in resolved:
            return resolved
        path = resolved["path"]

        if command == "view":
            return self._view(path,
                              start_line=kwargs.get("start_line"),
                              end_line=kwargs.get("end_line"))

        elif command in ("write", "create"):
            return self._write(path,
                               content=kwargs.get("content", ""),
                               append=False)

        elif command == "append":
            return self._write(path,
                               content=kwargs.get("content", ""),
                               append=True)

        elif command == "str_replace":
            return self._str_replace(path,
                                     old_str=kwargs.get("old_str", ""),
                                     new_str=kwargs.get("new_str", ""))
        else:
            return {"error": f"Unknown command: {command}"}

    # ── INTERNAL ──────────────────────────────────────────────────────────────

    def _validate_path(self, path: str, command: str) -> Dict[str, Any]:
        """Validate and normalize path, matching Manus behavior from logs."""
        import unicodedata

        p = Path(path)

        if command in ("view", "str_replace", "append"):
            # For read/modify, path must exist (try NFD then NFC normalization)
            if p.exists():
                return {"path": str(p)}
            # Try NFD
            nfd = Path(unicodedata.normalize("NFD", str(p)))
            if nfd.exists():
                return {"path": str(nfd)}
            # Try NFC
            nfc = Path(unicodedata.normalize("NFC", str(p)))
            if nfc.exists():
                return {"path": str(nfc)}
            if command == "view":
                return {"error": f"Path not found: {path}"}

        # For write/create, ensure parent exists
        p.parent.mkdir(parents=True, exist_ok=True)
        return {"path": str(p)}

    def _view(self, path: str, start_line: Optional[int] = None,
              end_line: Optional[int] = None) -> Dict[str, Any]:
        p = Path(path)
        if p.is_dir():
            entries = sorted(p.iterdir())[:200]
            lines = []
            for e in entries:
                try:
                    sz = f"{e.stat().st_size:>10,}" if e.is_file() else "         -"
                    lines.append(f"{'FILE' if e.is_file() else ' DIR'}  {sz}  {e.name}")
                except OSError:
                    pass
            return {"type": "directory", "path": path, "content": "\n".join(lines)}

        try:
            text = p.read_text(errors="replace")
            all_lines = text.splitlines(keepends=True)
            sl = (start_line or 1) - 1
            el = end_line or len(all_lines)
            selected = all_lines[sl:el]
            content = "".join(selected)
            if len(content) > 15000:
                content = content[:7500] + f"\n[...truncated {len(content)-15000} chars...]\n" + content[-7500:]
            return {
                "type": "file",
                "path": path,
                "content": content,
                "total_lines": len(all_lines),
                "shown_lines": f"{sl+1}-{sl+len(selected)}",
            }
        except Exception as e:
            return {"error": f"Could not read {path}: {e}"}

    def _write(self, path: str, content: str, append: bool = False) -> Dict[str, Any]:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)

        # Hash check — skip upload if content unchanged
        content_hash = hashlib.sha256(content.encode()).hexdigest()[:20]
        prev_hash = _hash_cache.get(path)
        not_changed = (prev_hash == content_hash) and p.exists()

        if append:
            with open(p, "a", encoding="utf-8") as f:
                f.write(content)
            new_size = p.stat().st_size
        else:
            p.write_text(content, encoding="utf-8")
            new_size = len(content.encode())

        _hash_cache[path] = content_hash

        result = {
            "success": True,
            "path": path,
            "command": "append" if append else "write",
            "size_bytes": new_size,
            "content_hash": content_hash,
            "content_changed": not not_changed,
        }

        # Upload to S3 if configured and content actually changed
        if self.s3_client and self.s3_bucket and not not_changed:
            upload_result = self._upload_to_s3(path, content)
            result["s3_url"] = upload_result.get("url", "")
            result["s3_error"] = upload_result.get("error", "")

        logger.info(f"TextEditor write: {path} ({new_size} bytes, hash={content_hash}, changed={not not_changed})")
        return result

    def _str_replace(self, path: str, old_str: str, new_str: str) -> Dict[str, Any]:
        p = Path(path)
        try:
            content = p.read_text(errors="replace")
        except Exception as e:
            return {"error": f"Could not read {path}: {e}"}

        if old_str not in content:
            # Try to find a close match for better error message
            lines_with_partial = [
                i+1 for i, line in enumerate(content.splitlines())
                if old_str[:20] in line
            ]
            hint = f" (partial match on lines {lines_with_partial[:3]})" if lines_with_partial else ""
            return {"error": f"String not found in {path}{hint}:\n{old_str[:100]}"}

        count = content.count(old_str)
        if count > 1:
            return {"error": f"String found {count} times in {path} — must be unique for str_replace"}

        new_content = content.replace(old_str, new_str, 1)
        return self._write(path, new_content, append=False)

    def _upload_to_s3(self, path: str, content: str) -> Dict[str, Any]:
        """Upload file to S3 bucket using the session file structure from Manus."""
        try:
            import base64
            # Encode path as base64 like Manus does
            path_b64 = base64.urlsafe_b64encode(path.encode()).decode().rstrip("=")
            filename = Path(path).name
            ext = Path(path).suffix or ""
            mime = mimetypes.guess_type(path)[0] or "text/plain"

            import time
            ts = int(time.time() * 1000)
            s3_key = f"sessionFile/{self.session_id}/sandbox/{ts}_{path_b64}{ext}"

            self.s3_client.put_object(
                Bucket=self.s3_bucket,
                Key=s3_key,
                Body=content.encode("utf-8"),
                ContentType=mime,
            )

            url = f"https://{self.s3_bucket}.s3.amazonaws.com/{s3_key}"
            logger.info(f"Uploaded {filename} to S3: {url[:80]}...")
            return {"url": url}
        except Exception as e:
            logger.warning(f"S3 upload failed for {path}: {e}")
            return {"error": str(e)}


# ── FastAPI endpoint model ────────────────────────────────────────────────────

try:
    from pydantic import BaseModel
except ImportError:
    class BaseModel:
        def __init__(self, **kw): [setattr(self, k, v) for k, v in kw.items()]

class TextEditorRequest(BaseModel):
    command: str  # view | write | create | append | str_replace
    path: str
    content: str = ""
    old_str: str = ""
    new_str: str = ""
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    presigned_url: str = ""  # ignored locally, used by Manus to tell where to upload


# Singleton — initialized in lifespan
text_editor_service = TextEditorService()
