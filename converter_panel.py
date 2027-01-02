"""The local media conversion tab."""

import os
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog

from aqua_ui import SMALL, ActionBar, ActivityLog, plural
from media_converter import (AUDIO_FORMATS, VIDEO_FORMATS, CancelledError,
                             ConversionSettings, convert_file)


class ConverterPanel:
    """Worker threads only publish queue events; Tk stays on the UI thread."""

    VIDEO_FORMATS = tuple(fmt.upper() for fmt in VIDEO_FORMATS)
    AUDIO_FORMATS = tuple(fmt.upper() for fmt in AUDIO_FORMATS)
    QUALITIES = {"Alta qualidade": "high", "Equilíbrio": "balanced", "Arquivo menor": "small"}
    CODECS = {"MP4": "Vídeo H.264 e áudio AAC", "MKV": "Vídeo H.264 e áudio AAC", "MOV": "Vídeo H.264 e áudio AAC",
              "WEBM": "Vídeo VP9 e áudio Opus", "AVI": "Vídeo MPEG-4 e áudio MP3",
              "GIF": "Sem áudio. A qualidade define tamanho e quadros.", "M4A": "AAC", "MP3": "MP3",
              "WAV": "Sem compressão", "FLAC": "Compressão sem perdas", "AAC": "AAC em arquivo ADTS", "OGG": "Vorbis",
              "OPUS": "Opus, 48 kHz", "AIFF": "Sem compressão", "WMA": "Windows Media Audio, 44,1 kHz"}

    def __init__(self, notebook, kit, ffmpeg_path, ffprobe_path, on_busy):
        self.kit, self.on_busy = kit, on_busy
        self.ffmpeg_path, self.ffprobe_path = ffmpeg_path, ffprobe_path
        self.is_running, self.problem = False, ""
        self._cancel, self._events = threading.Event(), queue.Queue()
        self._items, self._next_id = {}, 0
        self._total = 0
        self.mode_var = tk.StringVar(value="video")
        self.format_var = tk.StringVar(value="MP4")
        self.quality_var = tk.StringVar(value="Alta qualidade")
        self.copy_var = tk.BooleanVar(value=False)
        self.page = kit.page(notebook, "Converter arquivos")
        self._build()
        self.page.after(100, self._poll_events)

    def _build(self):
        kit, gap = self.kit, self.kit.px(8)
        task = kit.task_panel(self.page, "Arquivos")
        self.add_button = kit.button(task.head, "Adicionar…", self._choose_files)
        self.add_button.pack(side="right")
        self.files_tree = kit.table(task, (("file", "Arquivo", 260, True), ("type", "Tipo", 60, False),
                                          ("status", "Situação", 120, False)),
                                   "Adicione vídeos ou áudios para converter.", show="headings", height=5, selectmode="extended")
        self.files_tree.holder.grid(row=1, column=0, sticky="nsew")
        self.files_tree.bind("<Delete>", lambda _event: self._remove_selected())
        self.files_tree.bind("<<TreeviewSelect>>", lambda _event: self._refresh())
        tools = kit.frame(task)
        tools.grid(row=2, column=0, sticky="ew", pady=(gap, 0))
        self.remove_button = kit.button(tools, "Remover", self._remove_selected)
        self.remove_button.pack(side="left")
        self.clear_button = kit.button(tools, "Limpar", self._clear_files)
        self.clear_button.pack(side="left", padx=(gap, 0))
        self.log = ActivityLog(kit, task, 3)

        options = kit.options_panel(self.page, "Formato")
        modes = kit.frame(options)
        modes.grid(row=1, column=0, sticky="w", pady=(0, kit.px(10)))
        self.mode_buttons = [kit.radio(modes, text, self.mode_var, value, self._mode_changed)
                             for text, value in (("Vídeo", "video"), ("Áudio", "audio"))]
        for button in self.mode_buttons:
            button.pack(side="left", padx=(0, kit.px(18)))
        self.format_combo = kit.field(options, 2, "Converter para", kit.combo(options, self.format_var, self.VIDEO_FORMATS))
        self.format_combo.bind("<<ComboboxSelected>>", lambda _event: self._format_changed(), add="+")
        self.format_hint = kit.wrapped(options, fg="muted", font=SMALL)
        self.format_hint.grid(row=4, column=0, sticky="ew", pady=(0, kit.px(12)))
        self.quality_combo = kit.field(options, 5, "Qualidade", kit.combo(options, self.quality_var, tuple(self.QUALITIES)))
        self.copy_check = kit.check(options, "Copiar vídeo sem recodificar", self.copy_var, self._format_changed)
        self.copy_check.grid(row=7, column=0, sticky="w")

        self.bar = ActionBar(kit, self.page, Path.home() / "Downloads" / "AquaLink Convertidos", "Converter", self.start, self.stop)
        self._mode_changed()
        self._queue_changed()

    def _choose_files(self):
        if self.is_running:
            return
        paths = filedialog.askopenfilenames(parent=self.page.winfo_toplevel(), title="Adicionar arquivos",
                                            filetypes=[("Vídeo e áudio", "*.mkv *.mp4 *.webm *.mov *.avi *.gif *.m4v *.ts *.mts *.m2ts *.mpg *.mpeg *.flv *.wmv *.mp3 *.m4a *.wav *.flac *.aac *.ogg *.opus *.aif *.aiff *.wma"),
                                                       ("Todos os arquivos", "*.*")])
        self.add_files(paths)

    def add_files(self, paths):
        if self.is_running:
            return
        known = {os.path.normcase(str(item["path"])) for item in self._items.values()}
        for raw_path in paths:
            path = Path(raw_path).expanduser().resolve()
            key = os.path.normcase(str(path))
            if key in known or not path.is_file():
                continue
            known.add(key)
            self._next_id += 1
            item_id = str(self._next_id)
            self._items[item_id] = {"path": path}
            self.files_tree.insert("", "end", iid=item_id, values=(path.name, path.suffix.lstrip(".").upper() or "—", "Na fila"))
        self._queue_changed()

    def _remove_selected(self):
        if self.is_running:
            return
        for item_id in self.files_tree.selection():
            self._items.pop(item_id, None)
            self.files_tree.delete(item_id)
        self._queue_changed()

    def _clear_files(self):
        if self.is_running:
            return
        self.files_tree.delete(*self.files_tree.get_children())
        self._items.clear()
        self._queue_changed()

    def _queue_changed(self):
        """The list was edited: forget the previous result."""
        count = len(self._items)
        self.problem = ""
        self.bar.progress_var.set(0)
        self.bar.say(f"{plural(count, 'arquivo', 'arquivos')} na lista" if count else "Nenhum arquivo na lista")
        self.kit.show_empty(self.files_tree)
        self._refresh()
        self.on_busy()

    def _refresh(self):
        busy, count = self.is_running, len(self._items)
        self.bar.set_busy(busy, bool(count))
        self.bar.start_button.configure(text=f"Converter {plural(count, 'arquivo', 'arquivos')}" if count else "Converter")
        idle = "disabled" if busy else "normal"
        for control in (self.add_button, self.copy_check, *self.mode_buttons):
            control.configure(state=idle)
        self.clear_button.configure(state=idle if count else "disabled")
        self.remove_button.configure(state=idle if self.files_tree.selection() else "disabled")
        self.format_combo.configure(state="disabled" if busy else "readonly")
        # Quality still controls the audio bitrate while video is copied.
        fixed = self.format_var.get() in ("WAV", "FLAC", "AIFF")
        self.quality_combo.configure(state="disabled" if busy or fixed else "readonly")

    def _mode_changed(self):
        formats = self.VIDEO_FORMATS if self.mode_var.get() == "video" else self.AUDIO_FORMATS
        self.format_combo.configure(values=formats)
        if self.format_var.get() not in formats:
            self.format_var.set(formats[0])
        self._format_changed()

    def _format_changed(self):
        fmt = self.format_var.get()
        if self.mode_var.get() == "video" and fmt != "GIF":
            self.copy_check.grid()
        else:
            self.copy_var.set(False)
            self.copy_check.grid_remove()
        hint = self.CODECS[fmt]
        if self.copy_var.get():
            hint = f"Vídeo original, se compatível, e áudio {({'WEBM': 'Opus', 'AVI': 'MP3'}).get(fmt, 'AAC')}"
        self.format_hint.configure(text=hint)
        self._refresh()

    def _set_busy(self, busy):
        self.is_running = busy
        self._refresh()
        self.on_busy()

    def start(self):
        if self.is_running or not self._items:
            return
        folder = self.bar.folder()
        if folder is None:
            return
        settings = ConversionSettings(output_format=self.format_var.get().lower(),
                                      quality=self.QUALITIES[self.quality_var.get()],
                                      copy_video=self.copy_var.get() and self.mode_var.get() == "video")
        batch = [(item_id, entry["path"]) for item_id, entry in self._items.items()]
        self._total, self.problem = len(batch), ""
        self._cancel.clear()
        self.bar.progress_var.set(0)
        self.bar.say("Preparando…")
        for item_id, _ in batch:
            self.files_tree.set(item_id, "status", "Na fila")
            self.files_tree.item(item_id, tags=())
        self._set_busy(True)
        threading.Thread(target=self._run_batch, args=(batch, Path(folder), settings), daemon=True,
                         name="AquaLinkConverter").start()

    def _run_batch(self, batch, output_dir, settings):
        succeeded = failed = 0
        for index, (item_id, source) in enumerate(batch, 1):
            if self._cancel.is_set():
                break
            self._events.put(("begin", item_id, index, source.name))
            try:
                output = convert_file(self.ffmpeg_path, self.ffprobe_path, source, output_dir, settings,
                                      self._cancel,
                                      lambda percent, iid=item_id: self._events.put(("progress", iid, percent)),
                                      lambda line: self._events.put(("log", str(line))))
            except CancelledError:
                self._events.put(("cancelled", item_id))
                break
            except Exception as exc:
                failed += 1
                self._events.put(("error", item_id, str(exc)))
            else:
                succeeded += 1
                self._events.put(("success", item_id, str(output)))
        self._events.put(("finished", succeeded, failed, self._cancel.is_set()))

    def stop(self):
        if self.is_running:
            self._cancel.set()
            self.bar.stop_button.configure(state="disabled")
            self.bar.say("Parando…")

    def _poll_events(self):
        # Limit work per tick so even very chatty subprocesses cannot freeze Tk.
        for _ in range(150):
            try:
                kind, *data = self._events.get_nowait()
            except queue.Empty:
                break
            if kind == "begin":
                item_id, self._index, _name = data
                self._show_progress(item_id, 0)
                self.files_tree.see(item_id)
            elif kind == "progress":
                self._show_progress(data[0], max(0.0, min(100.0, float(data[1]))))
            elif kind == "log":
                self.log.add(data[0])
            elif kind == "success":
                item_id, output = data
                self.files_tree.set(item_id, "status", "Concluído")
                self.files_tree.item(item_id, tags=("done",))
                self.log.add(f"Salvo em {output}")
                self.bar.progress_var.set(100)
            elif kind == "error":
                item_id, error = data
                self.files_tree.set(item_id, "status", "Falhou")
                self.files_tree.item(item_id, tags=("error",))
                self.log.add(f"{self._items[item_id]['path'].name}: {error}")
            elif kind == "cancelled":
                self.files_tree.set(data[0], "status", "Cancelado")
            elif kind == "finished":
                self._finish(*data)
        self.page.after(100, self._poll_events)

    def _show_progress(self, item_id, percent):
        self.bar.progress_var.set(percent)
        self.files_tree.set(item_id, "status", f"{percent:.0f}%")
        if not self._cancel.is_set():
            self.bar.say(f"Convertendo {self._index} de {self._total} · {percent:.0f}%")

    def _finish(self, succeeded, failed, cancelled):
        result = plural(succeeded, "arquivo convertido", "arquivos convertidos")
        if cancelled:
            for item_id in self._items:
                if self.files_tree.set(item_id, "status") == "Na fila":
                    self.files_tree.set(item_id, "status", "Não iniciado")
            result = f"Interrompido · {result}"
        if failed:
            result += f" · {plural(failed, 'falhou', 'falharam')}"
            self.problem = f"Conversão: {plural(failed, 'arquivo falhou', 'arquivos falharam')}"
        self.bar.say(result, "danger" if failed else "text" if cancelled else "success")
        self._set_busy(False)
