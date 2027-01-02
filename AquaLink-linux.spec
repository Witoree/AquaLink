# -*- mode: python ; coding: utf-8 -*-
"""Portable Linux directory. Use build_linux.sh, which also adds docs and licenses."""
import os
from pathlib import Path

source = Path(SPECPATH).resolve()
tools = Path(os.environ.get("AQUALINK_TOOLS", source / "bin")).resolve()
tool_names = ("yt-dlp", "ffmpeg", "ffprobe", "node")
for name in tool_names:
    if not (tools / name).is_file():
        raise FileNotFoundError("Ferramenta ausente: " + str(tools / name))

# The tools are data: stripping or scanning them would break the self-contained yt-dlp.
a = Analysis(
    [str(source / "video_url_to_mp4_app.py")], pathex=[str(source)],
    datas=[(str(source / name), ".") for name in ("aqualink.ico", "aqualink.png", "browser_media_probe.cjs")],
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox", "PIL._tkinter_finder"],
)
a.datas += [(name, str(tools / name), "DATA") for name in tool_names]
# Libraries from the build machine would require its recent glibc on every other
# distribution. Each system provides its own copies of these common libraries.
a.binaries = [item for item in a.binaries if not item[1].startswith(("/usr/lib", "/lib"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AquaLink",
          strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="AquaLink")
