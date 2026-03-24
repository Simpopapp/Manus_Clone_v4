# Lazy imports — only import what's available to avoid hard deps at load time
__all__ = []

try:
    from app.services.terminal import TerminalManager
    __all__.append("TerminalManager")
except ImportError:
    pass

try:
    from app.services.browser import BrowserManager
    __all__.append("BrowserManager")
except ImportError:
    pass

try:
    from app.services.file import FileManager
    __all__.append("FileManager")
except ImportError:
    pass
