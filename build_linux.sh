#!/bin/sh
# Gera release/AquaLink-VERSAO-linux-x86_64.tar.gz. Uso: PYTHON=.venv/bin/python ./build_linux.sh
set -eu
cd "$(dirname "$0")"
python=${PYTHON:-.venv/bin/python}
version=$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' video_url_to_mp4_app.py)
name=AquaLink-$version-linux-$(uname -m)
"$python" -m PyInstaller --noconfirm --clean --log-level WARN --distpath build/out --workpath build/work AquaLink-linux.spec
rm -rf "release/$name"
mkdir -p release
mv build/out/AquaLink "release/$name"
for tool in yt-dlp ffmpeg ffprobe node; do chmod 755 "release/$name/_internal/$tool"; done
cp -r licenses "release/$name/"
cp README.txt THIRD_PARTY.txt install.sh "release/$name/"
"$python" -c 'import sys; from PIL import Image; Image.open("aqualink.png").convert("RGBA").resize((256, 256), Image.Resampling.LANCZOS).save(sys.argv[1])' "release/$name/icon-256.png"
tar -C release -czf "release/$name.tar.gz" "$name"
echo "Pronto: release/$name.tar.gz"
