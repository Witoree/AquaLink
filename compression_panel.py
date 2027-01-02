"""The batch video compression tab."""

from decimal import Decimal, InvalidOperation
import math
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from aqua_ui import SMALL, ActionBar, plural
from media_converter import CancelledError, ConversionError
from video_compressor import MB, VIDEO_EXTENSIONS, compress_video


class CompressionPanel:
    def __init__(self, notebook, kit, ffmpeg, ffprobe, on_busy):
        self.kit, self.on_busy = kit, on_busy
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.is_running, self.problem = False, ""
        self._cancel, self._events = threading.Event(), queue.Queue()
        self._files, self._details = {}, {}
        self._slider_max = 1000
        self._slider_position = tk.DoubleVar()
        self.target = tk.StringVar(value="20")
        self.detail = tk.StringVar()
        self.page = kit.page(notebook, "Comprimir vídeos")
        self._build()
        self.target.trace_add("write", self._sync_slider)
        self._queue_changed()
        self.page.after(70, self._poll)

    def _build(self):
        kit, gap = self.kit, self.kit.px(8)
        task = kit.task_panel(self.page, "Vídeos")
        self.add_button = kit.button(task.head, "Adicionar…", self._choose_files)
        self.add_button.pack(side="right")
        self.add_folder = kit.button(task.head, "Adicionar pasta…", self._choose_folder)
        self.add_folder.pack(side="right", padx=(0, gap))
        self.tree = kit.table(task, (("file", "Vídeo", 230, True), ("size", "Original", 95, False), ("status", "Resultado", 170, False)),
                             "Adicione vídeos para comprimir.", show="headings", height=5)
        self.tree.holder.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Delete>", self._remove)
        self.tree.bind("<Control-a>", self._select_all)
        self.tree.bind("<<TreeviewSelect>>", self._select_details)
        tools = kit.frame(task)
        tools.grid(row=2, column=0, sticky="ew", pady=(gap, 0))
        self.remove_button = kit.button(tools, "Remover", self._remove)
        self.remove_button.pack(side="left")
        self.clear_button = kit.button(tools, "Limpar", self._clear)
        self.clear_button.pack(side="left", padx=(gap, 0))
        # Path or failure reason of the selected row.
        self.detail_label = kit.wrapped(task, textvariable=self.detail, fg="muted", font=SMALL)
        self.detail_label.grid(row=3, column=0, sticky="ew", pady=(gap, 0))

        options = kit.options_panel(self.page, "Tamanho máximo")
        size = kit.frame(options)
        size.grid(row=1, column=0, sticky="w", pady=(0, gap))
        self.target_entry = kit.entry(size, self.target, width=9)
        self.target_entry.pack(side="left")
        kit.label(size, "MB por vídeo").pack(side="left", padx=(gap, 0))
        self.slider = ttk.Scale(options, from_=0, to=1, variable=self._slider_position, command=self._slide,
                                takefocus=True, style="Aqua.Horizontal.TScale")
        self.slider.grid(row=2, column=0, sticky="ew")
        for key, offset in (("Left", -1), ("Right", 1)):
            self.slider.bind(f"<{key}>", lambda _event, increment=offset: self._step_slider(increment))
        ends = kit.frame(options)
        ends.grid(row=3, column=0, sticky="ew", pady=(kit.px(2), kit.px(12)))
        kit.label(ends, "1 MB", "muted", SMALL).pack(side="left")
        self.range_end = kit.label(ends, "", "muted", SMALL)
        self.range_end.pack(side="right")
        kit.wrapped(options, text="Limites pequenos podem reduzir a resolução, os quadros e o áudio.", fg="muted",
                    font=SMALL).grid(row=4, column=0, sticky="ew")

        self.bar = ActionBar(kit, self.page, Path.home() / "Downloads" / "AquaLink Comprimidos", "Comprimir", self.start, self.stop)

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
        self.range_end.configure(text=f"{self._slider_max:,} MB".replace(",", "."))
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
        paths = filedialog.askopenfilenames(parent=self.page, title="Adicionar vídeos",
                                            filetypes=[("Vídeos", pattern), ("Todos os arquivos", "*.*")])
        self.add_files(paths)

    def _choose_folder(self):
        directory = filedialog.askdirectory(parent=self.page, title="Pasta dos vídeos")
        if directory:
            try:
                paths = sorted((p for p in Path(directory).iterdir() if p.suffix.lower() in VIDEO_EXTENSIONS),
                               key=lambda path: path.name.casefold())
                self.add_files(paths)
            except OSError as error:
                messagebox.showerror("Pasta dos vídeos", str(error), parent=self.page)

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

    def _clear(self):
        if not self.is_running:
            self.tree.delete(*self.tree.get_children())
            self._files.clear()
            self._details.clear()
            self._queue_changed()

    def _queue_changed(self):
        """The list was edited: forget the previous result."""
        count = len(self._files)
        self.problem = ""
        self.bar.progress_var.set(0)
        self.bar.say(f"{plural(count, 'vídeo', 'vídeos')} na lista" if count else "Nenhum vídeo na lista")
        self.kit.show_empty(self.tree)
        self._update_slider_range()
        self._select_details()
        self.on_busy()

    def _select_details(self, _event=None):
        selection = self.tree.selection()
        row = selection[0] if len(selection) == 1 else None
        self.detail.set(self._details.get(row, ""))
        failed = row is not None and "error" in self.tree.item(row, "tags")
        self.kit.paint(self.detail_label, fg="danger" if failed else "muted")
        self._refresh_buttons()

    def _refresh_buttons(self):
        count = len(self._files)
        idle = "disabled" if self.is_running else "normal"
        self.bar.set_busy(self.is_running, bool(count))
        self.bar.start_button.configure(text=f"Comprimir {plural(count, 'vídeo', 'vídeos')}" if count else "Comprimir")
        for control in (self.add_button, self.add_folder, self.target_entry, self.slider):
            control.configure(state=idle)
        self.clear_button.configure(state=idle if count else "disabled")
        self.remove_button.configure(state=idle if self.tree.selection() else "disabled")
        if self._cancel.is_set():
            self.bar.stop_button.configure(state="disabled")

    def start(self):
        if self.is_running or not self._files:
            return
        target = self._read_target()
        if target is None:
            messagebox.showwarning("Tamanho máximo", "Digite um tamanho de pelo menos 1 MB.", parent=self.page)
            self.target_entry.focus_set()
            return
        folder = self.bar.folder()
        if folder is None:
            return
        jobs = tuple(self._files.items())
        for row, (path, _) in jobs:
            self._set_row(row, "Na fila", str(path))
        self.bar.progress_var.set(0)
        self.bar.say("Preparando…")
        self._cancel.clear()
        self.is_running, self.problem = True, ""
        self._select_details()
        self.on_busy()
        threading.Thread(target=self._run_batch, args=(jobs, folder, target), daemon=True).start()

    def stop(self):
        if self.is_running:
            self._cancel.set()
            self.bar.say("Parando…")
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
                    self._events.put(("row", row, "Falhou", detail, "error"))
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
                self.bar.progress_var.set((index * 100 + percent) / total)
                if not self._cancel.is_set():
                    self.bar.say(f"Comprimindo {index + 1} de {total} · {int(percent)}%")
            else:
                self._finish(*payload)
        self.page.after(70, self._poll)

    def _finish(self, total, done, failed, canceled):
        pending = total - done - failed
        self.is_running = False
        self._cancel.clear()
        self.bar.progress_var.set((done + failed) * 100 / total)
        summary = plural(done, "vídeo comprimido", "vídeos comprimidos")
        if canceled or pending:
            summary = f"Interrompido · {summary}"
        if failed:
            summary += f" · {plural(failed, 'falhou', 'falharam')}. Selecione o vídeo para ver o motivo."
            self.problem = f"Compressão: {plural(failed, 'vídeo falhou', 'vídeos falharam')}"
        self.bar.say(summary, "danger" if failed else "text" if canceled else "success")
        self._refresh_buttons()
        self.on_busy()
