"""The AquaLink batch video compression tab."""

from decimal import Decimal, InvalidOperation
import math
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from media_converter import CancelledError, ConversionError
from video_compressor import MB, VIDEO_EXTENSIONS, compress_video
from platform_support import UI_FONT, UI_FONT_STRONG, open_folder


class CompressionPanel(tk.Frame):
    def __init__(self, master, ffmpeg, ffprobe, colors, on_busy):
        super().__init__(master, bg=colors["bg"])
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.colors, self.on_busy = colors, on_busy
        self.is_running = False
        self._cancel = threading.Event()
        self._events = queue.Queue()
        self._files, self._details = {}, {}
        self._slider_max = 1000
        self._slider_position = tk.DoubleVar()
        self.target = tk.StringVar(value="20")
        self.output = tk.StringVar(value=str(Path.home() / "Downloads" / "AquaLink Comprimidos"))
        self.status = tk.StringVar(value="Adicione vídeos para começar.")
        self.detail = tk.StringVar()
        self.range_text = tk.StringVar()
        self._build()
        self.target.trace_add("write", self._sync_slider)
        self._update_slider_range()
        self._refresh_buttons()
        self.after(70, self._poll)

    def _build(self):
        c = self.colors
        shell = tk.Frame(self, bg=c["bg"], padx=18, pady=14)
        shell.pack(fill="both", expand=True)
        tk.Label(shell, text="Comprimir vídeos em lote", bg=c["bg"], fg=c["navy"],
                 font=(UI_FONT_STRONG, 20)).pack(anchor="w")
        tk.Label(shell, text="Escolha o tamanho máximo de cada MP4. Metas menores podem reduzir a resolução, os quadros e o áudio.",
                 bg=c["bg"], fg=c["muted"], font=(UI_FONT, 10)).pack(anchor="w", pady=(3, 12))

        settings = tk.Frame(shell, bg=c["panel"], padx=14, pady=10, highlightthickness=1,
                            highlightbackground=c["line"])
        settings.pack(fill="x")
        settings.columnconfigure(1, weight=1)
        tk.Label(settings, text="Limite por vídeo", bg=c["panel"], fg=c["navy"],
                 font=(UI_FONT_STRONG, 10)).grid(row=0, column=0, sticky="w", padx=(0, 14))
        self.slider = ttk.Scale(settings, from_=0, to=1, variable=self._slider_position,
                                command=self._slide, takefocus=True, style="AquaCompression.Horizontal.TScale")
        self.slider.grid(row=0, column=1, sticky="ew", padx=(0, 12))
        self.target_entry = ttk.Entry(settings, width=10, textvariable=self.target)
        self.target_entry.grid(row=0, column=2)
        tk.Label(settings, text="MB", bg=c["panel"], fg=c["navy"]).grid(row=0, column=3, padx=(5, 0))
        tk.Label(settings, textvariable=self.range_text, bg=c["panel"], fg=c["muted"],
                 font=(UI_FONT, 9)).grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=(0, 6))
        for key, offset in (("Left", -1), ("Right", 1)):
            self.slider.bind(f"<{key}>", lambda event, increment=offset: self._step_slider(increment))
        tk.Label(settings, text="Pasta de saída", bg=c["panel"], fg=c["navy"],
                 font=(UI_FONT_STRONG, 10)).grid(row=2, column=0, sticky="w", padx=(0, 14))
        self.output_entry = ttk.Entry(settings, textvariable=self.output)
        self.output_entry.grid(row=2, column=1, sticky="ew", padx=(0, 12))
        self.browse = ttk.Button(settings, text="Escolher…", command=self._choose_output)
        self.browse.grid(row=2, column=2, columnspan=2, sticky="ew")

        toolbar = tk.Frame(shell, bg=c["bg"])
        toolbar.pack(fill="x", pady=(12, 6))
        self.add_button = ttk.Button(toolbar, text="Adicionar vídeos…", command=self._choose_files)
        self.add_folder = ttk.Button(toolbar, text="Adicionar pasta…", command=self._choose_folder)
        self.remove_button = ttk.Button(toolbar, text="Remover seleção", command=self._remove)
        for button in (self.add_button, self.add_folder, self.remove_button):
            button.pack(side="left", padx=(0, 6))
        ttk.Button(toolbar, text="Abrir pasta de saída", command=self._open_output).pack(side="right")

        table = tk.Frame(shell, bg=c["bg"])
        table.pack(fill="both", expand=True)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("file", "size", "status"), show="headings",
                                 height=5, style="AquaCompression.Treeview")
        for name, title, width, stretch in (("file", "Vídeo", 410, True),
                                            ("size", "Original", 115, False),
                                            ("status", "Resultado", 280, False)):
            self.tree.heading(name, text=title, anchor="w")
            self.tree.column(name, width=width, minwidth=60, stretch=stretch)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview,
                                  style="Aqua.Vertical.TScrollbar")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<Delete>", self._remove)
        self.tree.bind("<Control-a>", self._select_all)
        self.tree.bind("<<TreeviewSelect>>", self._select_details)

        details = tk.Label(shell, textvariable=self.detail, bg=c["bg"], fg=c["muted"],
                           justify="left", anchor="w", height=2, font=(UI_FONT, 9))
        details.pack(fill="x", pady=(4, 0))
        details.bind("<Configure>", lambda event: details.configure(wraplength=event.width - 10))
        bottom = tk.Frame(shell, bg=c["bg"])
        bottom.pack(fill="x")
        bottom.columnconfigure(0, weight=1)
        tk.Label(bottom, textvariable=self.status, bg=c["bg"], fg=c["navy"],
                 font=(UI_FONT, 10)).grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(bottom, maximum=100, style="Aqua.Horizontal.TProgressbar")
        self.progress.grid(row=1, column=0, sticky="ew", padx=(0, 14), pady=(5, 0))
        self.start_button = tk.Button(bottom, text="Comprimir em lote", command=self.start,
                                      bg=c["primary"], fg=c["on_accent"], activebackground=c["primary_hover"],
                                      activeforeground=c["on_accent"], disabledforeground=c["disabled"],
                                      bd=0, padx=15, pady=8, font=(UI_FONT_STRONG, 10))
        self.start_button.grid(row=0, column=1, rowspan=2, padx=(0, 8))
        self.stop_button = ttk.Button(bottom, text="Parar", command=self.stop)
        self.stop_button.grid(row=0, column=2, rowspan=2)
        self.configure_styles()

    def configure_styles(self):
        c = self.colors
        style = ttk.Style(self)
        style.configure("AquaCompression.Treeview", background=c["panel"], fieldbackground=c["panel"],
                        foreground=c["navy"], rowheight=31, borderwidth=0, font=(UI_FONT, 10))
        style.configure("AquaCompression.Treeview.Heading", background=c["panel_alt"],
                        foreground=c["muted"], font=(UI_FONT_STRONG, 9), relief="flat")
        style.map("AquaCompression.Treeview", background=[("selected", c["tree_selection"])],
                  foreground=[("selected", c["navy"])])
        style.configure("AquaCompression.Horizontal.TScale", background=c["panel"], troughcolor=c["panel_alt"],
                        bordercolor=c["line"], sliderlength=20)
        self.tree.tag_configure("done", foreground=c["success"])
        self.tree.tag_configure("error", foreground=c["danger"])

    def _read_target(self):
        try:
            value = Decimal(self.target.get().strip().replace(",", "."))
            if value.is_finite() and 1 <= value <= 9_000_000_000_000:
                return int(value * MB)
        except InvalidOperation:
            pass
        return None

    def _sync_slider(self, *_):
        limit = self._read_target()
        if limit is not None:
            self._slider_position.set(math.log(min(limit / MB, self._slider_max), self._slider_max))

    def _update_slider_range(self):
        largest = max((size for _, size in self._files.values()), default=0)
        self._slider_max = max(1000, math.ceil(largest / MB))
        maximum = f"{self._slider_max:,}".replace(",", ".")
        self.range_text.set(f"1 MB  ·  {maximum} MB")
        self._sync_slider()

    def _slide(self, value):
        self.target.set(str(round(self._slider_max ** float(value))))

    def _step_slider(self, offset):
        if not self.is_running:
            current = round((self._read_target() or MB) / MB)
            self.target.set(str(min(self._slider_max, max(1, current + offset))))
        return "break"

    def _choose_files(self):
        pattern = " ".join(f"*{suffix}" for suffix in sorted(VIDEO_EXTENSIONS))
        paths = filedialog.askopenfilenames(parent=self, title="Adicionar vídeos à compressão",
                                            filetypes=[("Vídeos", pattern), ("Todos os arquivos", "*.*")])
        self.add_files(paths)

    def _choose_folder(self):
        directory = filedialog.askdirectory(parent=self, title="Pasta dos vídeos")
        if directory:
            try:
                paths = sorted((p for p in Path(directory).iterdir() if p.suffix.lower() in VIDEO_EXTENSIONS),
                               key=lambda path: path.name.casefold())
                self.add_files(paths)
            except OSError as error:
                messagebox.showerror("Pasta dos vídeos", str(error), parent=self)

    def _choose_output(self):
        directory = filedialog.askdirectory(parent=self, title="Pasta dos vídeos comprimidos",
                                            initialdir=self.output.get())
        if directory:
            self.output.set(directory)

    def _open_output(self):
        try:
            if not self.output.get().strip():
                raise OSError("Escolha a pasta de saída.")
            folder = Path(self.output.get().strip()).expanduser()
            folder.mkdir(parents=True, exist_ok=True)
            open_folder(folder)
        except OSError as error:
            messagebox.showerror("Pasta de saída", str(error), parent=self)

    def add_files(self, paths):
        if self.is_running:
            return
        known = {path for path, _ in self._files.values()}
        for raw_path in paths:
            try:
                path = Path(raw_path).resolve()
                if path in known or not path.is_file():
                    continue
                size = path.stat().st_size
            except OSError:
                continue
            row = self.tree.insert("", "end", values=(path.name, self._format_size(size), "Na fila"))
            self._files[row] = (path, size)
            self._details[row] = str(path)
            known.add(path)
        self._queue_changed()

    @staticmethod
    def _format_size(size):
        return f"{size / MB:.2f} MB".replace(".", ",")

    def _remove(self, _event=None):
        if not self.is_running:
            for row in self.tree.selection():
                self.tree.delete(row)
                del self._files[row], self._details[row]
            self._queue_changed()

    def _select_all(self, _event):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def _queue_changed(self):
        count = len(self._files)
        self.status.set(f"{count} vídeo(s) na lista." if count else "Adicione vídeos para começar.")
        self._update_slider_range()
        self._select_details()

    def _select_details(self, _event=None):
        selection = self.tree.selection()
        self.detail.set(self._details.get(selection[0], "") if len(selection) == 1 else "")
        self._refresh_buttons()

    def _refresh_buttons(self):
        available = "disabled" if self.is_running else "normal"
        for control in (self.add_button, self.add_folder, self.browse, self.target_entry,
                        self.output_entry, self.slider):
            control.configure(state=available)
        self.remove_button.configure(state=available if self.tree.selection() else "disabled")
        self.start_button.configure(state=available if self._files else "disabled")
        self.stop_button.configure(state="normal" if self.is_running and not self._cancel.is_set() else "disabled")

    def start(self):
        if self.is_running or not self._files:
            return
        target = self._read_target()
        if target is None:
            messagebox.showwarning("Limite por vídeo", "Digite um tamanho válido de pelo menos 1 MB.", parent=self)
            self.target_entry.focus_set()
            return
        folder = self.output.get().strip()
        if not folder:
            messagebox.showwarning("Pasta de saída", "Escolha onde salvar os vídeos comprimidos.", parent=self)
            return
        jobs = tuple(self._files.items())
        for row, (path, _) in jobs:
            self._set_row(row, "Na fila", str(path))
        self.progress.configure(value=0)
        self.status.set("Preparando compressão…")
        self._cancel.clear()
        self.is_running = True
        self._select_details()
        self.on_busy()
        threading.Thread(target=self._run_batch, args=(jobs, folder, target), daemon=True).start()

    def stop(self):
        if self.is_running:
            self._cancel.set()
            self.status.set("Cancelando compressão…")
            self._refresh_buttons()

    def _run_batch(self, jobs, folder, target):
        done = failed = 0
        total = len(jobs)
        try:
            for index, (row, (path, _)) in enumerate(jobs):
                if self._cancel.is_set():
                    break
                self._events.put(("row", row, "Comprimindo…", str(path), ""))
                self._events.put(("progress", index, total, 0))
                try:
                    result, size, muted = compress_video(
                        self.ffmpeg, self.ffprobe, path, folder, target, self._cancel,
                        lambda percent: self._events.put(("progress", index, total, percent)))
                    done += 1
                    audio = " · sem áudio" if muted else ""
                    self._events.put(("row", row, self._format_size(size) + audio, str(result), "done"))
                except CancelledError:
                    self._events.put(("row", row, "Cancelado", str(path), ""))
                    break
                except (ConversionError, OSError, ValueError) as error:
                    failed += 1
                    detail = " · ".join(str(error).splitlines())[:500]
                    self._events.put(("row", row, f"Falhou · {detail}", detail, "error"))
        finally:
            self._events.put(("finished", total, done, failed, self._cancel.is_set()))

    def _set_row(self, row, status, detail, tag=""):
        self.tree.set(row, "status", status)
        self.tree.item(row, tags=(tag,) if tag else ())
        self._details[row] = detail

    def _poll(self):
        while not self._events.empty():
            kind, *payload = self._events.get_nowait()
            if kind == "row":
                self._set_row(*payload)
                self._select_details()
            elif kind == "progress":
                index, total, percent = payload
                self.progress.configure(value=(index * 100 + percent) / total)
                if not self._cancel.is_set():
                    self.status.set(f"Vídeo {index + 1} de {total}  ·  {int(percent)}%")
            else:
                total, done, failed, canceled = payload
                pending = total - done - failed
                self.is_running = False
                self.progress.configure(value=(done + failed) * 100 / total)
                summary = f"{done} comprimido(s)  ·  {failed} com erro"
                if canceled or pending:
                    summary += f"  ·  {pending} pendente(s)"
                self.status.set(summary)
                self._refresh_buttons()
                self.on_busy()
        self.after(70, self._poll)
