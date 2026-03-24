# Manus Clone Runtime

A complete clone of the Manus AI agentic system with full resource access capabilities.

## Features

- **66+ API Endpoints** - Complete API matching the original Manus sandbox runtime
- **Terminal Manager** - Full PTY support with multiple terminals
- **Browser Automation** - Playwright-based browser control with CDP
- **MCP Server** - Model Context Protocol implementation
- **Skills System** - Skill download and execution from S3
- **File Operations** - S3 upload/download with presigned URLs
- **WebDev Tools** - Git operations, project management
- **RSA Authentication** - Request signing and verification
- **OpenTelemetry** - Distributed tracing support

## Quick Start

```bash
cd /home/ubuntu/manus-clone
chmod +x start.sh
./start.sh
```

## API Endpoints

### File Operations
- `POST /file/files_exist` - Check file existence
- `POST /file/batch_read` - Batch read files
- `POST /file/upload_to_s3` - Upload to S3
- `POST /file/upload_files_to_s3` - Batch upload to S3
- `POST /file/multipart_upload_to_s3` - Multipart upload

### Terminal
- `POST /terminal/{id}/write` - Write to terminal
- `GET /terminal/{id}/view` - Read terminal output
- `POST /terminal/{id}/kill` - Kill terminal
- `POST /terminal/{id}/reset` - Reset terminal
- `POST /terminal/reset-all` - Reset all terminals

### Browser
- `GET /browser/status` - Get browser status
- `POST /browser/action` - Execute browser action

### WebDev
- `POST /webdev/init_project` - Initialize project
- `POST /webdev/git-sync-check` - Check git status
- `POST /webdev/git-push` - Push to git
- `POST /webdev/database` - Database operations

### Deploy
- `POST /deploy/create-webdev-project` - Create web project
- `POST /deploy/zip-and-upload` - Deploy via zip
- `POST /deploy/switch-version` - Switch versions

### Slides
- `POST /slide/init-project` - Initialize slide project
- `POST /slide/present` - Present slides
- `POST /slide/modify` - Modify slides

### Email
- `POST /gmail/send-or-save-draft` - Gmail integration
- `POST /outlook/send-or-save-draft` - Outlook integration

### Skills
- `POST /skills/sync-skills` - Sync skills from S3
- `POST /skills/package-skill` - Package a skill

### Utilities
- `GET /healthz` - Health check
- `GET /version` - Get version
- `GET /has-fuse` - Check FUSE availability

## Project Structure

```
manus-clone/
├── main.py                 # Main application
├── requirements.txt        # Dependencies
├── start.sh               # Startup script
├── app/
│   ├── api/               # API routes
│   │   ├── file_routes.py
│   │   ├── terminal_routes.py
│   │   ├── browser_routes.py
│   │   ├── webdev_routes.py
│   │   ├── deploy_routes.py
│   │   ├── slide_routes.py
│   │   ├── email_routes.py
│   │   ├── image_routes.py
│   │   ├── skills_routes.py
│   │   ├── utility_routes.py
│   │   └── auth_routes.py
│   ├── core/              # Core functionality
│   │   ├── config.py
│   │   └── auth.py
│   └── services/          # Service implementations
│       ├── terminal.py
│       ├── browser.py
│       ├── file.py
│       └── mcp_server.py
├── skills/                # Skills directory
├── scripts/              # Utility scripts
└── tests/                # Tests
```

## Authentication

The runtime uses RSA signature-based authentication:

```python
import time
import hashlib
import base64
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

# Generate headers
nonce = secrets.token_hex(16)
timestamp = str(int(time.time()))
data_to_sign = f"{nonce}:{timestamp}:{body}"

signature = base64.b64encode(
    private_key.sign(
        data_to_sign.encode('utf-8'),
        padding.PKCS1v15(),
        hashes.SHA256()
    )
).decode()

headers = {
    "x-signature": signature,
    "x-nonce": nonce,
    "x-timestamp": timestamp,
    "x-sandbox-token": "your-token"
}
```

## MCP Tools

Available MCP tools:
- `terminal_execute` - Execute commands in terminal
- `file_read` / `file_write` - File operations
- `browser_navigate` / `browser_screenshot` / `browser_click` - Browser control
- `run_python` - Execute Python code
- `git_operation` - Git operations
- `image_process` - Image processing (rmbg, resize)

## Browser Automation

The browser service uses Playwright with full DOM extraction:

```python
# Navigate to URL
await browser_manager.navigate("https://example.com")

# Take screenshot
result = await browser_manager.execute_action("screenshot", {"full_page": True})

# Extract DOM tree
result = await browser_manager.execute_action("extract_dom", {})

# Click element
await browser_manager.execute_action("click", {"selector": "#button"})
```

## Skills System

Skills are modular extensions stored as `.skill` files (ZIP archives):

```
skill-name/
├── SKILL.md           # Required - Skill definition
├── scripts/           # Executable scripts
├── references/        # Reference documentation
└── templates/         # File templates
```

## Environment Variables

Create a `.env` file:

```bash
APP_ENV=PROD
RUNTIME_API_HOST=https://api.manus.im
AWS_ACCESS_KEY_ID=your-key
AWS_SECRET_ACCESS_KEY=your-secret
AWS_REGION=us-east-1
S3_BUCKET=vida-private
ANTHROPIC_API_KEY=your-key
```

## License

MIT
