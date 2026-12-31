"""Build a portable AquaLink directory and optional cached Windows launcher.

All inputs are local. Each invocation creates a new build/output directory;
existing releases and running processes are never removed or terminated.
"""
import argparse
from datetime import datetime
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile

SOURCE = Path(__file__).resolve().parent
VERSION = "7.0.0"


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def compiler_path(requested):
    if requested:
        return Path(requested).expanduser().resolve()
    windows = Path(os.environ.get("WINDIR", r"C:\Windows"))
    return windows / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"


def preflight(args):
    if os.name != "nt" or sys.version_info < (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("Use Python 3.12 ou superior de 64 bits no Windows.")
    import tkinter
    interpreter = tkinter.Tcl()
    print("Python:", sys.version.split()[0], "| Tcl:", interpreter.eval("info patchlevel"))
    if importlib.util.find_spec("PyInstaller") is None:
        raise RuntimeError("Instale PyInstaller neste Python: python -m pip install PyInstaller==6.22.0")
    if importlib.util.find_spec("PIL") is None:
        raise RuntimeError("Instale Pillow neste Python: python -m pip install Pillow==12.3.0")
    tools = args.tools_dir.expanduser().resolve()
    missing = [str(tools / name) for name in ("yt-dlp.exe", "ffmpeg.exe", "ffprobe.exe", "node.exe")
               if not (tools / name).is_file()]
    if missing:
        raise FileNotFoundError("Forneça as ferramentas na pasta bin ou em --tools-dir:\n" + "\n".join(missing))
    compiler = compiler_path(args.csc)
    if not args.portable_only and not compiler.is_file():
        raise FileNotFoundError("Compilador C# não encontrado. Use --csc CAMINHO ou --portable-only.")
    print("Ferramentas:", tools)
    return tools, compiler


def files_in(directory):
    return sorted(path for path in directory.rglob("*") if path.is_file())


def package_portable(portable, output, stem):
    archive_path = output / (stem + "-portable.zip")
    with zipfile.ZipFile(archive_path, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in files_in(portable):
            archive.write(path, stem + "/" + path.relative_to(portable).as_posix())
    return archive_path


def package_launcher(portable, output, stage, stem, compiler):
    files = files_in(portable)
    manifest = stage / "manifest.tsv"
    records = []
    for path in files:
        relative = path.relative_to(portable).as_posix()
        if any(character in relative for character in "\t\r\n"):
            raise ValueError("Nome de arquivo não suportado: " + relative)
        records.append(f"{digest(path)}\t{path.stat().st_size}\t{relative}")
    manifest.write_text("\n".join(records) + "\n", encoding="utf-8")
    payload = stage / "payload.zip"
    with zipfile.ZipFile(payload, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in files:
            archive.write(path, path.relative_to(portable).as_posix())
    payload_hash = digest(payload)
    info = stage / "BuildInfo.cs"
    info.write_text('internal static class BuildInfo { internal const string Version = "' + VERSION +
                    '"; internal const string PayloadHash = "' + payload_hash + '"; }\n', encoding="utf-8")
    executable = output / (stem + ".exe")
    command = [str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
               f"/out:{executable}", f"/win32icon:{SOURCE / 'aqualink.ico'}",
               "/reference:System.dll", "/reference:System.Core.dll", "/reference:System.Drawing.dll",
               "/reference:System.Windows.Forms.dll", f"/reference:{compiler.parent / 'System.IO.Compression.dll'}",
               f"/resource:{payload},AquaLink.Payload", f"/resource:{manifest},AquaLink.Manifest",
               str(SOURCE / "AquaLinkLauncher.cs"), str(info)]
    subprocess.run(command, check=True)
    return executable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools-dir", type=Path, default=SOURCE / "bin", help="Pasta com yt-dlp, FFmpeg, FFprobe e Node")
    parser.add_argument("--output-root", type=Path, default=SOURCE / "release", help="Pasta que receberá uma nova subpasta por build")
    parser.add_argument("--work-root", type=Path, default=SOURCE / "build", help="Pasta de trabalho; cada build usa uma subpasta nova")
    parser.add_argument("--stem", default=f"AquaLink-{VERSION}", help="Nome-base dos arquivos gerados")
    parser.add_argument("--portable-only", action="store_true", help="Gera apenas a pasta e ZIP portáteis, sem compilar C#")
    parser.add_argument("--csc", help="Caminho de csc.exe do .NET Framework 4.x")
    parser.add_argument("--check-only", action="store_true", help="Verifica dependências sem compilar")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", args.stem):
        parser.error("--stem aceita apenas letras, números, ponto, hífen e sublinhado.")
    tools, compiler = preflight(args)
    if args.check_only:
        print("Pré-requisitos encontrados.")
        return
    identifier = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    stage = args.work_root.expanduser().resolve() / identifier
    output = args.output_root.expanduser().resolve() / identifier
    stage.mkdir(parents=True, exist_ok=False)
    output.mkdir(parents=True, exist_ok=False)
    environment = os.environ.copy()
    environment["AQUALINK_TOOLS"] = str(tools)
    environment["AQUALINK_BUNDLE_NAME"] = args.stem
    subprocess.run([sys.executable, "-m", "PyInstaller", "--distpath", str(output),
                    "--workpath", str(stage / "pyinstaller"), str(SOURCE / "AquaLink-portable.spec")],
                   env=environment, check=True)
    portable = output / args.stem
    for name in ("README.txt", "THIRD_PARTY.txt"):
        shutil.copy2(SOURCE / name, portable / name)
    shutil.copytree(SOURCE / "licenses", portable / "licenses")
    print("Pasta portátil:", portable)
    print("ZIP portátil:", package_portable(portable, output, args.stem))
    if not args.portable_only:
        print("EXE com cache:", package_launcher(portable, output, stage, args.stem, compiler))
    print("Concluído. Os diretórios de trabalho foram preservados em:", stage)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Falha na compilação:", error, file=sys.stderr)
        sys.exit(1)
