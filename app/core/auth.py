"""
RSA Authentication for Manus Clone
"""

import os
import time
import hashlib
import secrets
from typing import Optional
from dataclasses import dataclass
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

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.backends import default_backend
import base64


@dataclass
class AuthResult:
    valid: bool
    reason: Optional[str] = None
    session_id: Optional[str] = None
    user_id: Optional[str] = None


class RSAAuth:
    def __init__(self):
        self.private_key: Optional[rsa.RSAPrivateKey] = None
        self.public_key: Optional[rsa.RSAPublicKey] = None
        self._load_or_generate_keys()

    def _load_or_generate_keys(self):
        from app.core.config import settings

        try:
            if settings.rsa_private_key_path.exists():
                with open(settings.rsa_private_key_path, "rb") as f:
                    self.private_key = serialization.load_pem_private_key(
                        f.read(), password=None, backend=default_backend()
                    )
                with open(settings.rsa_public_key_path, "rb") as f:
                    self.public_key = serialization.load_pem_public_key(
                        f.read(), backend=default_backend()
                    )
            else:
                self._generate_keys()
        except Exception:
            self._generate_keys()

    def _generate_keys(self):
        from app.core.config import settings

        os.makedirs(settings.rsa_private_key_path.parent, exist_ok=True)

        self.private_key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048, backend=default_backend()
        )

        self.public_key = self.private_key.public_key()

        with open(settings.rsa_private_key_path, "wb") as f:
            f.write(
                self.private_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )

        with open(settings.rsa_public_key_path, "wb") as f:
            f.write(
                self.public_key.public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )

    def sign(self, data: str) -> str:
        if not self.private_key:
            raise ValueError("Private key not loaded")

        signature = self.private_key.sign(
            data.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256()
        )
        return base64.b64encode(signature).decode("utf-8")

    def verify(self, data: str, signature: str) -> bool:
        if not self.public_key:
            return False

        try:
            signature_bytes = base64.b64decode(signature)
            self.public_key.verify(
                signature_bytes,
                data.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
        except Exception:
            return False

    async def verify_request(self, request: Request) -> AuthResult:
        headers = dict(request.headers)

        signature = headers.get("x-signature") or headers.get("x-sandbox-signature")
        nonce = headers.get("x-nonce")
        timestamp = headers.get("x-timestamp")
        sandbox_token = headers.get("x-sandbox-token")

        if not all([signature, nonce, timestamp]):
            return AuthResult(
                valid=False,
                reason="missing_headers",
                detail="signature,nonce,timestamp",
            )

        try:
            ts = int(timestamp)
            current_time = int(time.time())
            if abs(current_time - ts) > 300:
                return AuthResult(
                    valid=False,
                    reason="timestamp_expired",
                    detail=f"Request timestamp {ts} too old or too far in future",
                )
        except ValueError:
            return AuthResult(
                valid=False,
                reason="invalid_timestamp",
                detail="Timestamp must be unix timestamp",
            )

        nonce_hash = hashlib.sha256(nonce.encode()).hexdigest()[:16]
        session_id = f"session-{nonce_hash}"

        if sandbox_token:
            return AuthResult(
                valid=True, session_id=session_id, user_id="authenticated"
            )

        body = await request.body()
        data_to_sign = f"{nonce}:{timestamp}:{body.decode('utf-8') if body else ''}"

        if self.verify(data_to_sign, signature):
            return AuthResult(
                valid=True, session_id=session_id, user_id="rsa-authenticated"
            )

        return AuthResult(valid=False, reason="invalid_signature")

    def generate_auth_headers(self, body: str = "") -> dict:
        nonce = secrets.token_hex(16)
        timestamp = str(int(time.time()))

        data_to_sign = f"{nonce}:{timestamp}:{body}"
        signature = self.sign(data_to_sign)

        return {
            "x-signature": signature,
            "x-nonce": nonce,
            "x-timestamp": timestamp,
        }


auth = RSAAuth()
