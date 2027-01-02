<img src="aqualink.png" width="96" alt="Ícone do AquaLink">

# AquaLink

Baixa vídeos e áudios da web, converte arquivos, cria GIFs e comprime vídeos. Funciona no Linux e no Windows. A conversão é feita no seu computador.

![Aba Baixar mídia do AquaLink 8](docs/aqualink.png)

## Instalar no Linux

Baixe o pacote em [Versões](https://github.com/Witoree/AquaLink/releases/latest) e execute:

```sh
tar xf AquaLink-8.0.0-linux-x86_64.tar.gz
./AquaLink-8.0.0-linux-x86_64/install.sh
```

O AquaLink aparece no menu de aplicativos. Não precisa de sudo nem de outros programas. Requer x86_64 e glibc 2.28 ou mais recente.

Para remover: `~/.local/opt/AquaLink/install.sh --remove`. As preferências ficam em `~/.local/share/AquaLink`.

## O que faz

- **Baixar mídia:** YouTube, TikTok, Instagram, X, Reddit e outros sites, em MP4, M4A, MP3 ou WAV.
- **Converter arquivos:** MP4, MKV, MOV, WebM, AVI, GIF e nove formatos de áudio.
- **Criar GIFs:** fotos na ordem que você escolher.
- **Comprimir vídeos:** vários de uma vez, com tamanho máximo por vídeo.

Baixe apenas o que você tem autorização para usar. Veja o [manual](README.txt).

## Executar pelo código

Use Python 3.12 com Tcl/Tk e Pillow. Coloque `yt-dlp`, `ffmpeg`, `ffprobe` e `node` na pasta `bin` ou no `PATH`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install PyInstaller==6.22.0 pyinstaller-hooks-contrib==2026.9 Pillow==12.3.0
.venv/bin/python video_url_to_mp4_app.py
```

Para gerar o pacote do Linux, coloque na pasta `bin` os quatro programas, com o `yt-dlp_linux` oficial salvo como `yt-dlp`, e execute `./build_linux.sh`. Para o Windows, siga [BUILD.txt](BUILD.txt); não há EXE pronto.

## Mais

[Versões anteriores](HISTORICO.md) · [Componentes e licenças](THIRD_PARTY.txt)
