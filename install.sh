#!/bin/sh
# Instala o AquaLink para o usuário atual, sem sudo. Use --remove para desinstalar.
set -eu
app=AquaLink
id=aqualink
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
data=${XDG_DATA_HOME:-"$HOME/.local/share"}
target=$HOME/.local/opt/$app
entry=$data/applications/$id.desktop
icon=$data/icons/hicolor/256x256/apps/$id.png

refresh() {
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$data/applications" >/dev/null 2>&1 || true
    fi
}

# Só apaga uma pasta que seja mesmo uma instalação deste aplicativo.
clear_target() {
    [ -e "$target" ] || return 0
    if [ ! -x "$target/$app" ] || [ ! -d "$target/_internal" ]; then
        echo "$target existe, mas não parece ser o $app. Nada foi alterado." >&2
        exit 1
    fi
    rm -rf -- "$target"
}

if [ "${1:-}" = "--remove" ]; then
    clear_target
    rm -f -- "$entry" "$icon"
    refresh
    echo "$app removido. Seus ajustes continuam em $data/$app."
    exit 0
fi

if [ ! -x "$here/$app" ] || [ ! -d "$here/_internal" ]; then
    echo "Execute este script dentro da pasta extraída do pacote Linux." >&2
    exit 1
fi
if [ "$here" != "$target" ]; then
    clear_target
    mkdir -p "$target"
    cp -a "$here/." "$target/"
fi
mkdir -p "$(dirname "$entry")" "$(dirname "$icon")"
cp "$target/icon-256.png" "$icon"
cat > "$entry" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=$app
Comment=Baixar, converter e comprimir vídeos e criar GIFs
Exec="$target/$app"
Path=$target
Icon=$id
Terminal=false
Categories=AudioVideo;AudioVideoEditing;
Keywords=vídeo;download;converter;gif;
StartupNotify=true
StartupWMClass=Aqualink
EOF
refresh
echo "$app instalado em $target. Procure por $app no menu de aplicativos."
