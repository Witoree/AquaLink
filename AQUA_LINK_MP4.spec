# PyInstaller • o ícone do executável deve ser o mesmo da janela e do cabeçalho.
import os
from pathlib import Path

root = Path(SPECPATH).resolve()
tools = Path(os.environ.get("AQUALINK_TOOLS", root / "bin" if (root / "bin").is_dir() else root))
tool_names = ('yt-dlp.exe', 'ffmpeg.exe', 'ffprobe.exe', 'node.exe')
a = Analysis(
    [str(root / "video_url_to_mp4_app.py")],
    pathex=[str(root)],
    binaries=[(str(tools / name), ".") for name in tool_names],
    datas=[(str(root / name), ".") for name in ("aqualink.ico", "aqualink.png")],
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"],
    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="AquaLink-4.1.0", icon=str(root / "aqualink.ico"),
    version=str(root / "version_info.txt"),
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=False,
    runtime_tmpdir=None, target_arch=None, codesign_identity=None, entitlements_file=None,
)
