"""
Configuration for Manus Clone — stdlib only, no pydantic_settings.
All values read from environment variables with sensible defaults.
"""

import os
from pathlib import Path


class Settings:
    def __init__(self):
        self._load_dotenv()   # load .env first so getenv picks it up

        self.app_env                = os.getenv("APP_ENV", "DEV")
        self.runtime_api_host       = os.getenv("RUNTIME_API_HOST", "https://api.manus.im")
        self.sandbox_id             = os.getenv("SANDBOX_ID", "clone-sandbox-001")
        self.host_id                = os.getenv("HOST_ID", "clone-host")

        self.code_server_port       = int(os.getenv("CODE_SERVER_PORT", "8329"))
        self.code_server_password   = os.getenv("CODE_SERVER_PASSWORD", "clone-password")
        self.code_server_domain     = os.getenv("CODE_SERVER_DOMAIN", "localhost")

        self.neko_admin_password    = os.getenv("NEKO_ADMIN_PASSWORD", "admin")
        self.neko_user_password     = os.getenv("NEKO_USER_PASSWORD", "user")
        self.sandbox_api_token      = os.getenv("SANDBOX_API_TOKEN", "sk-clone-token")

        self.aws_access_key_id      = os.getenv("AWS_ACCESS_KEY_ID")
        self.aws_secret_access_key  = os.getenv("AWS_SECRET_ACCESS_KEY")
        self.aws_region             = os.getenv("AWS_REGION", "us-east-1")
        self.s3_bucket              = os.getenv("S3_BUCKET", "")

        self.sentry_dsn             = os.getenv("SENTRY_DSN")
        self.otel_service_name      = os.getenv("OTEL_SERVICE_NAME", "manus-clone-runtime")

        self.rsa_private_key_path   = Path(os.getenv("RSA_PRIVATE_KEY_PATH",
                                      str(Path.home() / ".ssh" / "id_rsa")))
        self.rsa_public_key_path    = Path(os.getenv("RSA_PUBLIC_KEY_PATH",
                                      str(Path.home() / ".ssh" / "id_rsa.pub")))

        self.browser_display        = os.getenv("BROWSER_DISPLAY", ":99")
        self.browser_viewport_width  = int(os.getenv("BROWSER_VIEWPORT_WIDTH", "1280"))
        self.browser_viewport_height = int(os.getenv("BROWSER_VIEWPORT_HEIGHT", "900"))
        self.browser_download_dir   = Path(os.getenv("BROWSER_DOWNLOAD_DIR",
                                      str(Path.home() / "Downloads")))
        self.chrome_path            = os.getenv("CHROME_INSTANCE_PATH")

        self.skills_dir             = Path(os.getenv("SKILLS_DIR",
                                      str(Path.home() / "skills")))
        self.anthropic_api_key      = os.getenv("ANTHROPIC_API_KEY", "")

        self.browser_download_dir.mkdir(parents=True, exist_ok=True)
        self.skills_dir.mkdir(parents=True, exist_ok=True)

    def _load_dotenv(self):
        for env_file in [Path(".env"), Path.home() / ".env"]:
            if not env_file.exists():
                continue
            try:
                for line in env_file.read_text().splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("export "):
                        line = line[7:]
                    if "=" not in line:
                        continue
                    k, _, v = line.partition("=")
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k and k not in os.environ:
                        os.environ[k] = v
            except Exception:
                pass


settings = Settings()
