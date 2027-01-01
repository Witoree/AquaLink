"""Differences between Windows and Linux: folders, tools, fonts and child processes."""
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys

WINDOWS = os.name == "nt"
LINUX = sys.platform.startswith("linux")


def app_data_dir():
    """Per-user folder for preferences, caches and the updatable engine."""
    base = os.environ.get("LOCALAPPDATA")
    if not base and LINUX:
        base = os.environ.get("XDG_DATA_HOME", "")
        if not os.path.isabs(base):
            base = Path.home() / ".local" / "share"
    return Path(base or Path.home()) / "AquaLink"


def engine_asset_name():
    """Name of the official yt-dlp build for this system."""
    if WINDOWS:
        return "yt-dlp.exe"
    if LINUX:
        machine = platform.machine().lower()
        if machine in {"x86_64", "amd64"}:
            return "yt-dlp_linux"
        if machine in {"aarch64", "arm64"}:
            return "yt-dlp_linux_aarch64"
    raise RuntimeError("Não há um motor oficial para este sistema. Instale o yt-dlp separadamente.")


def find_tool(bundled, source_dir):
    """Prefer the packaged tool; a source checkout on Linux may use bin/ or PATH."""
    if WINDOWS or os.path.isfile(bundled):
        return bundled
    name = os.path.basename(bundled)
    local = os.path.join(source_dir, "bin", name)
    if os.path.isfile(local):
        return local
    return shutil.which(name) or bundled


def open_folder(folder):
    """Show a folder in the system file manager. Raises OSError when unavailable."""
    if WINDOWS:
        os.startfile(str(folder))
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def restore_child_environment():
    """Keep packaged libraries from leaking into the browser, yt-dlp and FFmpeg."""
    if not (LINUX and getattr(sys, "frozen", False)):
        return
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original:
        os.environ["LD_LIBRARY_PATH"] = original
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)


def process_group_options():
    """Popen options that let terminate_tree reach yt-dlp, FFmpeg and the browser."""
    return {} if WINDOWS else {"start_new_session": True}


def terminate_tree(process):
    """Ask a POSIX process started with process_group_options and its children to stop."""
    if process.poll() is not None:
        return
    try:
        if os.getpgid(process.pid) == process.pid:
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
    except ProcessLookupError:
        pass


def bind_mouse_wheel(widget, callback):
    """Tk before 9.0 reports the X11 wheel as buttons 4 and 5."""
    import tkinter as tk
    widget.bind("<MouseWheel>", callback, add="+")
    if not WINDOWS and sys.platform != "darwin" and tk.TkVersion < 9:
        widget.bind("<Button-4>", callback, add="+")
        widget.bind("<Button-5>", callback, add="+")


def wheel_direction(event):
    return -1 if event.delta > 0 or event.num == 4 else 1


def _font_families():
    if not LINUX:
        return "Segoe UI", "Segoe UI Semibold", "Consolas"
    try:
        listing = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True,
                                 timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        listing = ""
    installed = {name.strip() for line in listing.splitlines() for name in line.split(",")}

    def first(names, fallback):
        return next((name for name in names if name in installed), fallback)

    regular = first(("Noto Sans", "Inter", "Cantarell", "Ubuntu", "DejaVu Sans"), "sans-serif")
    strong = first((f"{regular} SemiBold", f"{regular} Semibold", f"{regular} Medium"), regular)
    mono = first(("Noto Sans Mono", "DejaVu Sans Mono", "Liberation Mono"), "monospace")
    return regular, strong, mono


UI_FONT, UI_FONT_STRONG, MONO_FONT = _font_families()
