"""Find the installed browser and validate media located in its public player."""

import json
import os
from pathlib import Path
import shutil
from urllib.parse import urlsplit


def find_chromium():
    if os.name != "nt":
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                     "microsoft-edge", "microsoft-edge-stable", "brave", "brave-browser"):
            executable = shutil.which(name)
            if executable:
                return executable
        return None

    installations = (
        ("Google/Chrome/Application", "chrome.exe"),
        ("Microsoft/Edge/Application", "msedge.exe"),
    )
    for relative, name in installations:
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.environ.get(variable):
                candidate = Path(os.environ[variable]) / relative / name
                if candidate.is_file():
                    return str(candidate)
        executable = shutil.which(name)
        if executable:
            return executable
    return None


def browser_candidates(payload):
    """Translate successful media requests to ordinary yt-dlp arguments."""
    try:
        candidates = json.loads(payload) if payload else []
    except ValueError:
        return []
    if not isinstance(candidates, list):
        return []

    results = []
    for candidate in candidates[:4]:
        if not isinstance(candidate, dict):
            continue
        url = candidate.get("url")
        if not isinstance(url, str) or any(ord(char) < 33 for char in url):
            continue
        try:
            parts = urlsplit(url)
            if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None:
                continue
        except ValueError:
            continue
        headers = candidate.get("headers")
        if not isinstance(headers, dict):
            continue
        arguments = []
        for name, value in headers.items():
            if name.lower() in {"referer", "origin", "user-agent"} and isinstance(value, str):
                if value and all(32 <= ord(char) < 127 for char in value):
                    arguments.extend(("--add-headers", f"{name}:{value}"))
        results.append((url, arguments))
    return results
