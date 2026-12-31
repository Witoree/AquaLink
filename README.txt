AQUA/LINK 3.1
==============

Aplicativo local para salvar mídia pública/autorizada como vídeo completo em MP4 ou somente áudio com yt-dlp + FFmpeg.

Modos de saída
--------------
- Vídeo + áudio em MP4: melhor qualidade, até 1080p, até 720p ou arquivo menor.
- Somente áudio: melhor faixa original, FLAC, MP3 em qualidade máxima ou M4A.
- "Melhor áudio original" evita uma conversão desnecessária e preserva a qualidade entregue pela fonte.
- FLAC não recupera detalhes já removidos pela compressão do site; apenas evita novas perdas durante a conversão.
- Quando Node.js, Deno ou QuickJS está instalado, o AquaLink o detecta automaticamente para liberar a compatibilidade completa atual do YouTube.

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
