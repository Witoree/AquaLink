"""Diagnostic for the distributed executable; never uses real sessions.

It stays offline unless AQUALINK_ONLINE_CHECK holds a public link.
"""
import functools
import http.server
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import tkinter as tk
from urllib.parse import urlsplit


BROWSER_PAGES = {
    '/browser-watch.html': """<!doctype html><title>AquaLink browser fixture</title><body><script>
        const frame = document.createElement('iframe');
        frame.src = ['browser', 'embed.html'].join('-');
        document.body.appendChild(frame);
    </script>""",
    '/browser-embed.html': """<!doctype html><title>Embed fixture</title><body><script>
        const frame = document.createElement('iframe');
        frame.src = ['browser', 'player.html'].join('-');
        document.body.appendChild(frame);
    </script>""",
    '/browser-player.html': """<!doctype html><title>Player fixture</title><script>
        fetch(['/browser-media/master', 'm3u8'].join('.')).then(response => response.text());
    </script>""",
}


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        '.m3u8': 'application/vnd.apple.mpegurl',
        '.ts': 'video/mp2t',
    }

    def send_head(self):
        path = urlsplit(self.path).path
        if path in BROWSER_PAGES:
            body = BROWSER_PAGES[path].encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return io.BytesIO(body)
        if path.startswith('/browser-media/'):
            player = f'http://127.0.0.1:{self.server.server_port}/browser-player.html'
            if self.headers.get('Referer') != player:
                self.send_error(403)
                return None
        return super().send_head()

    def log_message(self, *_args):
        pass


def assert_download(ui, destination, extension, audio, video, flags):
    files = list(destination.glob('*.' + extension))
    assert len(files) == 1 and files[0].stat().st_size > 0
    result = subprocess.run([ui.ffprobe_path, '-v', 'error', '-show_streams', '-of', 'json', str(files[0])],
                            capture_output=True, text=True, check=True, creationflags=flags)
    streams = json.loads(result.stdout)['streams']
    assert any(stream['codec_type'] == 'audio' for stream in streams) == audio
    assert any(stream['codec_type'] == 'video' for stream in streams) == video


def run(app_module, folder, headless=False):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(folder / 'profile')
    root = None
    server = None
    report = {'success': False, 'checks': []}
    try:
        root = tk.Tk()
        root.withdraw()
        ui = app_module.DownloaderApp(root, show_ui=not headless)
        if not headless:
            root.attributes('-alpha', 0.0)
            root.deiconify()
        root.update_idletasks()
        deadline = time.monotonic() + 120
        while getattr(ui, 'startup_pending', False) and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert not getattr(ui, 'startup_pending', False), 'Startup diagnostics timed out'
        assert ui.js_runtime, 'JavaScript missing'
        assert Path(app_module.bundled_path('aqualink.ico')).is_file(), 'Icon missing'
        assert ui.session_choice.get() == 'Sem sessão', 'Unexpected authentication default'
        assert len(ui.notebook.tabs()) == 4, 'Expected four media tabs'
        assert ui.gif_creator.page.winfo_exists(), 'GIF controls missing'
        assert ui.notebook.tab(ui.compressor.page, 'text') == 'Comprimir vídeos', 'Compression tab missing'
        for theme in ('dark', 'light'):
            ui.set_theme(theme, persist=False)
            root.update_idletasks()
        for width, height in (() if headless else ((1180, 840), root.minsize())):
            root.geometry(f'{width}x{height}')
            root.update_idletasks()
            for widget in (ui.session_box, ui.download_btn, ui.bar.entry, ui.url_text):
                assert widget.winfo_width() > 20, 'Collapsed control'
                assert widget.winfo_height() > 12, 'Collapsed control'
        if headless:
            assert root.state() == 'withdrawn', 'Diagnostic window must stay hidden'
        report['checks'].append('Four media tabs, themes, session controls, icon and runtime')
        report['app_version'] = app_module.APP_VERSION
        report['engine_version'] = ui.binary_version(ui.ytdlp_path)
        report['js_runtime'] = ui.js_runtime.split(':', 1)[0]
        fixture = folder / 'sample.mp4'
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        subprocess.run([ui.ffmpeg_path, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'color=c=blue:s=160x120:d=1', '-f', 'lavfi', '-i',
                        'sine=frequency=600:duration=1', '-c:v', 'libx264', '-pix_fmt',
                        'yuv420p', '-c:a', 'aac', str(fixture)], check=True, creationflags=flags)
        from video_compressor import MB, compress_video
        compressed, size, muted = compress_video(ui.ffmpeg_path, ui.ffprobe_path, fixture,
                                                 folder / 'compressed', MB)
        assert not muted and 0 < compressed.stat().st_size == size <= MB
        report['checks'].append('Compress to MP4 with a checked size limit')

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
                                                 functools.partial(FixtureHandler, directory=str(folder)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f'http://127.0.0.1:{server.server_port}'
        ui.is_running = True
        cases = [('mp4', app_module.VIDEO_MODE, 'mp4'),
                 ('video-only', app_module.VIDEO_ONLY_MODE, 'mp4'),
                 ('m4a', app_module.AUDIO_MODE, 'm4a'),
                 ('mp3', app_module.AUDIO_MODE, 'mp3'),
                 ('wav', app_module.AUDIO_MODE, 'wav')]
        for label, mode, fmt in cases:
            destination = folder / label
            destination.mkdir(exist_ok=True)
            ui.download_one(f'{origin}/sample.mp4', str(destination),
                            mode, 'best', fmt, True, True, False)
            assert_download(ui, destination, fmt, audio=mode != app_module.VIDEO_ONLY_MODE,
                            video=mode != app_module.AUDIO_MODE, flags=flags)
            report['checks'].append(f'Download and validate {label}')
        from reddit_support import allow_silent, parse_embed
        context = json.dumps({'post': {'id': 't3_abc123', 'url': 'https://v.redd.it/fixture12345'}}).replace('"', '&quot;')
        page = (f'<faceplate-tracker data-faceplate-tracking-context="{context}"><a id="embed-title"><h1>A &amp; B: 100%</h1></a>'
                '</faceplate-tracker><shreddit-player src="https://v.redd.it/fixture12345/HLSPlaylist.m3u8?a=1"></shreddit-player>')
        media_url, arguments = parse_embed(page, 'abc123')
        assert media_url == 'https://v.redd.it/fixture12345/DASHPlaylist.mpd' and 'A & B: 100%' in arguments
        assert parse_embed(page, 'other') is None and parse_embed('<h1>Not supported post</h1>', 'abc123') is None
        silent = folder / 'silent.mp4'
        subprocess.run([ui.ffmpeg_path, '-v', 'error', '-y', '-i', str(fixture), '-c', 'copy', '-an', str(silent)],
                       check=True, creationflags=flags)
        destination = folder / 'reddit'
        destination.mkdir(exist_ok=True)
        ui._run_download(f'{origin}/silent.mp4', str(destination), app_module.VIDEO_MODE, allow_silent('bv*+ba/b'),
                         'm4a', True, True, False, arguments)
        assert_download(ui, destination, 'mp4', audio=False, video=True, flags=flags)
        assert '[abc123]' in next(destination.glob('*.mp4')).name
        report['checks'].append('Public Reddit page parsing, file name and silent video')
        online = os.environ.get('AQUALINK_ONLINE_CHECK')  # optional public link with picture and sound
        if online:
            destination = folder / 'online'
            destination.mkdir(exist_ok=True)
            ui.download_one(online, str(destination), app_module.VIDEO_MODE, 'bv*+ba/b', 'm4a', True, True, False)
            assert_download(ui, destination, 'mp4', audio=True, video=True, flags=flags)
            report['checks'].append('Online download of ' + next(destination.glob('*.mp4')).name)
        from browser_media import find_chromium
        if find_chromium():
            media = folder / 'browser-media'
            media.mkdir(exist_ok=True)
            subprocess.run([ui.ffmpeg_path, '-v', 'error', '-y', '-i', str(fixture), '-c', 'copy',
                            '-f', 'hls', '-hls_time', '1', '-hls_playlist_type', 'vod',
                            '-master_pl_name', 'master.m3u8', str(media / 'stream.m3u8')],
                           check=True, creationflags=flags)
            destination = folder / 'browser-hls'
            destination.mkdir(exist_ok=True)
            ui.download_one(f'{origin}/browser-watch.html?id=fixture&type=movie', str(destination),
                            app_module.VIDEO_MODE, 'best', 'mp4', True, True, False)
            root.update()
            assert 'Procurando a mídia no navegador' in ui.log_box.get('1.0', 'end')
            assert_download(ui, destination, 'mp4', audio=True, video=True, flags=flags)
            report['checks'].append('Download and validate HLS from nested JavaScript frames with Referer')
        else:
            report['browser_fallback'] = 'Skipped: Chrome or Edge not available'
        from media_converter import ConversionSettings, SUPPORTED_FORMATS, convert_file
        for fmt in SUPPORTED_FORMATS:
            output = convert_file(ui.ffmpeg_path, ui.ffprobe_path, fixture, folder / 'converted',
                                  ConversionSettings(fmt, quality='small'))
            assert output.stat().st_size > 0
            report['checks'].append(f'Convert and validate {fmt}')
        from PIL import Image
        from gif_creator import GifSettings, create_gif
        photos = []
        for index, color in enumerate(('red', 'green', 'blue')):
            photo = folder / f'photo-{index}.png'
            with Image.new('RGB', (160, 120), color) as image:
                image.save(photo)
            photos.append(photo)
        sequence = [photos[2], photos[0], photos[1]]
        animated = create_gif(ui.ffmpeg_path, ui.ffprobe_path, sequence, folder / 'gifs',
                              GifSettings(delay_ms=150), name='Sequence check')
        with Image.open(animated) as image:
            assert image.n_frames == 3
            assert image.info.get('loop') == 0
            for index, expected_channel in enumerate((2, 0, 1)):
                image.seek(index)
                assert image.info.get('duration') == 150
                pixel = image.convert('RGB').getpixel((80, 60))
                assert max(range(3), key=pixel.__getitem__) == expected_channel
        ui.gif_creator.add_files(sequence)
        assert list(ui.gif_creator._items.values()) == sequence
        report['checks'].append('Ordered photo GIF, frame colors, timing, loop and GIF tab queue')
        report['success'] = True
    except Exception as exc:
        report['error'] = str(exc)
    finally:
        if server:
            server.shutdown()
            server.server_close()
        if root:
            root.destroy()
        (folder / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['success'] else 1
