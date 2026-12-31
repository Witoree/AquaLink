"""The local media conversion workspace for AquaLink."""

import os
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from media_converter import (AUDIO_FORMATS, VIDEO_FORMATS, CancelledError,
                             ConversionSettings, convert_file)


class ConverterPanel(tk.Frame):
    """A self-contained conversion view. Worker threads only publish queue events."""

    VIDEO_FORMATS = tuple(fmt.upper() for fmt in VIDEO_FORMATS)
    AUDIO_FORMATS = tuple(fmt.upper() for fmt in AUDIO_FORMATS)
    QUALITIES = {"Alta qualidade": "high", "Equilíbrio": "balanced", "Arquivo menor": "small"}

    def __init__(self, master, ffmpeg_path, ffprobe_path, colors, on_busy=None, **kwargs):
        super().__init__(master, bg=colors["bg"], **kwargs)
        self.colors = colors
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.on_busy = on_busy
        self.is_running = False
        self._cancel = threading.Event()
        self._events = queue.Queue()
        self._items = {}
        self._next_id = 0
        self._worker = None
        self._poll_id = None
        self._locked_widgets = []
        self._total = 0
        self._completed = 0
        self.mode_var = tk.StringVar(value="video")
        self.format_var = tk.StringVar(value="MP4")
        self.quality_var = tk.StringVar(value="Alta qualidade")
        self.copy_var = tk.BooleanVar(value=False)
        self.output_var = tk.StringVar(value=str(Path.home() / "Downloads" / "AquaLink Convertidos"))
        self.count_var = tk.StringVar(value="Nenhum arquivo na fila")
        self.status_var = tk.StringVar(value="Pronto para converter")
        self.progress_var = tk.DoubleVar(value=0)
        self.progress_label_var = tk.StringVar(value="0%")
        self._build()
        self._poll_id = self.after(100, self._poll_events)
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _label(self, master, text="", *, font=("Segoe UI", 10), fg=None, **kwargs):
        return tk.Label(master, text=text, font=font, bg=master.cget("bg"),
                        fg=fg or self.colors["navy"], **kwargs)

    def _button(self, master, text, command, *, primary=False, danger=False, compact=False):
        c = self.colors
        bg = c["primary"] if primary else c["sky_light"]
        fg = c["on_accent"] if primary else (c["danger"] if danger else c["navy"])
        button = tk.Button(master, text=text, command=command, font=("Segoe UI Semibold", 10),
                           bg=bg, fg=fg, activebackground=c["primary_hover"] if primary else c["panel_alt"],
                           activeforeground=fg, relief="flat", bd=0, highlightthickness=0,
                           padx=12 if compact else 18, pady=6 if compact else 8,
                           cursor="hand2", disabledforeground=c["disabled"])
        return button

    def _card(self, master):
        return tk.Frame(master, bg=self.colors["white"], highlightthickness=1,
                        highlightbackground=self.colors["line"], bd=0)

    def _build(self):
        c = self.colors
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        hero = tk.Frame(self, bg=c["bg"])
        hero.grid(row=0, column=0, sticky="ew", padx=20, pady=(10, 9))
        self._label(hero, "Seu arquivo. Em outro formato.", font=("Segoe UI Semibold", 21)).pack(anchor="w")
        self._label(hero, "Vídeo, GIF e áudio, convertidos no seu computador.", fg=c["muted"]).pack(anchor="w", pady=(3, 0))

        body = tk.Frame(self, bg=c["bg"])
        body.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 16))
        body.columnconfigure(0, weight=3, minsize=430)
        body.columnconfigure(1, weight=2, minsize=365)
        body.rowconfigure(0, weight=1)

        files_card = self._card(body)
        files_card.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        files_card.columnconfigure(0, weight=1)
        files_card.rowconfigure(2, weight=1)
        title = tk.Frame(files_card, bg=c["white"])
        title.grid(row=0, column=0, sticky="ew", padx=17, pady=(15, 11))
        self._label(title, "01", font=("Segoe UI Semibold", 10), fg=c["water_dark"]).pack(side="left")
        self._label(title, "Arquivos locais", font=("Segoe UI Semibold", 13)).pack(side="left", padx=(10, 0))
        self.add_button = self._button(title, "+  Adicionar", self._choose_files, compact=True)
        self.add_button.pack(side="right")
        self._locked_widgets.append(self.add_button)
        self._label(files_card, "MP4, MKV, WebM, MOV, AVI, GIF e formatos de áudio.",
                    fg=c["muted"], font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", padx=17, pady=(0, 11))

        queue_frame = tk.Frame(files_card, bg=c["panel"])
        queue_frame.grid(row=2, column=0, sticky="nsew", padx=17)
        queue_frame.columnconfigure(0, weight=1)
        queue_frame.rowconfigure(0, weight=1)
        self.configure_styles()
        self.files_tree = ttk.Treeview(queue_frame, columns=("file", "type", "status"), show="headings",
                                       height=5, selectmode="extended", style="AquaConvert.Treeview")
        self.files_tree.heading("file", text="ARQUIVO", anchor="w")
        self.files_tree.heading("type", text="TIPO", anchor="w")
        self.files_tree.heading("status", text="STATUS", anchor="w")
        self.files_tree.column("file", width=230, minwidth=125, stretch=True)
        self.files_tree.column("type", width=58, minwidth=48, stretch=False)
        self.files_tree.column("status", width=116, minwidth=100, stretch=False)
        self.files_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(queue_frame, orient="vertical", command=self.files_tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.files_tree.configure(yscrollcommand=scroll.set)
        self.files_tree.tag_configure("done", foreground=c["success"])
        self.files_tree.tag_configure("error", foreground=c["danger"])
        self.files_tree.bind("<Delete>", lambda _event: self._remove_selected())
        self.empty_state = tk.Frame(queue_frame, bg=c["panel"])
        self.empty_state.place(relx=0.48, rely=0.56, anchor="center")
        self._label(self.empty_state, "↻", font=("Segoe UI", 30), fg=c["water_dark"]).pack()
        self._label(self.empty_state, "Uma nova versão do seu arquivo", font=("Segoe UI Semibold", 11)).pack(pady=(2, 3))
        self._label(self.empty_state, "Adicione um ou vários arquivos para começar.", fg=c["muted"],
                    font=("Segoe UI", 9)).pack()

        queue_actions = tk.Frame(files_card, bg=c["white"])
        queue_actions.grid(row=3, column=0, sticky="ew", padx=17, pady=(9, 11))
        self._label(queue_actions, textvariable=self.count_var, font=("Segoe UI", 9), fg=c["muted"]).pack(side="left")
        self.clear_button = self._button(queue_actions, "Limpar", self._clear_files, compact=True)
        self.clear_button.pack(side="right")
        self.remove_button = self._button(queue_actions, "Remover", self._remove_selected, compact=True)
        self.remove_button.pack(side="right", padx=(0, 6))
        self._locked_widgets.extend((self.clear_button, self.remove_button))

        log_head = tk.Frame(files_card, bg=c["panel_alt"])
        log_head.grid(row=4, column=0, sticky="ew")
        self._label(log_head, "ATIVIDADE", font=("Segoe UI Semibold", 8), fg=c["water_dark"]).pack(anchor="w", padx=17, pady=7)
        log_frame = tk.Frame(files_card, bg=c["panel"])
        log_frame.grid(row=5, column=0, sticky="ew")
        log_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=4, wrap="word", bg=c["panel"], fg=c["muted"],
                                font=("Segoe UI", 9), relief="flat", bd=0, padx=17, pady=9,
                                state="disabled", takefocus=False)
        self.log_text.grid(row=0, column=0, sticky="ew")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self._append_log("Seus arquivos originais são preservados. Os convertidos ficam na pasta de saída.")

        settings_card = self._card(body)
        settings_card.grid(row=0, column=1, sticky="nsew")
        settings_card.columnconfigure(0, weight=1)
        settings_card.rowconfigure(8, weight=1)
        title = tk.Frame(settings_card, bg=c["white"])
        title.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 10))
        self._label(title, "02", font=("Segoe UI Semibold", 10), fg=c["water_dark"]).pack(side="left")
        self._label(title, "Formato de saída", font=("Segoe UI Semibold", 13)).pack(side="left", padx=(10, 0))

        mode_frame = tk.Frame(settings_card, bg=c["panel_alt"], padx=3, pady=3)
        mode_frame.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 12))
        mode_frame.columnconfigure((0, 1), weight=1)
        self.mode_buttons = []
        for column, (name, value) in enumerate((("Vídeo", "video"), ("Áudio", "audio"))):
            button = tk.Radiobutton(mode_frame, text=name, value=value, variable=self.mode_var,
                                    command=self._mode_changed, indicatoron=False, bd=0, relief="flat",
                                    offrelief="flat", overrelief="flat", bg=c["panel_alt"], fg=c["muted"],
                                    selectcolor=c["white"], activebackground=c["sky_light"],
                                    activeforeground=c["water_dark"], font=("Segoe UI Semibold", 11),
                                    cursor="hand2", padx=14, pady=5, highlightthickness=0)
            button.grid(row=0, column=column, sticky="ew")
            self.mode_buttons.append(button)
        self._locked_widgets.extend(self.mode_buttons)

        options = tk.Frame(settings_card, bg=c["white"])
        options.grid(row=2, column=0, sticky="ew", padx=18)
        options.columnconfigure((0, 1), weight=1)
        self._label(options, "Converter para", fg=c["muted"], font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", pady=(0, 5))
        self._label(options, "Qualidade", fg=c["muted"], font=("Segoe UI", 9)).grid(row=0, column=1, sticky="w", padx=(12, 0), pady=(0, 5))
        self.format_combo = ttk.Combobox(options, textvariable=self.format_var, values=self.VIDEO_FORMATS,
                                        state="readonly", style="Aqua.TCombobox", font=("Segoe UI", 10), width=9)
        self.format_combo.grid(row=1, column=0, sticky="ew")
        self.format_combo.bind("<<ComboboxSelected>>", lambda _event: self._format_changed())
        self.quality_combo = ttk.Combobox(options, textvariable=self.quality_var, values=tuple(self.QUALITIES),
                                         state="readonly", style="Aqua.TCombobox", font=("Segoe UI", 10), width=15)
        self.quality_combo.grid(row=1, column=1, sticky="ew", padx=(12, 0))
        self.format_hint = self._label(settings_card, "MP4 · vídeo H.264 + áudio AAC", fg=c["water_dark"],
                                       font=("Segoe UI", 9), anchor="w")
        self.format_hint.grid(row=3, column=0, sticky="ew", padx=18, pady=(6, 6))

        self.copy_frame = tk.Frame(settings_card, bg=c["white"])
        self.copy_frame.grid(row=4, column=0, sticky="ew", padx=15, pady=(0, 8))
        self.copy_check = tk.Checkbutton(self.copy_frame, text="Copiar vídeo sem recodificar", variable=self.copy_var,
                                        command=self._copy_changed, font=("Segoe UI", 10), bg=c["white"],
                                        fg=c["navy"], activebackground=c["white"], selectcolor=c["sky_light"],
                                        highlightthickness=0, bd=0, anchor="w", cursor="hand2")
        self.copy_check.pack(anchor="w")
        self._locked_widgets.append(self.copy_check)

        output = tk.Frame(settings_card, bg=c["white"])
        output.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 8))
        output.columnconfigure(0, weight=1)
        self._label(output, "Salvar em", fg=c["muted"], font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", pady=(0, 5))
        path_row = tk.Frame(output, bg=c["white"])
        path_row.grid(row=1, column=0, sticky="ew")
        path_row.columnconfigure(0, weight=1)
        self.output_entry = tk.Entry(path_row, textvariable=self.output_var, state="readonly",
                                     readonlybackground=c["panel"], fg=c["navy"], relief="solid", bd=1,
                                     font=("Segoe UI", 9), highlightthickness=0, width=20)
        self.output_entry.grid(row=0, column=0, sticky="ew", ipady=7)
        self.browse_button = self._button(path_row, "Alterar", self._choose_output, compact=True)
        self.browse_button.grid(row=0, column=1, padx=(7, 0))
        self._locked_widgets.append(self.browse_button)

        progress = tk.Frame(settings_card, bg=c["sky_light"], padx=12, pady=8)
        progress.grid(row=6, column=0, sticky="ew", padx=18, pady=(0, 9))
        progress.columnconfigure(0, weight=1)
        self._label(progress, textvariable=self.status_var, font=("Segoe UI Semibold", 10),
                    anchor="w", wraplength=285).grid(row=0, column=0, sticky="ew")
        self._label(progress, textvariable=self.progress_label_var, font=("Segoe UI", 9),
                    fg=c["water_dark"]).grid(row=1, column=1, padx=(9, 0), pady=(8, 0))
        self.progress_bar = ttk.Progressbar(progress, variable=self.progress_var, maximum=100,
                                            style="AquaConvert.Horizontal.TProgressbar")
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        actions = tk.Frame(settings_card, bg=c["white"])
        actions.grid(row=7, column=0, sticky="ew", padx=18, pady=(0, 11))
        actions.columnconfigure(0, weight=1)
        self.start_button = self._button(actions, "Converter arquivos", self.start, primary=True)
        self.start_button.grid(row=0, column=0, sticky="ew")
        self.start_button.configure(state="disabled")
        self.stop_button = self._button(actions, "Parar", self.stop, danger=True)
        self.stop_button.grid(row=0, column=1, padx=(8, 0))
        self.stop_button.configure(state="disabled")
        self.open_button = self._button(settings_card, "Abrir pasta de saída  ↗", self._open_output, compact=True)
        self.open_button.grid(row=9, column=0, sticky="ew", padx=18, pady=(0, 12))
        self._mode_changed()

    def configure_styles(self):
        c = self.colors
        style = ttk.Style(self)
        style.configure("AquaConvert.Treeview", background=c["panel"], fieldbackground=c["panel"],
                        foreground=c["navy"], rowheight=34, font=("Segoe UI", 10), borderwidth=0,
                        bordercolor=c["line"], lightcolor=c["line"], darkcolor=c["line"])
        style.configure("AquaConvert.Treeview.Heading", background=c["panel_alt"], foreground=c["muted"],
                        font=("Segoe UI Semibold", 9), relief="flat")
        style.map("AquaConvert.Treeview", background=[("selected", c["tree_selection"])],
                  foreground=[("selected", c["navy"])])
        style.configure("AquaConvert.Horizontal.TProgressbar", troughcolor=c["panel_alt"],
                        background=c["lime"], lightcolor=c["lime"], darkcolor=c["lime_dark"],
                        bordercolor=c["panel_alt"], thickness=9)
        if hasattr(self, "files_tree"):
            self.files_tree.tag_configure("done", foreground=c["success"])
            self.files_tree.tag_configure("error", foreground=c["danger"])

    def _choose_files(self):
        if self.is_running:
            return
        paths = filedialog.askopenfilenames(parent=self.winfo_toplevel(), title="Adicionar vídeos ou áudios",
                                            filetypes=[("Vídeo e áudio", "*.mkv *.mp4 *.webm *.mov *.avi *.gif *.m4v *.ts *.mts *.m2ts *.mpg *.mpeg *.flv *.wmv *.mp3 *.m4a *.wav *.flac *.aac *.ogg *.opus *.aif *.aiff *.wma"),
                                                       ("Todos os arquivos", "*.*")])
        self.add_files(paths)

    def add_files(self, paths):
        """Add paths from a picker or a future drag-and-drop integration."""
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
            self._items[item_id] = {"path": path, "output": None}
            self.files_tree.insert("", "end", iid=item_id, values=(path.name, path.suffix.lstrip(".").upper() or "—", "Na fila"))
        self._refresh_count()

    def _remove_selected(self):
        if self.is_running:
            return
        for item_id in self.files_tree.selection():
            self._items.pop(item_id, None)
            self.files_tree.delete(item_id)
        self._refresh_count()

    def _clear_files(self):
        if self.is_running:
            return
        self.files_tree.delete(*self.files_tree.get_children())
        self._items.clear()
        self._refresh_count()

    def _refresh_count(self):
        count = len(self._items)
        self.count_var.set(f"{count} arquivo{'s' if count != 1 else ''} na fila" if count else "Nenhum arquivo na fila")
        if count:
            self.empty_state.place_forget()
        else:
            self.empty_state.place(relx=0.48, rely=0.56, anchor="center")
        self.start_button.configure(state="normal" if count and not self.is_running else "disabled")
        if not self.is_running:
            self.start_button.configure(text=f"Converter {count} arquivo{'s' if count != 1 else ''}" if count else "Converter arquivos")

    def _mode_changed(self):
        video = self.mode_var.get() == "video"
        formats = self.VIDEO_FORMATS if video else self.AUDIO_FORMATS
        self.format_combo.configure(values=formats)
        if self.format_var.get() not in formats:
            self.format_var.set(formats[0])
        if video:
            self.copy_frame.grid()
        else:
            self.copy_var.set(False)
            self.copy_frame.grid_remove()
        self._format_changed()

    def _format_changed(self):
        hints = {"MP4": "MP4 · vídeo H.264 + áudio AAC", "MKV": "MKV · vídeo H.264 + áudio AAC",
                 "MOV": "MOV · vídeo H.264 + áudio AAC", "WEBM": "WebM · vídeo VP9 + áudio Opus",
                 "AVI": "AVI · vídeo MPEG-4 + áudio MP3", "GIF": "GIF · sem áudio; qualidade ajusta tamanho/FPS",
                 "M4A": "M4A · áudio AAC, compacto e compatível", "MP3": "MP3 · áudio para ouvir em qualquer lugar",
                 "WAV": "WAV · áudio PCM sem compressão", "FLAC": "FLAC · áudio com compressão sem perdas",
                 "AAC": "AAC · áudio compacto em arquivo ADTS", "OGG": "OGG · áudio Vorbis",
                 "OPUS": "Opus · áudio compacto, 48 kHz", "AIFF": "AIFF · áudio PCM sem compressão",
                 "WMA": "WMA · Windows Media Audio, 44,1 kHz"}
        can_copy = self.mode_var.get() == "video" and self.format_var.get() != "GIF"
        if can_copy:
            self.copy_frame.grid()
        else:
            self.copy_var.set(False)
            self.copy_frame.grid_remove()
        hint = hints[self.format_var.get()]
        if self.copy_var.get() and can_copy:
            audio_codec = {"WEBM": "Opus", "AVI": "MP3"}.get(self.format_var.get(), "AAC")
            hint = f"{self.format_var.get()} · vídeo original se compatível + {audio_codec}"
        self.format_hint.configure(text=hint)
        self._update_quality_state()

    def _copy_changed(self):
        self._format_changed()

    def _update_quality_state(self):
        # Quality continues to control audio bitrate while video is copied.
        quality_enabled = not self.is_running and self.format_var.get() not in ("WAV", "FLAC", "AIFF")
        self.quality_combo.configure(state="readonly" if quality_enabled else "disabled")

    def _choose_output(self):
        if self.is_running:
            return
        directory = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Pasta dos arquivos convertidos",
                                             initialdir=self.output_var.get(), mustexist=False)
        if directory:
            self.output_var.set(directory)

    def _open_output(self):
        directory = Path(self.output_var.get())
        try:
            directory.mkdir(parents=True, exist_ok=True)
            os.startfile(str(directory))
        except OSError as exc:
            messagebox.showerror("Pasta de saída", f"Não foi possível abrir a pasta.\n\n{exc}", parent=self.winfo_toplevel())

    def _set_busy(self, busy):
        self.is_running = busy
        for widget in self._locked_widgets:
            widget.configure(state="disabled" if busy else "normal")
        self.format_combo.configure(state="disabled" if busy else "readonly")
        self._update_quality_state()
        self.stop_button.configure(state="normal" if busy else "disabled")
        self._refresh_count()
        if self.on_busy:
            self.on_busy(busy)

    def start(self):
        if self.is_running or not self._items:
            return
        settings = ConversionSettings(output_format=self.format_var.get().lower(),
                                      quality=self.QUALITIES[self.quality_var.get()],
                                      copy_video=self.copy_var.get() and self.mode_var.get() == "video")
        output_dir = Path(self.output_var.get())
        batch = [(item_id, entry["path"]) for item_id, entry in self._items.items()]
        self._total = len(batch)
        self._completed = 0
        self._cancel.clear()
        self.progress_var.set(0)
        self.progress_label_var.set("0%")
        self.status_var.set(f"Preparando 1 de {self._total}…")
        for item_id, _ in batch:
            self.files_tree.set(item_id, "status", "Na fila")
            self.files_tree.item(item_id, tags=())
            self._items[item_id]["output"] = None
        self._append_log(f"Iniciando {self._total} arquivo(s) → {settings.output_format.upper()}.")
        self._set_busy(True)
        self._worker = threading.Thread(target=self._run_batch, args=(batch, output_dir, settings), daemon=True,
                                        name="AquaLinkConverter")
        self._worker.start()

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
            self.stop_button.configure(state="disabled")
            self.status_var.set("Parando a conversão…")

    def shutdown(self):
        """Request cancellation; callers may wait until is_running becomes False."""
        self.stop()
        return not self.is_running

    def _append_log(self, line):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", str(line).strip() + "\n")
        if int(self.log_text.index("end-1c").split(".")[0]) > 300:
            self.log_text.delete("1.0", "51.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _poll_events(self):
        # Limit work per tick so even very chatty subprocesses cannot freeze Tk.
        for _ in range(150):
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "begin":
                _, item_id, index, name = event
                self.status_var.set(f"Convertendo {index} de {self._total}")
                self.progress_var.set(0)
                self.progress_label_var.set("0%")
                self.files_tree.set(item_id, "status", "Convertendo…")
                self.files_tree.see(item_id)
                self._append_log(f"{index}/{self._total} · {name}")
            elif kind == "progress":
                _, item_id, percent = event
                percent = max(0.0, min(100.0, float(percent)))
                self.progress_var.set(percent)
                self.progress_label_var.set(f"{percent:.0f}%")
                self.files_tree.set(item_id, "status", f"{percent:.0f}%")
            elif kind == "log":
                self._append_log(event[1])
            elif kind == "success":
                _, item_id, output = event
                self._completed += 1
                self._items[item_id]["output"] = output
                self.files_tree.set(item_id, "status", "Concluído")
                self.files_tree.item(item_id, tags=("done",))
                self._append_log(f"Salvo: {output}")
                self.progress_var.set(100)
                self.progress_label_var.set("100%")
            elif kind == "error":
                _, item_id, error = event
                self._completed += 1
                self.files_tree.set(item_id, "status", "Falhou")
                self.files_tree.item(item_id, tags=("error",))
                self._append_log(f"{self._items[item_id]['path'].name}: {error}")
            elif kind == "cancelled":
                self.files_tree.set(event[1], "status", "Cancelado")
            elif kind == "finished":
                _, succeeded, failed, cancelled = event
                if cancelled:
                    for item_id in self._items:
                        if self.files_tree.set(item_id, "status") == "Na fila":
                            self.files_tree.set(item_id, "status", "Não iniciado")
                    result = f"Interrompido · {succeeded} de {self._total} convertido(s)"
                elif failed:
                    result = f"{succeeded} convertido(s) · {failed} falha(s)"
                else:
                    result = f"Pronto! {succeeded} de {self._total} convertido(s)"
                self.status_var.set(result)
                self._append_log(result + ".")
                self._set_busy(False)
        if self.is_running:
            self.count_var.set(f"{self._completed} de {self._total} finalizados")
        self._poll_id = self.after(100, self._poll_events)

    def _on_destroy(self, event):
        if event.widget is self:
            self._cancel.set()
            if self._poll_id is not None:
                try:
                    self.after_cancel(self._poll_id)
                except tk.TclError:
                    pass
                self._poll_id = None
