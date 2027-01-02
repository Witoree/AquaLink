# -*- mode: python ; coding: utf-8 -*-
"""Portable directory build: standard Python/Tk hooks, no per-launch unpacking."""
import os
from pathlib import Path

source = Path(SPECPATH).resolve()
tools = Path(os.environ.get("AQUALINK_TOOLS", source / "bin")).resolve()
bundle_name = os.environ.get("AQUALINK_BUNDLE_NAME", "AquaLink-8.0.0")
tool_names = ("yt-dlp.exe", "ffmpeg.exe", "ffprobe.exe", "node.exe")
for name in tool_names:
    if not (tools / name).is_file():
        raise FileNotFoundError("Ferramenta ausente: " + str(tools / name))

a = Analysis(
    [str(source / "video_url_to_mp4_app.py")], pathex=[str(source)],
    binaries=[(str(tools / name), ".") for name in tool_names],
    datas=[(str(source / name), ".") for name in ("aqualink.ico", "aqualink.png", "browser_media_probe.cjs")],
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox", "PIL._tkinter_finder"],
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="AquaLink",
    icon=str(source / "aqualink.ico"), version=str(source / "version_info.txt"),
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=False, argv_emulation=False,
    target_arch=None, codesign_identity=None, entitlements_file=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=bundle_name)
