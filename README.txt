# Video URL → MP4

App em Python com interface para baixar vídeos permitidos/autorizados em MP4 usando yt-dlp + FFmpeg.

## Como gerar um EXE único

1. Coloque estes arquivos na mesma pasta:
   - video_url_to_mp4_app.py
   - build_single_exe.bat
   - yt-dlp.exe
   - ffmpeg.exe
   - ffprobe.exe
   - ffplay.exe

2. Dê dois cliques em:
   - build_single_exe.bat

3. O executável final aparece em:
   - dist\Video_URL_to_MP4.exe

## Rodar sem gerar EXE

```bat
python video_url_to_mp4_app.py
```

## Observação

Use apenas com conteúdo que você tem direito/permissão de baixar.
O app não inclui bypass de DRM, login, cookies ou restrições de conta.
