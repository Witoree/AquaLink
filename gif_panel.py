"""Photo GIF tab, with explicit click-order selection and numbered frames."""

import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

from aqua_ui import SMALL, ActionBar, ActivityLog, plural
from gif_creator import (IMAGE_EXTENSIONS, MAX_IMAGES, GifSettings, create_gif,
                         effective_delay, frame_order, natural_key, thumbnail)
from media_converter import CancelledError


class OrderedImagePicker(tk.Toplevel):
    """Record clicks, rather than trusting the native file dialog's return order."""

    def __init__(self, parent, kit, on_accept, initial_dir=None):
        super().__init__(parent)
        self.withdraw()
        self.on_accept = on_accept
        self.paths, self.chosen, self.anchor = [], [], None
        self.title("Adicionar fotos")
        self.geometry(f"{kit.px(720)}x{kit.px(540)}")
        self.minsize(kit.px(600), kit.px(420))
        kit.paint(self, bg="panel")
        self.transient(parent)
        gap, edge = kit.px(8), kit.px(16)
        bar = kit.frame(self)
        bar.pack(fill="x", padx=edge, pady=(edge, gap))
        kit.button(bar, "Escolher pasta…", self._browse).pack(side="right", padx=(gap, 0))
        self.folder_var = tk.StringVar(value="Nenhuma pasta escolhida")
        kit.wrapped(bar, textvariable=self.folder_var).pack(side="left", fill="x", expand=True)
        kit.label(self, "Clique nas fotos na ordem do GIF. Shift + clique inclui um intervalo.", "muted").pack(
            anchor="w", padx=edge, pady=(0, gap))
        bottom = kit.frame(self)
        bottom.pack(side="bottom", fill="x", padx=edge, pady=edge)
        self.count_var = tk.StringVar()
        kit.label(bottom, textvariable=self.count_var, fg="muted").pack(side="left")
        self.accept_button = kit.button(bottom, "Adicionar", self._accept, "Primary")
        self.accept_button.pack(side="right")
        kit.button(bottom, "Cancelar", self.destroy).pack(side="right", padx=(0, gap))
        self.tree = kit.table(self, (("order", "Ordem", 70, False), ("name", "Foto", 480, True)),
                              "Nenhuma foto nesta pasta.", show="headings", selectmode="none")
        self.tree.holder.pack(fill="both", expand=True, padx=edge)
        self.kit = kit
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", self._space)
        self.tree.bind("<Control-a>", self._all)
        self.bind("<Escape>", lambda _event: self.destroy())
        self._refresh()
        if initial_dir and Path(initial_dir).is_dir():
            self._load(Path(initial_dir))
        self.deiconify()
        self.grab_set()
        if not self.paths:
            self.after(80, self._browse)

    def _browse(self):
        folder = filedialog.askdirectory(parent=self, title="Pasta das fotos do GIF")
        if folder:
            self._load(Path(folder))

    def _load(self, folder):
        try:
            paths = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS), key=lambda p: natural_key(p.name))
        except OSError as exc:
            messagebox.showerror("Pasta de imagens", str(exc), parent=self)
            return
        self.paths, self.chosen, self.anchor = paths, [], None
        self.folder_var.set(str(folder))
        self.tree.delete(*self.tree.get_children())
        for index, path in enumerate(paths):
            self.tree.insert("", "end", iid=str(index), values=("", path.name))
        self.kit.show_empty(self.tree)
        self._refresh()

    def _choose(self, index, shift=False):
        if shift and self.anchor is not None:
            indices = range(min(self.anchor, index), max(self.anchor, index) + 1)
            for number in indices:
                if number not in self.chosen and len(self.chosen) < MAX_IMAGES:
                    self.chosen.append(number)
        elif index in self.chosen:
            self.chosen.remove(index)
        elif len(self.chosen) < MAX_IMAGES:
            self.chosen.append(index)
        else:
            self.bell()
        self.anchor = index
        self.tree.focus(str(index))
        self._refresh()

    def _click(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            self._choose(int(row), bool(event.state & 1))
            self.tree.focus_set()
            return "break"

    def _space(self, event):
        row = self.tree.focus()
        if row:
            self._choose(int(row), bool(event.state & 1))
        return "break"

    def _all(self, _event):
        for index in range(len(self.paths)):
            if len(self.chosen) >= MAX_IMAGES:
                break
            if index not in self.chosen:
                self.chosen.append(index)
        self._refresh()
        return "break"

    def _refresh(self):
        positions = {index: position for position, index in enumerate(self.chosen, 1)}
        for index, path in enumerate(self.paths):
            selected = index in positions
            self.tree.item(str(index), values=(positions.get(index, ""), path.name), tags=("chosen",) if selected else ())
        self.count_var.set(f"{plural(len(self.chosen), 'foto', 'fotos')} · máximo {MAX_IMAGES}")
        self.accept_button.configure(state="normal" if self.chosen else "disabled")

    def _accept(self):
        selected = [self.paths[index] for index in self.chosen]
        folder = self.paths[0].parent if self.paths else None
        self.destroy()
        self.on_accept(selected, folder)


class GifPanel:
    """Tk work stays on the UI thread; workers only enqueue results."""

    def __init__(self, notebook, kit, ffmpeg_path, ffprobe_path, on_busy):
        self.kit, self.on_busy = kit, on_busy
        self.ffmpeg_path, self.ffprobe_path = ffmpeg_path, ffprobe_path
        self.is_running, self.problem = False, ""
        self._events, self._thumb_jobs = queue.Queue(), queue.Queue()
        self._cancel, self._closed = threading.Event(), threading.Event()
        self._items, self._photos, self._next_id = {}, {}, 0
        self._picker, self._last_folder, self._drag = None, None, None
        self.delay_var = tk.StringVar(value="200")
        self.size_var = tk.StringVar(value="640")
        self.fit_var = tk.StringVar(value="Mostrar foto inteira")
        self.colors_var = tk.StringVar(value="256")
        self.background_var = tk.StringVar(value="Branco")
        self.loop_var, self.ping_var = tk.BooleanVar(value=True), tk.BooleanVar(value=False)
        self.name_var, self.summary_var = tk.StringVar(value="Meu GIF"), tk.StringVar()
        self.page = kit.page(notebook, "Criar GIFs")
        self._build()
        self.delay_var.trace_add("write", lambda *_: self._summary())
        self.ping_var.trace_add("write", lambda *_: self._summary())
        self._queue_changed()
        self.page.after(100, self._poll_events)
        threading.Thread(target=self._thumbnail_worker, daemon=True, name="AquaLinkGIFThumbnails").start()
        self.page.bind("<Destroy>", self._on_destroy, add="+")

    def _build(self):
        kit, gap = self.kit, self.kit.px(8)
        task = kit.task_panel(self.page, "Fotos")
        self.add_button = kit.button(task.head, "Adicionar…", self._choose_files)
        self.add_button.pack(side="right")
        self.files_tree = kit.table(task, (("order", "Ordem", 60, False), ("name", "Arquivo", 240, True)),
                                   "Adicione fotos para montar o GIF.", style="Photos.Aqua.Treeview",
                                   show="tree headings", selectmode="extended", height=3)
        self.files_tree.heading("#0", text="Foto", anchor="w")
        self.files_tree.column("#0", width=kit.px(90), stretch=False)
        self.files_tree.holder.grid(row=1, column=0, sticky="nsew")
        self.files_tree.bind("<ButtonPress-1>", self._drag_start, add="+")
        self.files_tree.bind("<ButtonRelease-1>", self._drag_end, add="+")
        self.files_tree.bind("<Delete>", lambda _event: self._remove())
        self.files_tree.bind("<<TreeviewSelect>>", lambda _event: self._refresh())
        tools = kit.frame(task)
        tools.grid(row=2, column=0, sticky="ew", pady=(gap, 0))
        def tool(text, command):
            button = kit.button(tools, text, command)
            button.pack(side="left", padx=(0, gap))
            return button
        remove, clear = tool("Remover", self._remove), tool("Limpar", self._clear)
        up, down = tool("Subir", lambda: self._move(-1)), tool("Descer", lambda: self._move(1))
        sort = tool("Ordenar por nome", self._sort)
        self._selection_tools, self._list_tools = (remove, up, down), (clear, sort)
        self.log = ActivityLog(kit, task, 3)

        options = kit.options_panel(self.page, "Ajustes")
        rows = kit.frame(options)
        rows.grid(row=1, column=0, sticky="ew")
        rows.columnconfigure(1, weight=1)
        def row(number, text, control):
            kit.label(rows, text).grid(row=number, column=0, sticky="w", padx=(0, kit.px(12)))
            control.grid(row=number, column=1, sticky="ew", pady=kit.px(3))
            return control
        self.name_entry = row(0, "Nome", kit.entry(rows, self.name_var, width=18))
        self.delay_spin = row(1, "Tempo por foto (ms)", ttk.Spinbox(rows, from_=20, to=10000, increment=10, width=8,
                                                                 textvariable=self.delay_var, style="Aqua.TSpinbox"))
        self._combos = [row(number, text, kit.combo(rows, variable, values, width=18)) for number, (text, variable, values) in enumerate((
            ("Maior lado (px)", self.size_var, ("320", "480", "640", "800", "1024", "1280", "1920")),
            ("Enquadramento", self.fit_var, ("Mostrar foto inteira", "Preencher e recortar")),
            ("Cores", self.colors_var, ("256", "128", "64")),
            ("Fundo", self.background_var, ("Branco", "Preto"))), 2)]
        self._checks = [kit.check(options, "Repetir sem parar", self.loop_var), kit.check(options, "Ida e volta", self.ping_var)]
        for number, check in enumerate(self._checks, 2):
            check.grid(row=number, column=0, sticky="w", pady=(gap if number == 2 else kit.px(3), 0))
        kit.wrapped(options, textvariable=self.summary_var, height=2, anchor="nw", fg="muted", font=SMALL).grid(row=4, column=0, sticky="ew", pady=(kit.px(10), 0))

        self.bar = ActionBar(kit, self.page, Path.home() / "Downloads" / "AquaLink GIFs", "Criar GIF", self.start, self.stop)

    def _choose_files(self):
        if self.is_running:
            return
        if self._picker is not None and self._picker.winfo_exists():
            self._picker.lift()
            return
        self._picker = OrderedImagePicker(self.page.winfo_toplevel(), self.kit, self._accept_photos, self._last_folder)

    def _accept_photos(self, paths, folder):
        self._last_folder = folder
        self.add_files(paths)

    def add_files(self, paths):
        if self.is_running:
            return
        known = {os.path.normcase(str(path)) for path in self._items.values()}
        for raw_path in paths:
            path = Path(raw_path).expanduser().resolve()
            key = os.path.normcase(str(path))
            if key in known or not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            if len(self._items) >= MAX_IMAGES:
                self.log.add(f"Limite de {MAX_IMAGES} fotos atingido.")
                break
            known.add(key)
            self._next_id += 1
            iid = str(self._next_id)
            self._items[iid] = path
            self.files_tree.insert("", "end", iid=iid, values=("", path.name))
            self._thumb_jobs.put((iid, path))
        self._queue_changed()

    def _thumbnail_worker(self):
        while not self._closed.is_set():
            try:
                iid, path = self._thumb_jobs.get(timeout=.2)
            except queue.Empty:
                continue
            try:
                image = thumbnail(path)
                self._events.put(("thumbnail", iid, image))
            except Exception as exc:
                self._events.put(("log", f"Miniatura indisponível: {path.name}: {exc}"))

    def _queue_changed(self):
        """The list was edited: renumber it and forget the previous result."""
        order = self.files_tree.get_children()
        for number, iid in enumerate(order, 1):
            self.files_tree.set(iid, "order", number)
        self.problem = ""
        self.bar.progress_var.set(0)
        self.bar.say(f"{plural(len(order), 'foto', 'fotos')} na lista" if order else "Nenhuma foto na lista")
        self.kit.show_empty(self.files_tree)
        self._summary()
        self._refresh()
        self.on_busy()

    def _refresh(self):
        idle = "disabled" if self.is_running else "normal"
        self.bar.set_busy(self.is_running, bool(self._items))
        for control in (self.add_button, self.name_entry, self.delay_spin, *self._checks):
            control.configure(state=idle)
        for control in self._list_tools:
            control.configure(state=idle if self._items else "disabled")
        for control in self._selection_tools:
            control.configure(state=idle if self.files_tree.selection() else "disabled")
        for combo in self._combos:
            combo.configure(state="disabled" if self.is_running else "readonly")

    def _summary(self):
        try:
            delay = effective_delay(self.delay_var.get())
            frames = len(frame_order(len(self._items), self.ping_var.get()))
        except Exception:
            self.summary_var.set("Use de 20 a 10.000 ms por foto, em passos de 10.")
            return
        seconds = f"{frames * delay / 1000:.2f}".replace(".", ",")
        self.summary_var.set(f"{plural(frames, 'quadro', 'quadros')}, {seconds} s por ciclo. A proporção segue a primeira foto."
                             if frames else "")

    def _move(self, direction):
        if self.is_running:
            return
        selected = set(self.files_tree.selection())
        order = list(self.files_tree.get_children())
        indices = range(len(order)) if direction < 0 else range(len(order) - 1, -1, -1)
        for index in indices:
            other = index + direction
            if order[index] in selected and 0 <= other < len(order) and order[other] not in selected:
                order[index], order[other] = order[other], order[index]
        for index, iid in enumerate(order):
            self.files_tree.move(iid, "", index)
        self._queue_changed()

    def _sort(self):
        if not self.is_running:
            for index, iid in enumerate(sorted(self._items, key=lambda item: natural_key(self._items[item].name))):
                self.files_tree.move(iid, "", index)
            self._queue_changed()

    def _remove(self):
        if not self.is_running:
            for iid in self.files_tree.selection():
                self._items.pop(iid, None)
                self._photos.pop(iid, None)
                self.files_tree.delete(iid)
            self._queue_changed()

    def _clear(self):
        if not self.is_running:
            self.files_tree.delete(*self.files_tree.get_children())
            self._items.clear()
            self._photos.clear()
            self._queue_changed()

    def _drag_start(self, event):
        row = self.files_tree.identify_row(event.y)
        self._drag = (row, event.y) if row and not self.is_running else None

    def _drag_end(self, event):
        if not self._drag or self.is_running:
            return
        source, start_y = self._drag
        self._drag = None
        target = self.files_tree.identify_row(event.y)
        if target and source != target and abs(event.y - start_y) > 5:
            self.files_tree.move(source, "", self.files_tree.index(target))
            self.files_tree.selection_set(source)
            self._queue_changed()

    def _set_busy(self, busy):
        self.is_running = busy
        self._refresh()
        self.on_busy()

    def start(self):
        if self.is_running or not self._items:
            return
        try:
            settings = GifSettings(delay_ms=effective_delay(self.delay_var.get()), max_size=int(self.size_var.get()),
                                   fit="contain" if self.fit_var.get() == "Mostrar foto inteira" else "crop",
                                   loop=self.loop_var.get(), ping_pong=self.ping_var.get(), colors=int(self.colors_var.get()),
                                   background="white" if self.background_var.get() == "Branco" else "black")
        except Exception as exc:
            messagebox.showerror("Ajustes", str(exc), parent=self.page.winfo_toplevel())
            return
        self.delay_var.set(str(settings.delay_ms))
        photos = [self._items[iid] for iid in self.files_tree.get_children()]
        output, name = self.bar.folder(), self.name_var.get()
        if output is None:
            return
        self.problem = ""
        self._cancel.clear()
        self.bar.progress_var.set(0)
        self.bar.say("Preparando…")
        self._set_busy(True)
        def run():
            try:
                result = create_gif(self.ffmpeg_path, self.ffprobe_path, photos, output, settings, self._cancel,
                                    lambda p: self._events.put(("progress", p)), lambda line: self._events.put(("log", line)), name)
            except CancelledError:
                self._events.put(("finished", "Interrompido", "text"))
            except Exception as exc:
                self._events.put(("finished", "Não foi possível criar o GIF", "danger"))
                self._events.put(("log", str(exc)))
            else:
                self._events.put(("finished", f"{result.name} criado", "success"))
        threading.Thread(target=run, daemon=True, name="AquaLinkGIFCreator").start()

    def stop(self):
        if self.is_running:
            self._cancel.set()
            self.bar.stop_button.configure(state="disabled")
            self.bar.say("Parando…")

    def _poll_events(self):
        for _ in range(100):
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "thumbnail":
                _, iid, image = event
                if iid in self._items:
                    self._photos[iid] = ImageTk.PhotoImage(image, master=self.page)
                    self.files_tree.item(iid, image=self._photos[iid])
                image.close()
            elif event[0] == "progress":
                self.bar.progress_var.set(event[1])
                if not self._cancel.is_set():
                    self.bar.say(f"Criando o GIF · {event[1]:.0f}%")
            elif event[0] == "log":
                self.log.add(event[1])
            elif event[0] == "finished":
                _, text, tone = event
                self.bar.say(text, tone)
                self.problem = "GIF: não foi criado" if tone == "danger" else ""
                self._set_busy(False)
        self.page.after(100, self._poll_events)

    def _on_destroy(self, event):
        if event.widget is self.page:
            self._cancel.set()
            self._closed.set()
