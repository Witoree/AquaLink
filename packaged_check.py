"""Offline diagnostic for the distributed executable; never uses real sessions."""
import functools
import http.server
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import tkinter as tk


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
        assert ui.gif_creator.winfo_exists(), 'GIF controls missing'
        assert ui.notebook.tab(ui.compressor, 'text') == 'Comprimir vídeos', 'Compression tab missing'
        for theme in ('dark', 'light'):
            ui.set_theme(theme, persist=False)
            root.update_idletasks()
        for width, height in (() if headless else ((1180, 840), (1040, 760))):
            root.geometry(f'{width}x{height}')
            root.update_idletasks()
            for widget in (ui.session_box, ui.session_file_btn, ui.download_btn, ui.log_box):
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

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(folder)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        ui.is_running = True
        cases = [('mp4', app_module.VIDEO_MODE, 'mp4'),
                 ('video-only', app_module.VIDEO_ONLY_MODE, 'mp4'),
                 ('m4a', app_module.AUDIO_MODE, 'm4a'),
                 ('mp3', app_module.AUDIO_MODE, 'mp3'),
                 ('wav', app_module.AUDIO_MODE, 'wav')]
        for label, mode, fmt in cases:
            destination = folder / label
            destination.mkdir(exist_ok=True)
            ui.download_one(f'http://127.0.0.1:{server.server_port}/sample.mp4', str(destination),
                            mode, 'best', fmt, True, True, False)
            files = list(destination.glob('*.' + fmt))
            assert len(files) == 1 and files[0].stat().st_size > 0
            result = subprocess.run([ui.ffprobe_path, '-v', 'error', '-show_streams', '-of', 'json', str(files[0])],
                                    capture_output=True, text=True, check=True, creationflags=flags)
            streams = json.loads(result.stdout)['streams']
            assert any(s['codec_type'] == 'audio' for s in streams) == (mode != app_module.VIDEO_ONLY_MODE)
            assert any(s['codec_type'] == 'video' for s in streams) == (mode != app_module.AUDIO_MODE)
            report['checks'].append(f'Download and validate {label}')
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
