"""Shared AI input guards and context formatting.

These helpers are used by the legacy AI routes and the assistant services so
that size limits and untrusted-data handling stay consistent. Context keys
that look like credentials/environment data are omitted so caller-supplied
context can never smuggle secrets into an LLM prompt.
"""
import os
import re

AI_MAX_MESSAGE_CHARS = int(os.getenv("AI_MAX_MESSAGE_CHARS", "4000"))
AI_MAX_MESSAGES = int(os.getenv("AI_MAX_MESSAGES", "20"))
AI_MAX_CONTEXT_CHARS = int(os.getenv("AI_MAX_CONTEXT_CHARS", "12000"))
AI_MAX_CONTEXT_VALUE_CHARS = int(os.getenv("AI_MAX_CONTEXT_VALUE_CHARS", "400"))

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SENSITIVE_KEY_MARKERS = (
    "password", "passwd", "secret", "token", "authorization", "cookie",
    "csrf", "api_key", "apikey", "session", "credential", "private_key",
    "access_key", "database_url", "redis_url",
)
_ENV_KEY_NAMES = {
    "env", "environment", "environ", "os_environ", "env_vars", "environment_variables",
}


def sanitize_text(value: str, max_chars: int = AI_MAX_MESSAGE_CHARS) -> str:
    """Strip control characters and cap length before sending text to an LLM."""
    if not isinstance(value, str):
        value = str(value)
    cleaned = _CONTROL_CHARS.sub("", value).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + "...[truncated]"
    return cleaned


def escape_context_data(value: str) -> str:
    """Neutralize context delimiters so project data cannot break out of its block."""
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _is_sensitive_key(key: str) -> bool:
    lowered = str(key or "").strip().lower()
    if lowered in _ENV_KEY_NAMES:
        return True
    return any(marker in lowered for marker in _SENSITIVE_KEY_MARKERS)


def _bounded_value(value, depth: int = 0):
    if depth > 2:
        return "[truncated]"
    if isinstance(value, str):
        return sanitize_text(value, AI_MAX_CONTEXT_VALUE_CHARS)
    if isinstance(value, dict):
        result = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 20:
                result["..."] = "[truncated]"
                break
            if _is_sensitive_key(str(key)):
                continue
            result[str(key)] = _bounded_value(item, depth + 1)
        return result
    if isinstance(value, (list, tuple, set)):
        return [_bounded_value(item, depth + 1) for item in list(value)[:5]]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return sanitize_text(str(value), AI_MAX_CONTEXT_VALUE_CHARS)


def format_context_data(context_data: dict) -> str:
    """Format context data for AI consumption (bounded, no secrets, no recursion bombs)."""
    if not isinstance(context_data, dict):
        return ""
    formatted = ""
    for index, (key, value) in enumerate(context_data.items()):
        if index >= 30:
            formatted += "...[context truncated]\n"
            break
        if _is_sensitive_key(str(key)):
            continue
        safe_key = sanitize_text(str(key), 80)
        if isinstance(value, dict):
            formatted += f"{safe_key}:\n"
            for sub_index, (sub_key, sub_value) in enumerate(value.items()):
                if sub_index >= 20:
                    formatted += "  - ...[truncated]\n"
                    break
                if _is_sensitive_key(str(sub_key)):
                    continue
                safe_sub_key = sanitize_text(str(sub_key), 80)
                formatted += f"  - {safe_sub_key}: {_bounded_value(sub_value, 1)}\n"
        elif isinstance(value, list):
            formatted += f"{safe_key}: {len(value)} items\n"
            for item in value[:5]:
                formatted += f"  - {_bounded_value(item, 1)}\n"
        else:
            formatted += f"{safe_key}: {_bounded_value(value)}\n"
    return formatted
