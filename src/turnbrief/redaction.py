from __future__ import annotations

import re
from collections import Counter
from typing import Any

SENSITIVE_KEYS = re.compile(
    r"(?:api[_-]?key|authorization|password|passwd|secret|token|private[_-]?key|cookie)", re.I
)
SENSITIVE_PATH = re.compile(
    r"(?:^|/)(?:\.env(?:\.[^/]*)?|\.aws|\.ssh|\.gnupg|credentials?(?:\.[^/]*)?|"
    r"secrets?(?:\.[^/]*)?|[^/]+\.(?:pem|key|p12|pfx))(?:/|$)",
    re.I,
)
PATTERNS = [
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{12,}\b"),
    re.compile(r"\b(?:ghp|github_pat)_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?-----END [^-]+-----"),
]
KEY_VALUE = re.compile(
    r"(?i)\b(?P<key>password|passwd|secret|token|api[_-]?key|client[_-]?secret)"
    r"\s*[:=]\s*(?:(?P<quote>['\"])(?P<quoted>[^'\"\n]{8,})(?P=quote)|"
    r"(?P<plain>[^\s,'\";]{8,}))"
)
CREDENTIAL_URI = re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^@\s/]+@", re.I)
TEXT_TOKEN = re.compile(r"\S+")


def redact_text(value: str, counts: Counter[str] | None = None) -> str:
    counter = counts if counts is not None else Counter()
    redacted, found = KEY_VALUE.subn(
        lambda match: f"{match.group('key')}=[REDACTED:CREDENTIAL]", value
    )
    counter["credential"] += found
    redacted, found = CREDENTIAL_URI.subn("[REDACTED:CREDENTIAL_URI]", redacted)
    counter["credential"] += found
    for pattern in PATTERNS:
        redacted, found = pattern.subn("[REDACTED:CREDENTIAL]", redacted)
        counter["credential"] += found
    redacted = TEXT_TOKEN.sub(lambda match: _redact_path_token(match.group(), counter), redacted)
    return redacted


def _redact_path_token(token: str, counts: Counter[str]) -> str:
    candidate = token.strip("()[]{}<>,;:'\"")
    if not candidate or not is_sensitive_path(candidate):
        return token
    counts["sensitive_path"] += 1
    start = token.find(candidate)
    return token[:start] + "[REDACTED:SENSITIVE_PATH]" + token[start + len(candidate) :]


def redact_payload(value: Any) -> tuple[Any, dict[str, int]]:
    counts: Counter[str] = Counter()

    def visit(item: Any, key: str | None = None) -> Any:
        if key and SENSITIVE_KEYS.search(key):
            counts["credential"] += 1
            return "[REDACTED:CREDENTIAL]"
        if isinstance(item, dict):
            return {str(k): visit(v, str(k)) for k, v in item.items()}
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, str):
            if (key in {"path", "cwd", "file", "filename"}) and SENSITIVE_PATH.search(item):
                counts["sensitive_path"] += 1
                return "[REDACTED:SENSITIVE_PATH]"
            return redact_text(item, counts)
        return item

    return visit(value), dict(counts)


def is_sensitive_path(path: str) -> bool:
    return bool(SENSITIVE_PATH.search(path.replace("\\", "/")))
