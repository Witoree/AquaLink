"""Photo GIF workspace with explicit click-order selection and numbered frames."""

import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk

from gif_creator import (IMAGE_EXTENSIONS, MAX_IMAGES, GifSettings, create_gif,
                         effective_delay, frame_order, natural_key, thumbnail)
from media_converter import CancelledError
from platform_support import UI_FONT, UI_FONT_STRONG, bind_mouse_wheel, open_folder, wheel_direction


class OrderedImagePicker(tk.Toplevel):
    """Record clicks, rather than trusting the native file dialog's return order."""

    def __init__(self, parent, colors, on_accept, initial_dir=None):
        super().__init__(parent)
        self.withdraw()
        self.colors, self.on_accept = colors, on_accept
        self.paths, self.chosen, self.anchor = [], [], None
        self.title("Escolher fotos na ordem do GIF")
        self.geometry("720x540")
        self.minsize(600, 420)
        self.configure(bg=colors["bg"])
        self.transient(parent)
        bar = tk.Frame(self, bg=colors["bg"])
        bar.pack(fill="x", padx=16, pady=12)
        ttk.Button(bar, text="Escolher pasta…", command=self._browse).pack(side="right")
        self.folder_var = tk.StringVar(value="Escolha a pasta das imagens")
        tk.Label(bar, textvariable=self.folder_var, anchor="w", bg=colors["bg"], fg=colors["navy"],
                 wraplength=490).pack(side="left", fill="x", expand=True)
        tk.Label(self, text="Clique nas fotos na ordem desejada. Clique novamente para tirar da seleção.\nShift + clique inclui um intervalo, de cima para baixo; você pode reordenar depois.",
                 justify="left", bg=colors["bg"], fg=colors["muted"], font=(UI_FONT, 10)).pack(anchor="w", padx=16, pady=(0, 12))
        body = tk.Frame(self, bg=colors["bg"])
        body.pack(fill="both", expand=True, padx=16)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(body, columns=("order", "name"), show="headings", selectmode="none", style="AquaGifPicker.Treeview")
        self.tree.heading("order", text="ORDEM")
        self.tree.heading("name", text="IMAGEM", anchor="w")
        self.tree.column("order", width=70, stretch=False, anchor="center")
        self.tree.column("name", width=480)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(body, command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.tag_configure("chosen", background=colors["tree_selection"])
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", self._space)
        self.tree.bind("<Control-a>", self._all)
        bottom = tk.Frame(self, bg=colors["bg"])
        bottom.pack(fill="x", padx=16, pady=14)
        self.count_var = tk.StringVar(value="0 fotos selecionadas")
        tk.Label(bottom, textvariable=self.count_var, bg=colors["bg"], fg=colors["muted"]).pack(side="left")
        ttk.Button(bottom, text="Cancelar", command=self.destroy).pack(side="right")
        self.accept_button = ttk.Button(bottom, text="Adicionar na sequência", command=self._accept, state="disabled")
        self.accept_button.pack(side="right", padx=(0, 8))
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
        self.count_var.set(f"{len(self.chosen)} foto(s) · máximo {MAX_IMAGES}")
        self.accept_button.configure(state="normal" if self.chosen else "disabled")

    def _accept(self):
        selected = [self.paths[index] for index in self.chosen]
        folder = self.paths[0].parent if self.paths else None
        self.destroy()
        self.on_accept(selected, folder)


class GifPanel(tk.Frame):
    """Tk work stays on the UI thread; workers only enqueue results."""

    def __init__(self, master, ffmpeg_path, ffprobe_path, colors, on_busy=None, **kwargs):
        super().__init__(master, bg=colors["bg"], **kwargs)
        self.colors, self.ffmpeg_path, self.ffprobe_path = colors, ffmpeg_path, ffprobe_path
        self.on_busy, self.is_running = on_busy, False
        self._events, self._thumb_jobs = queue.Queue(), queue.Queue()
        self._cancel, self._closed = threading.Event(), threading.Event()
        self._items, self._photos, self._next_id = {}, {}, 0
        self._picker, self._last_folder, self._drag = None, None, None
        self._locked, self._combos = [], []
        self.delay_var = tk.StringVar(value="200")
        self.size_var = tk.StringVar(value="640")
        self.fit_var = tk.StringVar(value="Mostrar foto inteira")
        self.colors_var = tk.StringVar(value="256")
        self.background_var = tk.StringVar(value="Branco")
        self.loop_var, self.ping_var = tk.BooleanVar(value=True), tk.BooleanVar(value=False)
        self.output_var = tk.StringVar(value=str(Path.home() / "Downloads" / "AquaLink GIFs"))
        self.name_var = tk.StringVar(value="Meu GIF")
        self.count_var, self.summary_var = tk.StringVar(value="Nenhuma foto na sequência"), tk.StringVar()
        self.status_var, self.progress_var = tk.StringVar(value="Pronto para criar"), tk.DoubleVar(value=0)
        self._build()
        self.delay_var.trace_add("write", lambda *_: self._summary())
        self.ping_var.trace_add("write", lambda *_: self._summary())
        self._summary()
        self._poll_id = self.after(100, self._poll_events)
        threading.Thread(target=self._thumbnail_worker, daemon=True, name="AquaLinkGIFThumbnails").start()
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _label(self, parent, text="", **kwargs):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=self.colors["navy"], font=(UI_FONT, 10), **kwargs)

    def _button(self, parent, text, command, primary=False):
        c = self.colors
        return tk.Button(parent, text=text, command=command, font=(UI_FONT_STRONG, 10),
                         bg=c["primary"] if primary else c["sky_light"], fg=c["on_accent"] if primary else c["navy"],
                         activebackground=c["primary_hover"] if primary else c["panel_alt"],
                         activeforeground=c["on_accent"] if primary else c["navy"], relief="flat", bd=0,
                         padx=12, pady=7, cursor="hand2", disabledforeground=c["disabled"])

    def _build(self):
        c = self.colors
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        hero = tk.Frame(self, bg=c["bg"])
        hero.grid(row=0, column=0, sticky="ew", padx=20, pady=(10, 9))
        title = self._label(hero, "Suas fotos. Um GIF.")
        title.configure(font=(UI_FONT_STRONG, 21))
        title.pack(anchor="w")
        self._label(hero, "Escolha a sequência, ajuste o ritmo e dê movimento às imagens.").pack(anchor="w", pady=(3, 0))
        body = tk.Frame(self, bg=c["bg"])
        body.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 16))
        body.columnconfigure(0, weight=3, minsize=430)
        body.columnconfigure(1, weight=2, minsize=365)
        body.rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=c["white"], highlightthickness=1, highlightbackground=c["line"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)
        bar = tk.Frame(left, bg=c["white"])
        bar.grid(row=0, column=0, sticky="ew", padx=14, pady=12)
        self._label(bar, "01   Sequência de fotos").pack(side="left")
        add = self._button(bar, "+  Escolher fotos", self._choose_files)
        add.pack(side="right")
        self._locked.append(add)
        hint = self._label(left, "A ordem dos cliques vira a ordem do GIF.\nArraste as linhas ou use ↑ / ↓ para ajustar a sequência.", justify="left")
        hint.configure(fg=c["muted"], font=(UI_FONT, 9))
        hint.grid(row=1, column=0, sticky="w", padx=14, pady=(0, 10))
        queue_frame = tk.Frame(left, bg=c["panel"])
        queue_frame.grid(row=2, column=0, sticky="nsew", padx=14)
        queue_frame.columnconfigure(0, weight=1)
        queue_frame.rowconfigure(0, weight=1)
        self.configure_styles()
        self.files_tree = ttk.Treeview(queue_frame, columns=("order", "name"), show="tree headings", selectmode="extended", style="AquaGif.Treeview", height=5)
        self.files_tree.heading("#0", text="FOTO")
        self.files_tree.heading("order", text="#")
        self.files_tree.heading("name", text="SEQUÊNCIA", anchor="w")
        self.files_tree.column("#0", width=84, stretch=False)
        self.files_tree.column("order", width=38, stretch=False, anchor="center")
        self.files_tree.column("name", width=220, minwidth=140)
        self.files_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(queue_frame, command=self.files_tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.files_tree.configure(yscrollcommand=scroll.set)
        self.files_tree.bind("<ButtonPress-1>", self._drag_start, add="+")
        self.files_tree.bind("<ButtonRelease-1>", self._drag_end, add="+")
        self.files_tree.bind("<Delete>", lambda _: self._remove())
        actions = tk.Frame(left, bg=c["white"])
        actions.grid(row=3, column=0, sticky="ew", padx=14, pady=9)
        for text, command in (("↑", lambda: self._move(-1)), ("↓", lambda: self._move(1)), ("Nome 1, 2, 10", self._sort), ("Remover", self._remove), ("Limpar", self._clear)):
            button = self._button(actions, text, command)
            button.pack(side="left", padx=(0, 5))
            self._locked.append(button)
        self._label(left, textvariable=self.count_var).grid(row=4, column=0, sticky="w", padx=14, pady=(0, 8))
        note = self._label(left, "JPG · PNG · WebP · BMP · TIFF · GIF\nArquivos animados contribuem com a primeira imagem.", justify="left")
        note.configure(fg=c["muted"], font=(UI_FONT, 9))
        note.grid(row=5, column=0, sticky="w", padx=14, pady=(0, 10))
        self.activity = tk.Text(left, height=3, state="disabled", wrap="word", font=(UI_FONT, 9),
                                bg=c["panel"], fg=c["muted"], bd=0, padx=14, pady=9)
        self.activity.grid(row=6, column=0, sticky="ew")
        right_outer = tk.Frame(body, bg=c["white"], highlightthickness=1, highlightbackground=c["line"])
        right_outer.grid(row=0, column=1, sticky="nsew")
        right_outer.columnconfigure(0, weight=1)
        right_outer.rowconfigure(0, weight=1)
        settings_view = tk.Frame(right_outer, bg=c["white"])
        settings_view.grid(row=0, column=0, sticky="nsew")
        settings_view.columnconfigure(0, weight=1)
        settings_view.rowconfigure(0, weight=1)
        settings_canvas = tk.Canvas(settings_view, bg=c["white"], bd=0, highlightthickness=0,
                                    width=300, height=320)
        settings_canvas.grid(row=0, column=0, sticky="nsew")
        settings_scroll = ttk.Scrollbar(settings_view, command=settings_canvas.yview)
        settings_scroll.grid(row=0, column=1, sticky="ns")
        settings_canvas.configure(yscrollcommand=settings_scroll.set)
        right = tk.Frame(settings_canvas, bg=c["white"])
        settings_window = settings_canvas.create_window((0, 0), window=right, anchor="nw")
        right.bind("<Configure>", lambda _event: settings_canvas.configure(scrollregion=settings_canvas.bbox("all")))
        settings_canvas.bind("<Configure>", lambda event: settings_canvas.itemconfigure(settings_window, width=event.width))
        # Keep wheel handling local to the settings; never install global bindings.
        def scroll_settings(event):
            settings_canvas.yview_scroll(wheel_direction(event), "units")
            return "break"
        bind_mouse_wheel(settings_canvas, scroll_settings)
        right.columnconfigure(0, weight=1)
        self._label(right, "02   Ajustes do GIF").grid(row=0, column=0, sticky="w", padx=18, pady=(14, 10))
        timing = tk.Frame(right, bg=c["white"])
        timing.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 5))
        self._label(timing, "Tempo por foto (ms)").pack(side="left")
        self.delay_spin = tk.Spinbox(timing, from_=20, to=10000, increment=10, textvariable=self.delay_var,
                                     width=8, bg=c["panel"], fg=c["navy"], font=(UI_FONT, 10))
        self.delay_spin.pack(side="right")
        self._locked.append(self.delay_spin)
        timing_hint = self._label(right, "Menor = mais rápido · maior = mais lento")
        timing_hint.configure(fg=c["muted"], font=(UI_FONT, 9))
        timing_hint.grid(row=2, column=0, sticky="w", padx=18, pady=(0, 8))
        options = tk.Frame(right, bg=c["white"])
        options.grid(row=3, column=0, sticky="ew", padx=18)
        options.columnconfigure((0, 1), weight=1)
        for row, (label, variable, values) in enumerate((("Maior lado (px)", self.size_var, ("320", "480", "640", "800", "1024", "1280", "1920")),
                                                       ("Enquadramento", self.fit_var, ("Mostrar foto inteira", "Preencher e recortar")),
                                                       ("Cores", self.colors_var, ("256", "128", "64")),
                                                       ("Fundo", self.background_var, ("Branco", "Preto")))):
            self._label(options, label).grid(row=row, column=0, sticky="w", pady=4)
            combo = ttk.Combobox(options, textvariable=variable, values=values, state="readonly", width=21, style="Aqua.TCombobox")
            combo.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
            self._combos.append(combo)
        toggles = tk.Frame(right, bg=c["white"])
        toggles.grid(row=4, column=0, sticky="ew", padx=15, pady=(7, 4))
        for text, variable in (("Repetir continuamente", self.loop_var), ("Ida e volta (1 → 2 → 3 → 2)", self.ping_var)):
            checkbox = tk.Checkbutton(toggles, text=text, variable=variable, bg=c["white"], fg=c["navy"],
                                      activebackground=c["white"], selectcolor=c["sky_light"], highlightthickness=0, font=(UI_FONT, 10), anchor="w")
            checkbox.pack(anchor="w")
            self._locked.append(checkbox)
        summary = self._label(right, textvariable=self.summary_var, anchor="w")
        summary.configure(fg=c["water_dark"], font=(UI_FONT, 9), wraplength=320)
        summary.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 8))
        names = tk.Frame(right, bg=c["white"])
        names.grid(row=6, column=0, sticky="ew", padx=18, pady=(0, 8))
        names.columnconfigure(0, weight=1)
        self._label(names, "Nome do GIF").grid(row=0, column=0, sticky="w")
        entry = tk.Entry(names, textvariable=self.name_var, bg=c["panel"], fg=c["navy"], relief="solid", bd=1, font=(UI_FONT, 10))
        entry.grid(row=1, column=0, sticky="ew", ipady=5, pady=(4, 6))
        self._locked.append(entry)
        output = tk.Frame(names, bg=c["white"])
        output.grid(row=2, column=0, sticky="ew")
        output.columnconfigure(0, weight=1)
        self._label(output, "Salvar em").grid(row=0, column=0, sticky="w")
        path_entry = tk.Entry(output, textvariable=self.output_var, state="readonly", readonlybackground=c["panel"], fg=c["navy"], font=(UI_FONT, 9), width=20)
        path_entry.grid(row=1, column=0, sticky="ew", ipady=5, pady=(4, 0))
        browse = self._button(output, "Alterar", self._choose_output)
        browse.grid(row=1, column=1, padx=(7, 0), pady=(4, 0))
        self._locked.append(browse)
        progress = tk.Frame(right_outer, bg=c["sky_light"], padx=12, pady=9)
        progress.grid(row=1, column=0, sticky="ew", padx=18, pady=(8, 9))
        self._label(progress, textvariable=self.status_var, anchor="w", wraplength=290).pack(fill="x")
        ttk.Progressbar(progress, variable=self.progress_var, maximum=100, style="AquaGif.Horizontal.TProgressbar").pack(fill="x", pady=(8, 0))
        run = tk.Frame(right_outer, bg=c["white"])
        run.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 9))
        run.columnconfigure(0, weight=1)
        self.start_button = self._button(run, "Criar GIF", self.start, primary=True)
        self.start_button.grid(row=0, column=0, sticky="ew")
        self.start_button.configure(state="disabled")
        self.stop_button = self._button(run, "Parar", self.stop)
        self.stop_button.grid(row=0, column=1, padx=(7, 0))
        self.stop_button.configure(state="disabled")
        self._button(right_outer, "Abrir pasta de saída  ↗", self._open_output).grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 12))
        self._settings_canvas = settings_canvas
        # Child controls may receive wheel events directly, so bind them locally.
        def bind_settings_wheel(widget):
            bind_mouse_wheel(widget, scroll_settings)
            for child in widget.winfo_children():
                bind_settings_wheel(child)
        bind_settings_wheel(right)

    def configure_styles(self):
        c, style = self.colors, ttk.Style(self)
        for name, height in (("AquaGif.Treeview", 60), ("AquaGifPicker.Treeview", 30)):
            style.configure(name, background=c["panel"], fieldbackground=c["panel"], foreground=c["navy"], rowheight=height, font=(UI_FONT, 10), borderwidth=0)
            style.configure(name + ".Heading", background=c["panel_alt"], foreground=c["muted"], font=(UI_FONT_STRONG, 9), relief="flat")
            style.map(name, background=[("selected", c["tree_selection"])], foreground=[("selected", c["navy"])])
        style.configure("AquaGif.Horizontal.TProgressbar", troughcolor=c["panel_alt"], background=c["lime"], bordercolor=c["panel_alt"], thickness=9)

    def apply_theme(self, colors=None):
        if colors is not None:
            self.colors = colors
        self.configure_styles()

    def _choose_files(self):
        if self.is_running:
            return
        if self._picker is not None and self._picker.winfo_exists():
            self._picker.lift()
            return
        self._picker = OrderedImagePicker(self.winfo_toplevel(), self.colors, self._accept_photos, self._last_folder)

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
                self._log(f"Limite de {MAX_IMAGES} fotos atingido.")
                break
            known.add(key)
            self._next_id += 1
            iid = str(self._next_id)
            self._items[iid] = path
            self.files_tree.insert("", "end", iid=iid, values=("", path.name))
            self._thumb_jobs.put((iid, path))
        self._refresh()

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

    def _refresh(self):
        order = self.files_tree.get_children()
        for number, iid in enumerate(order, 1):
            self.files_tree.set(iid, "order", number)
        self.count_var.set(f"{len(order)} foto(s) na sequência" if order else "Nenhuma foto na sequência")
        self.start_button.configure(state="normal" if order and not self.is_running else "disabled")
        self._summary()

    def _summary(self):
        try:
            delay = effective_delay(self.delay_var.get())
            frames = len(frame_order(len(self._items), self.ping_var.get()))
            self.summary_var.set(f"{frames} quadro(s) · {frames * delay / 1000:.2f} s por ciclo · {delay} ms/foto\nO formato acompanha a primeira foto; sem ampliar a resolução.")
        except Exception:
            self.summary_var.set("Tempo por foto: de 20 a 10.000 ms, em passos de 10 ms.")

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
        self._refresh()

    def _sort(self):
        if not self.is_running:
            for index, iid in enumerate(sorted(self._items, key=lambda item: natural_key(self._items[item].name))):
                self.files_tree.move(iid, "", index)
            self._refresh()

    def _remove(self):
        if not self.is_running:
            for iid in self.files_tree.selection():
                self._items.pop(iid, None)
                self._photos.pop(iid, None)
                self.files_tree.delete(iid)
            self._refresh()

    def _clear(self):
        if not self.is_running:
            self.files_tree.delete(*self.files_tree.get_children())
            self._items.clear()
            self._photos.clear()
            self._refresh()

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
            self._refresh()

    def _choose_output(self):
        folder = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Salvar os GIFs em…")
        if folder:
            self.output_var.set(folder)

    def _open_output(self):
        try:
            directory = Path(self.output_var.get())
            directory.mkdir(parents=True, exist_ok=True)
            open_folder(str(directory))
        except OSError as exc:
            messagebox.showerror("Pasta de saída", str(exc), parent=self.winfo_toplevel())

    def _set_busy(self, busy):
        self.is_running = busy
        for widget in self._locked:
            widget.configure(state="disabled" if busy else "normal")
        for combo in self._combos:
            combo.configure(state="disabled" if busy else "readonly")
        self.stop_button.configure(state="normal" if busy else "disabled")
        self._refresh()
        if self.on_busy:
            self.on_busy(busy)

    def start(self):
        if self.is_running or not self._items:
            return
        try:
            settings = GifSettings(delay_ms=effective_delay(self.delay_var.get()), max_size=int(self.size_var.get()),
                                   fit="contain" if self.fit_var.get() == "Mostrar foto inteira" else "crop",
                                   loop=self.loop_var.get(), ping_pong=self.ping_var.get(), colors=int(self.colors_var.get()),
                                   background="white" if self.background_var.get() == "Branco" else "black")
        except Exception as exc:
            messagebox.showerror("Ajustes do GIF", str(exc), parent=self.winfo_toplevel())
            return
        self.delay_var.set(str(settings.delay_ms))
        photos = [self._items[iid] for iid in self.files_tree.get_children()]
        output, name = self.output_var.get(), self.name_var.get()
        self._cancel.clear()
        self.progress_var.set(0)
        self.status_var.set("Preparando as fotos…")
        self._set_busy(True)
        def run():
            try:
                result = create_gif(self.ffmpeg_path, self.ffprobe_path, photos, output, settings, self._cancel,
                                    lambda p: self._events.put(("progress", p)), lambda line: self._events.put(("log", line)), name)
            except CancelledError:
                self._events.put(("finished", "Cancelado. As fotos originais foram preservadas."))
            except Exception as exc:
                self._events.put(("finished", "Não foi possível criar o GIF."))
                self._events.put(("log", str(exc)))
            else:
                self._events.put(("finished", f"Pronto! {result.name}"))
        threading.Thread(target=run, daemon=True, name="AquaLinkGIFCreator").start()

    def stop(self):
        if self.is_running:
            self._cancel.set()
            self.stop_button.configure(state="disabled")
            self.status_var.set("Parando a criação do GIF…")

    def shutdown(self):
        self.stop()
        return not self.is_running

    def _log(self, text):
        self.activity.configure(state="normal")
        self.activity.insert("end", str(text).strip() + "\n")
        if int(self.activity.index("end-1c").split(".")[0]) > 200:
            self.activity.delete("1.0", "51.0")
        self.activity.see("end")
        self.activity.configure(state="disabled")

    def _poll_events(self):
        for _ in range(100):
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "thumbnail":
                _, iid, image = event
                if iid in self._items:
                    self._photos[iid] = ImageTk.PhotoImage(image, master=self)
                    self.files_tree.item(iid, image=self._photos[iid])
                image.close()
            elif event[0] == "progress":
                self.progress_var.set(event[1])
                self.status_var.set(f"Criando o GIF… {event[1]:.0f}%")
            elif event[0] == "log":
                self._log(event[1])
            elif event[0] == "finished":
                self.status_var.set(event[1])
                self._log(event[1])
                self._set_busy(False)
        self._poll_id = self.after(100, self._poll_events)

    def _on_destroy(self, event):
        if event.widget is self:
            self._cancel.set()
            self._closed.set()
            if self._poll_id is not None:
                try:
                    self.after_cancel(self._poll_id)
                except tk.TclError:
                    pass
                self._poll_id = None
