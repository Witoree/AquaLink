AQUA/LINK 3.0
==============

Aplicativo local para salvar mídia pública/autorizada em MP4 com yt-dlp + FFmpeg.

Compatibilidade principal
-------------------------
- YouTube
- TikTok
- Instagram
- X / Twitter
- Outros sites reconhecidos pelo yt-dlp

Limites deliberados
-------------------
- Não usa login, cookies ou credenciais.
- Não contorna DRM, conteúdo privado, paywall ou restrições de conta.
- Playlists ficam desativadas para evitar downloads acidentais em massa.
- Use apenas em conteúdo seu, licenciado ou que você tem autorização para baixar.
- Os sites mudam com frequência; use o botão ATUALIZAR MOTOR quando algum link público parar de funcionar.

O botão ATUALIZAR MOTOR baixa somente o executável oficial do yt-dlp no GitHub e confere o SHA-256 oficial antes de instalar a atualização no perfil local do Windows.

Build
-----
O executável é gerado com PyInstaller em modo one-file/windowed e inclui:
- yt-dlp.exe
- ffmpeg.exe
- ffprobe.exe
- ffplay.exe

Fonte: video_url_to_mp4_app.py
Executável: dist\AQUA_LINK_MP4.exe
