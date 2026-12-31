"""Prepare local tools without blocking Tk or touching any widget."""

import os
import threading
from dataclasses import dataclass

from engine_support import detect_js_runtime, engine_version, ensure_managed_engine


@dataclass(frozen=True)
class StartupResult:
    ytdlp_path: str
    js_runtime: str | None
    engine_version: str | None
    missing: tuple[str, ...]


def prepare_startup(bundled_engine, managed_engine, bundle_dir, ffmpeg_path, ffprobe_path,
                    cancel_event=None):
    """Keep the verified bundle available if managed installation is locked.

    All filesystem and subprocess work belongs here, on the startup worker.
    Cancellation suppresses later work and publication; it never changes Tk.
    """
    cancelled = cancel_event or threading.Event()
    if cancelled.is_set():
        return None
    try:
        selected_engine = ensure_managed_engine(bundled_engine, managed_engine)
    except (OSError, RuntimeError):
        selected_engine = str(bundled_engine)
    if cancelled.is_set():
        return None
    version = engine_version(selected_engine)
    missing = []
    if not version:
        missing.append("yt-dlp")
    for name, path in (("ffmpeg", ffmpeg_path), ("ffprobe", ffprobe_path)):
        if not os.path.isfile(path):
            missing.append(name)
    if cancelled.is_set():
        return None
    runtime = detect_js_runtime(bundle_dir)
    return StartupResult(str(selected_engine), runtime, version, tuple(missing))


def start_startup_worker(ui_queue, bundled_engine, managed_engine, bundle_dir,
                         ffmpeg_path, ffprobe_path, cancel_event=None):
    """Return a daemon thread. Results follow AquaLink's (action, args) queue.

    Callers should set cancel_event on close and ignore events while closing.
    The worker never calls root.after, a widget method, or a message box.
    """
    cancelled = cancel_event or threading.Event()

    def run():
        try:
            result = prepare_startup(bundled_engine, managed_engine, bundle_dir,
                                     ffmpeg_path, ffprobe_path, cancelled)
            if result is not None and not cancelled.is_set():
                ui_queue.put(("startup_ready", (result,)))
        except Exception as exc:
            if not cancelled.is_set():
                ui_queue.put(("startup_failed", (str(exc),)))

    thread = threading.Thread(target=run, name="AquaLinkStartup", daemon=True)
    thread.start()
    return thread
