"""Refuse to write credentials into files that are meant to be committed."""

from __future__ import annotations

import re

_PATTERNS = {
    "a private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "an AWS access key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "a GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})",
    "a Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "a Google API key": r"\bAIza[0-9A-Za-z_-]{35}",
    "a Stripe key": r"\b[sr]k_(?:live|test)_[0-9A-Za-z]{16,}",
    "an API key": r"\bsk-[A-Za-z0-9_-]{20,}",
    "a JSON web token": r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.",
    "a password in a URL": r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:(?!\$|<|\{|\*|%|x+@|password@|pass@)[^\s/@]{3,}@",
    "an authorization header": r"(?i)\b(?:bearer|basic)\s+(?=[A-Za-z+/_=.-]*\d)[A-Za-z0-9+/_=.-]{16,}",
    "a hard-coded secret": (
        r"(?i)(?:password|passwd|secret|api_?key|access_?key|access_?token|auth_?token|private_?key)\w*[\"']?\s*[:=]\s*"
        r"(?:[\"'](?!\$|<|\{|changeme|example|your)[^\"'\s]{8,}[\"']"
        # Without quotes it could be code, so ask for letters and digits, and nothing that looks like an expression.
        r"|(?=[^\s]*\d)(?=[^\s]*[a-z])[^\s\"'()\[\]{}<>$,;.]{8,}(?=\s|$))"
    ),
}
_COMPILED = {name: re.compile(p) for name, p in _PATTERNS.items()}


def find(text: str) -> str | None:
    """Name of the first credential found, or None. Never returns the value."""
    return next((name for name, p in _COMPILED.items() if p.search(text)), None)
