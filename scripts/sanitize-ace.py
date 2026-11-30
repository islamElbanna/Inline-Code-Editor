#!/usr/bin/env python3
"""Sanitize vendored Ace Editor files for Chrome Web Store MV3 compliance.

Chrome Web Store's Blue Argon scanner rejects Manifest V3 packages containing
remote script/CDN URLs even inside inert snippet strings or dead helper code.
Run this script after every `ace-builds` upgrade, or pass `--check` before
packaging for upload.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
ACE_DIR = REPO_ROOT / "ace"

SNIPPET_FILES = (
    ACE_DIR / "snippets" / "html.js",
    ACE_DIR / "snippets" / "liquid.js",
)
WORKER_XML_FILE = ACE_DIR / "worker-xml.js"

# Encoded literal `\n` inside Ace's single-quoted snippet bundle string.
HTML5SHIV_BLOCK_RE = re.compile(
    r"# html5shiv\\nsnippet html5shiv\\n.*?snippet html5printshiv\\n.*?<!\[endif\]-->\\n"
)

MOVIE_URL_REPLACEMENTS = (
    (
        'codebase="http://www.apple.com/qtactivex/qtplugin.cab"',
        'codebase=""',
    ),
    (
        'pluginspage="http://www.apple.com/quicktime/download/"',
        'pluginspage=""',
    ),
)

FORBIDDEN_PATTERNS = (
    (
        "remote <script> tag",
        re.compile(r"<script[^>]*https?://", re.IGNORECASE),
    ),
    (
        "remote JS/CDN/ActiveX URL",
        re.compile(
            r"https?://[^\s\"'`<>\\)]*(?:"
            r"\.(?:m?js|cjs|wasm|cab)\b"
            r"|cdnjs\.cloudflare\.com"
            r"|unpkg\.com"
            r"|cdn\.jsdelivr\.net"
            r"|ajax\.googleapis\.com"
            r"|code\.jquery\.com"
            r")",
            re.IGNORECASE,
        ),
    ),
)


def _find_matching_brace(src: str, open_idx: int) -> int:
    """Return index of '}' matching '{' at open_idx, respecting JS strings."""
    depth = 0
    quote: str | None = None
    i = open_idx
    n = len(src)
    while i < n:
        ch = src[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        else:
            if ch in ("'", '"', "`"):
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise ValueError(f"Unmatched '{{' at index {open_idx}")


def sanitize_snippets() -> list[Path]:
    changed: list[Path] = []
    for path in SNIPPET_FILES:
        if not path.exists():
            continue
        original = path.read_text(encoding="utf-8")
        updated = HTML5SHIV_BLOCK_RE.sub("", original)
        for old, new in MOVIE_URL_REPLACEMENTS:
            updated = updated.replace(old, new)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            changed.append(path)
    return changed


def sanitize_worker_xml() -> list[Path]:
    if not WORKER_XML_FILE.exists():
        return []
    original = WORKER_XML_FILE.read_text(encoding="utf-8")
    match = re.search(
        r"(\b[\w$]+\.createSyntaxDiagramsCode=function\([^)]*\))\{", original
    )
    if not match:
        return []
    open_brace = match.end() - 1
    close_brace = _find_matching_brace(original, open_brace)
    body = original[open_brace : close_brace + 1]
    if "unpkg.com" not in body and "<script" not in body:
        return []
    prefix = match.group(1)
    target_name = prefix.split("=", 1)[0]
    stub = f'{target_name}=function(){{return""}}'
    updated = original[: match.start()] + stub + original[close_brace + 1 :]
    WORKER_XML_FILE.write_text(updated, encoding="utf-8")
    return [WORKER_XML_FILE]


def check_repo() -> list[str]:
    violations: list[str] = []
    for path in sorted(REPO_ROOT.rglob("*.js")):
        rel = path.relative_to(REPO_ROOT)
        if rel.parts[0] in (".git", "scripts"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for label, pattern in FORBIDDEN_PATTERNS:
            for match in pattern.finditer(text):
                violations.append(f"{rel}: {label}: {match.group(0)}")
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sanitize vendored Ace files and verify CWS MV3 compliance."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check only without modifying files (non-zero exit on violation).",
    )
    args = parser.parse_args()

    if not args.check:
        changed = sanitize_snippets() + sanitize_worker_xml()
        for path in changed:
            print(f"Sanitized {path.relative_to(REPO_ROOT)}")

    violations = check_repo()
    if violations:
        print("CWS remote-code compliance check FAILED:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    print("CWS remote-code compliance check PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
