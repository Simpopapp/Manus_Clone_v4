"""
Utility functions for Manus Clone
"""

import hashlib
import hmac
import base64
import json
import time
import secrets
from typing import Any, Dict, Optional
from datetime import datetime, timedelta


def generate_nonce(length: int = 16) -> str:
    """Generate a random nonce"""
    return secrets.token_hex(length)


def generate_session_id() -> str:
    """Generate a unique session ID"""
    timestamp = int(time.time() * 1000)
    random_part = secrets.token_hex(8)
    return f"session-{timestamp}-{random_part}"


def compute_hash(data: str, algorithm: str = "sha256") -> str:
    """Compute hash of data"""
    hash_obj = hashlib.new(algorithm)
    hash_obj.update(data.encode("utf-8"))
    return hash_obj.hexdigest()


def compute_hmac(key: str, data: str, algorithm: str = "sha256") -> str:
    """Compute HMAC"""
    hmac_obj = hmac.new(key.encode(), data.encode(), hashlib.new(algorithm))
    return base64.b64encode(hmac_obj.digest()).decode()


def encode_base64(data: bytes) -> str:
    """Encode bytes to base64"""
    return base64.b64encode(data).decode()


def decode_base64(data: str) -> bytes:
    """Decode base64 to bytes"""
    return base64.b64decode(data)


def truncate_string(s: str, max_length: int = 1000, suffix: str = "...") -> str:
    """Truncate string to max length"""
    if len(s) <= max_length:
        return s
    return s[: max_length - len(suffix)] + suffix


def parse_size(size_str: str) -> int:
    """Parse size string like '10MB' to bytes"""
    units = {
        "B": 1,
        "KB": 1024,
        "MB": 1024**2,
        "GB": 1024**3,
        "TB": 1024**4,
    }
    size_str = size_str.upper().strip()
    for unit, multiplier in units.items():
        if size_str.endswith(unit):
            return int(float(size_str[: -len(unit)]) * multiplier)
    return int(size_str)


def format_size(size_bytes: int) -> str:
    """Format bytes to human readable size"""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size_bytes < 1024:
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.2f} PB"


def sanitize_filename(filename: str) -> str:
    """Sanitize filename by removing dangerous characters"""
    import re

    filename = re.sub(r"[^\w\s\-\.]", "_", filename)
    filename = re.sub(r"[\s]+", "-", filename)
    return filename.strip("-")


def merge_dicts(dict1: Dict, dict2: Dict) -> Dict:
    """Deep merge two dictionaries"""
    result = dict1.copy()
    for key, value in dict2.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def flatten_dict(d: Dict, parent_key: str = "", sep: str = ".") -> Dict:
    """Flatten nested dictionary"""
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        else:
            items.append((new_key, v))
    return dict(items)


def retry_on_exception(
    func, max_retries: int = 3, delay: float = 1.0, exceptions: tuple = (Exception,)
):
    """Retry function on exception"""
    import time

    for i in range(max_retries):
        try:
            return func()
        except exceptions as e:
            if i == max_retries - 1:
                raise
            time.sleep(delay * (i + 1))


def get_timestamp() -> int:
    """Get current timestamp in milliseconds"""
    return int(time.time() * 1000)


def format_timestamp(timestamp: int = None, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Format timestamp to string"""
    if timestamp is None:
        timestamp = get_timestamp()
    if timestamp > 1e12:
        timestamp = timestamp / 1000
    return datetime.fromtimestamp(timestamp).strftime(fmt)


def is_expired(timestamp: int, ttl_seconds: int = 300) -> bool:
    """Check if timestamp is expired"""
    current = int(time.time())
    if timestamp > 1e12:
        timestamp = timestamp / 1000
    return (current - timestamp) > ttl_seconds


class RateLimiter:
    """Simple rate limiter"""

    def __init__(self, max_requests: int = 100, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests: Dict[str, list] = {}

    def is_allowed(self, key: str) -> bool:
        """Check if request is allowed"""
        now = time.time()
        if key not in self.requests:
            self.requests[key] = []

        self.requests[key] = [
            ts for ts in self.requests[key] if now - ts < self.window_seconds
        ]

        if len(self.requests[key]) >= self.max_requests:
            return False

        self.requests[key].append(now)
        return True

    def get_remaining(self, key: str) -> int:
        """Get remaining requests"""
        now = time.time()
        if key not in self.requests:
            return self.max_requests

        self.requests[key] = [
            ts for ts in self.requests[key] if now - ts < self.window_seconds
        ]

        return max(0, self.max_requests - len(self.requests[key]))


class CircuitBreaker:
    """Circuit breaker pattern implementation"""

    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failures = 0
        self.last_failure_time = None
        self.state = "closed"

    def call(self, func, *args, **kwargs):
        """Call function with circuit breaker"""
        if self.state == "open":
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = "half-open"
            else:
                raise Exception("Circuit breaker is open")

        try:
            result = func(*args, **kwargs)
            if self.state == "half-open":
                self.state = "closed"
                self.failures = 0
            return result
        except Exception as e:
            self.failures += 1
            self.last_failure_time = time.time()
            if self.failures >= self.failure_threshold:
                self.state = "open"
            raise e

    @property
    def is_open(self) -> bool:
        """Check if circuit is open"""
        return self.state == "open"
