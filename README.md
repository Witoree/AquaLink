<img src="aqualink.png" width="96" alt="Ícone do AquaLink">

# AquaLink 7.2.0

Aplicativo para Windows e Linux que baixa mídia autorizada, converte arquivos de vídeo e áudio, monta GIFs a partir de fotos e comprime vídeos em lote. Na versão 7, o AquaLink também pode procurar mídia pública carregada por um player incorporado no Chrome, no Chromium, no Edge ou no Brave.

[Manual de uso](README.txt) · [Compilar no Windows](BUILD.txt) · [Versões anteriores](#versões) · [Componentes externos](THIRD_PARTY.txt)

Links do Reddit funcionam sem conta e sem escolher sessão do navegador, desde que o post seja público: endereço completo, `redd.it`, `v.redd.it` ou o link de compartilhar do aplicativo.

## Instalar no Linux

Baixe `AquaLink-7.2.0-linux-x86_64.tar.gz` na página de [versões](https://github.com/Witoree/AquaLink/releases). O pacote já inclui Python, yt-dlp, FFmpeg e Node.js.

```sh
tar xf AquaLink-7.2.0-linux-x86_64.tar.gz
./AquaLink-7.2.0-linux-x86_64/install.sh
```

O script instala para o seu usuário em `~/.local/opt/AquaLink`, sem sudo, e cria o atalho no menu. Para remover, execute `~/.local/opt/AquaLink/install.sh --remove`. As preferências e o motor atualizado ficam em `~/.local/share/AquaLink`.

## Compilar no Linux

Use Python 3.12 com Tcl/Tk. Coloque `yt-dlp` (arquivo `yt-dlp_linux` oficial), `ffmpeg`, `ffprobe` e `node` em `bin`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install PyInstaller==6.22.0 pyinstaller-hooks-contrib==2026.9 Pillow==12.3.0
./build_linux.sh
```

Para executar sem empacotar, use `.venv/bin/python video_url_to_mp4_app.py`. As ferramentas também podem vir do `PATH`.

## Compilar no Windows

O repositório contém os fontes. Os ZIPs da tabela também são de código-fonte. Para criar um pacote portátil no Windows de 64 bits, use Python 3.12 com Tcl/Tk. Na raiz do projeto, abra o PowerShell e prepare o ambiente.

```powershell
py -3.12 -m venv .venv
$env:AQUALINK_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $env:AQUALINK_PYTHON -m pip install PyInstaller==6.22.0 pyinstaller-hooks-contrib==2026.9 Pillow==12.3.0
```

Coloque `yt-dlp.exe`, `ffmpeg.exe`, `ffprobe.exe` e `node.exe` em uma pasta `bin` na raiz do projeto. Use Node.js 22 ou superior. As origens e versões das ferramentas estão em [THIRD_PARTY.txt](THIRD_PARTY.txt).

```powershell
.\build_portable.bat --check-only --portable-only
.\build_portable.bat --portable-only
```

A pasta `release` recebe o pacote portátil. Abra `AquaLink.exe` mantendo os demais arquivos ao lado dele. Para gerar também o lançador com cache, consulte os requisitos do compilador C# em [BUILD.txt](BUILD.txt).

## Versões

A branch `main` contém a versão mais recente. Clique no número para navegar pelo código daquela versão ou em **ZIP** para baixá-la separadamente.

| Versão | Destaque | Código |
| --- | --- | --- |
| [7.2.0](https://github.com/Witoree/AquaLink/tree/v7.2.0) | Vídeos de posts públicos do Reddit sem login. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v7.2.0.zip) |
| [7.1.0](https://github.com/Witoree/AquaLink/tree/v7.1.0) | Versão para Linux. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v7.1.0.zip) |
| [7.0.0](https://github.com/Witoree/AquaLink/tree/v7.0.0) | Busca de mídia pública em players incorporados pelo Chrome ou Edge. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v7.0.0.zip) |
| [6.1.0](https://github.com/Witoree/AquaLink/tree/v6.1.0) | Compressão em lote por limite de tamanho. Código reconstituído. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v6.1.0.zip) |
| [6.0.0](https://github.com/Witoree/AquaLink/tree/v6.0.0) | Criação de GIFs com sequência de fotos e ajustes por quadro. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v6.0.0.zip) |
| [5.0.0](https://github.com/Witoree/AquaLink/tree/v5.0.0) | Pacote portátil e lançador com cache. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v5.0.0.zip) |
| [4.1.0](https://github.com/Witoree/AquaLink/tree/v4.1.0) | Atualização do motor e sessão opcional do navegador. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v4.1.0.zip) |
| [4.0.1](https://github.com/Witoree/AquaLink/tree/v4.0.1) | Temas claro e escuro. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v4.0.1.zip) |
| [4.0.0](https://github.com/Witoree/AquaLink/tree/v4.0.0) | Conversor de mídia local. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v4.0.0.zip) |
| [3.1.1](https://github.com/Witoree/AquaLink/tree/v3.1.1) | M4A por padrão para áudio, com opções MP3 e WAV. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v3.1.1.zip) |
| [3.1.0](https://github.com/Witoree/AquaLink/tree/v3.1.0) | Modo somente áudio. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v3.1.0.zip) |
| [3.0.0](https://github.com/Witoree/AquaLink/tree/v3.0.0) | Download de vídeo em MP4 com seleção de qualidade. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v3.0.0.zip) |
| [Anterior à 3.0](https://github.com/Witoree/AquaLink/tree/pre-3) | AQUA//LINK sem número de versão declarado. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/pre-3.zip) |

### Origem das cópias

- **7.0.0** vem da pasta do projeto. A receita de compilação atual é `AquaLink-portable.spec`.
- **6.1.0** foi reconstituída a partir do backup anterior à 7.0.0, do pacote 6.0.0 e dos três módulos de conversão e compressão de 22/11/2026. A [descrição da 6.1.0](https://github.com/Witoree/AquaLink/tree/v6.1.0) detalha a origem dos arquivos. A equivalência com o executável original não foi testada.
- **4.0.0 a 6.0.0** foram recuperadas dos respectivos pacotes de fontes. Na 4.1.0, o arquivo de compilação foi adaptado para usar caminhos relativos e os hooks Tcl/Tk do PyInstaller.
- **Série 3 e anterior** vêm dos backups disponíveis. Alguns não incluíam os scripts de compilação. As receitas que dependiam de caminhos privados da máquina ficaram fora da publicação.

Os avisos de dependências em [licenses](licenses) acompanham o projeto. O aviso MIT do lançador se refere a `AquaLinkLauncher.cs`. O documento de componentes herdado da 6.0.0 registra as versões das ferramentas daquela época. Confira os avisos correspondentes antes de redistribuir binários.

