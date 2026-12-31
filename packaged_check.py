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


def run(app_module, folder):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(folder / 'profile')
    root = None
    server = None
    report = {'success': False, 'checks': []}
    try:
        root = tk.Tk()
        root.withdraw()
        ui = app_module.DownloaderApp(root)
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
        for theme in ('dark', 'light'):
            ui.set_theme(theme, persist=False)
            root.update_idletasks()
        for width, height in ((1180, 840), (1040, 760)):
            root.geometry(f'{width}x{height}')
            root.update_idletasks()
            for widget in (ui.session_box, ui.session_file_btn, ui.download_btn, ui.log_box):
                assert widget.winfo_width() > 20, 'Collapsed control'
                assert widget.winfo_height() > 12, 'Collapsed control'
        report['checks'].append('UI, themes, session controls, icon and runtime')
        report['app_version'] = app_module.APP_VERSION
        report['engine_version'] = ui.binary_version(ui.ytdlp_path)
        report['js_runtime'] = ui.js_runtime.split(':', 1)[0]
        fixture = folder / 'sample.mp4'
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        subprocess.run([ui.ffmpeg_path, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        'color=c=blue:s=160x120:d=1', '-f', 'lavfi', '-i',
                        'sine=frequency=600:duration=1', '-c:v', 'libx264', '-pix_fmt',
                        'yuv420p', '-c:a', 'aac', str(fixture)], check=True, creationflags=flags)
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
