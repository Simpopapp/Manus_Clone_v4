"""
Manus Clone — Real Email Service
Substitui os mocks por envio real via SMTP (simples) ou APIs OAuth.
Suporte: SMTP genérico, Gmail via App Password, Outlook via Graph API.
"""

import asyncio
import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path
from typing import List, Optional, Dict, Any

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailConfig:
    """Email configuration from environment."""

    def __init__(self):
        import os
        self.smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user = os.getenv("SMTP_USER", "")
        self.smtp_password = os.getenv("SMTP_PASSWORD", "")
        self.from_name = os.getenv("SMTP_FROM_NAME", "Manus Agent")
        self.from_email = os.getenv("SMTP_FROM_EMAIL", self.smtp_user)

        # Microsoft Graph (Outlook)
        self.ms_tenant_id = os.getenv("MS_TENANT_ID", "")
        self.ms_client_id = os.getenv("MS_CLIENT_ID", "")
        self.ms_client_secret = os.getenv("MS_CLIENT_SECRET", "")

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_user and self.smtp_password)

    @property
    def outlook_configured(self) -> bool:
        return bool(self.ms_tenant_id and self.ms_client_id and self.ms_client_secret)


email_config = EmailConfig()


class EmailService:
    """Handles email send/draft operations."""

    async def send_gmail(
        self,
        to: str,
        subject: str,
        body: str,
        cc: Optional[str] = None,
        bcc: Optional[str] = None,
        attachments: Optional[List[str]] = None,
        save_draft: bool = False,
    ) -> Dict[str, Any]:
        """Send via SMTP (works for Gmail with App Password)."""
        if not email_config.smtp_configured:
            return {
                "success": False,
                "error": "SMTP not configured. Set SMTP_USER and SMTP_PASSWORD env vars.",
                "hint": "For Gmail: enable 2FA, create App Password at myaccount.google.com/apppasswords",
            }

        if save_draft:
            return await self._save_draft_local(to, subject, body, attachments)

        return await asyncio.get_event_loop().run_in_executor(
            None,
            self._send_smtp,
            to, subject, body, cc, bcc, attachments
        )

    def _send_smtp(
        self,
        to: str,
        subject: str,
        body: str,
        cc: Optional[str],
        bcc: Optional[str],
        attachments: Optional[List[str]],
    ) -> Dict[str, Any]:
        """Synchronous SMTP send (runs in executor)."""
        try:
            msg = MIMEMultipart()
            msg["From"] = f"{email_config.from_name} <{email_config.from_email}>"
            msg["To"] = to
            msg["Subject"] = subject
            if cc:
                msg["Cc"] = cc
            if bcc:
                msg["Bcc"] = bcc

            msg.attach(MIMEText(body, "html" if body.startswith("<") else "plain"))

            # Attachments
            recipients = [to] + ([cc] if cc else []) + ([bcc] if bcc else [])
            if attachments:
                for file_path in attachments:
                    p = Path(file_path)
                    if p.exists():
                        with open(p, "rb") as f:
                            part = MIMEBase("application", "octet-stream")
                            part.set_payload(f.read())
                        encoders.encode_base64(part)
                        part.add_header("Content-Disposition", f"attachment; filename={p.name}")
                        msg.attach(part)

            context = ssl.create_default_context()
            with smtplib.SMTP(email_config.smtp_host, email_config.smtp_port) as server:
                server.ehlo()
                server.starttls(context=context)
                server.login(email_config.smtp_user, email_config.smtp_password)
                server.sendmail(email_config.from_email, recipients, msg.as_string())

            return {
                "success": True,
                "to": to,
                "subject": subject,
                "method": "smtp",
            }
        except Exception as e:
            logger.error(f"SMTP send failed: {e}")
            return {"success": False, "error": str(e)}

    async def send_outlook(
        self,
        to: str,
        subject: str,
        body: str,
        cc: Optional[str] = None,
        attachments: Optional[List[str]] = None,
        save_draft: bool = False,
    ) -> Dict[str, Any]:
        """Send via Microsoft Graph API."""
        if not email_config.outlook_configured:
            return {
                "success": False,
                "error": "Outlook not configured. Set MS_TENANT_ID, MS_CLIENT_ID, MS_CLIENT_SECRET.",
            }

        try:
            import httpx

            # Get access token
            token_url = f"https://login.microsoftonline.com/{email_config.ms_tenant_id}/oauth2/v2.0/token"
            token_data = {
                "grant_type": "client_credentials",
                "client_id": email_config.ms_client_id,
                "client_secret": email_config.ms_client_secret,
                "scope": "https://graph.microsoft.com/.default",
            }

            async with httpx.AsyncClient() as client:
                token_resp = await client.post(token_url, data=token_data)
                token = token_resp.json().get("access_token")

                if not token:
                    return {"success": False, "error": "Could not get access token"}

                # Build message
                message = {
                    "subject": subject,
                    "body": {"contentType": "HTML" if body.startswith("<") else "Text", "content": body},
                    "toRecipients": [{"emailAddress": {"address": to}}],
                }
                if cc:
                    message["ccRecipients"] = [{"emailAddress": {"address": cc}}]

                endpoint = "/messages" if save_draft else "/sendMail"
                payload = {"message": message} if not save_draft else message

                resp = await client.post(
                    f"https://graph.microsoft.com/v1.0/me{endpoint}",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=payload,
                )

                if resp.status_code in (200, 201, 202):
                    return {
                        "success": True,
                        "to": to,
                        "subject": subject,
                        "method": "graph_api",
                        "saved_as_draft": save_draft,
                    }
                else:
                    return {"success": False, "error": resp.text}

        except ImportError:
            return {"success": False, "error": "httpx not installed"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def _save_draft_local(
        self,
        to: str,
        subject: str,
        body: str,
        attachments: Optional[List[str]],
    ) -> Dict[str, Any]:
        """Save email as .eml draft file locally."""
        drafts_dir = Path.home() / "email_drafts"
        drafts_dir.mkdir(parents=True, exist_ok=True)

        import time
        filename = f"draft_{int(time.time())}_{to.split('@')[0]}.eml"
        draft_path = drafts_dir / filename

        eml_content = f"""From: {email_config.from_email}
To: {to}
Subject: {subject}
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

{body}
"""
        draft_path.write_text(eml_content)

        return {
            "success": True,
            "saved_as_draft": True,
            "draft_path": str(draft_path),
            "to": to,
            "subject": subject,
        }


# Singleton
email_service = EmailService()
