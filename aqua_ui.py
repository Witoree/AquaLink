"""The AquaLink look: one set of controls shared by every tab.

Gloss is kept for the header, tabs, buttons and progress. Everything else is
flat. Images are redrawn in place when the theme changes, so widgets never
need to know which theme is active.
"""
import math
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk

from platform_support import UI_FONT, UI_FONT_STRONG, open_folder

BODY, SMALL = (UI_FONT, 10), (UI_FONT, 9)
STRONG, TITLE = (UI_FONT_STRONG, 10), (UI_FONT_STRONG, 12)
BRAND = (UI_FONT_STRONG, 24)
GAP, PAD = 8, 14
SMOOTH = 4  # Shapes are drawn larger and reduced, which smooths their edges.


def plural(count, one, many):
    return f"{count} {one if count == 1 else many}"


def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _gradient(size, stops):
    """Vertical gradient; stops are (position, color) pairs from 0 to 1."""
    width, height = size
    column = Image.new("RGB", (1, height))
    for y in range(height):
        at = y / max(1, height - 1)
        (p0, c0), (p1, c1) = next(((a, b) for a, b in zip(stops, stops[1:]) if at <= b[0]), stops[-2:])
        t = (at - p0) / (p1 - p0) if p1 > p0 else 1
        column.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(_rgb(c0), _rgb(c1))))
    return column.resize(size)


def _plate(size, radius, stops, edge, edge_width=1, square_bottom=False):
    """A rounded plate with a gradient and an outline, over transparency."""
    width, height = size
    big = (width * SMOOTH, height * SMOOTH)
    extra = radius * SMOOTH * 2 if square_bottom else 0
    def mask(inset):
        image = Image.new("L", big)
        i = round(inset * SMOOTH)
        ImageDraw.Draw(image).rounded_rectangle((i, i, big[0] - 1 - i, big[1] - 1 - i + extra),
                                                max(0, radius * SMOOTH - i), fill=255)
        return image.resize(size, Image.Resampling.LANCZOS)
    plate = Image.new("RGBA", size, _rgb(edge) + (255,))
    plate.paste(_gradient(size, stops), (0, 0), mask(edge_width))
    plate.putalpha(mask(0))
    return plate


class AutoScrollbar(ttk.Scrollbar):
    """Visible only while there is something to scroll."""

    def set(self, first, last):
        if float(first) <= 0 and float(last) >= 1:
            self.grid_remove()
        else:
            self.grid()
        super().set(first, last)


class Kit:
    def __init__(self, root, colors):
        self.root, self.colors = root, colors
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self._roles, self._photos = {}, {}
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        line = tkfont.Font(root=root, font=STRONG).metrics("linespace")
        self.control = line + self.px(13)
        self.tab = tkfont.Font(root=root, font=TITLE).metrics("linespace") + self.px(15)
        self._draw()
        self._create_elements()
        self.restyle()

    def px(self, value):
        return round(value * self.scale)

    # Colors ---------------------------------------------------------------

    def paint(self, widget, **roles):
        """Give a Tk widget colors by role, remembered for theme changes."""
        self._roles.setdefault(widget, {}).update(roles)
        widget.configure(**{option: self.colors[role] for option, role in roles.items()})
        return widget

    def restyle(self):
        for widget, roles in list(self._roles.items()):
            try:
                widget.configure(**{option: self.colors[role] for option, role in roles.items()})
            except tk.TclError:
                del self._roles[widget]  # Closed dialog.
        self._draw()
        self._configure_styles()

    # Images ---------------------------------------------------------------

    def _photo(self, name, image):
        if name in self._photos:
            self._photos[name].paste(image)
        else:
            self._photos[name] = ImageTk.PhotoImage(image, master=self.root)

    def _draw(self):
        c, px = self.colors, self.px
        size, radius = (px(40), self.control), px(5)
        half = [(0, "glass_top"), (.48, "glass"), (.52, "glass_low"), (1, "glass_glow")]
        primary = [(0, "primary_glow"), (.24, "primary_light"), (.48, "primary"), (.52, "primary_deep"), (.78, "primary"), (1, "primary_glow")]
        def stops(items):
            return [(at, c[role]) for at, role in items]
        def button(name, items, edge, width=1):
            self._photo(name, _plate(size, radius, stops(items), c[edge], width))
        flat = lambda role: [(0, role), (1, role)]
        button("plain", half, "glass_edge")
        button("plain-active", [(0, "glass_top"), (.48, "glass_glow"), (.52, "selection"), (1, "glass_glow")], "accent")
        button("plain-pressed", flat("selection"), "accent")
        button("plain-focus", half, "accent", 2)
        button("plain-disabled", flat("panel"), "line")
        button("primary", primary, "primary_edge")
        button("primary-active", [(0, "primary_glow"), (.24, "primary_light"), (.48, "primary_light"), (.52, "primary"), (.78, "primary_light"), (1, "primary_glow")], "primary_edge")
        button("primary-pressed", flat("primary_deep"), "primary_edge")
        button("primary-focus", primary, "text", 2)
        button("primary-disabled", flat("heading"), "line")
        def tab(name, items, edge, width=1):
            self._photo(name, _plate((px(40), self.tab), px(6), stops(items), c[edge], width, True))
        tab("tab", half, "line")
        tab("tab-active", [(0, "glass_top"), (.5, "glass_glow"), (1, "selection")], "glass_edge")
        tab("tab-selected", [(0, "glass_top"), (.45, "panel"), (1, "panel")], "glass_edge")
        tab("tab-focus", [(0, "glass_top"), (.45, "panel"), (1, "panel")], "accent", 2)
        for round_mark in (False, True):
            for state in ("off", "on", "focus-off", "focus-on", "disabled-off", "disabled-on"):
                self._photo(("radio-" if round_mark else "check-") + state, self._mark(round_mark, state))
        bar = (px(24), px(14))
        self._photo("trough", _plate(bar, px(4), stops([(0, "heading"), (.4, "field"), (1, "field")]), c["line"]))
        self._photo("bar", _plate(bar, px(4), stops([(0, "leaf_light"), (.46, "leaf"), (.54, "leaf_deep"), (1, "leaf_light")]),
                                  c["leaf_deep"]))

    def _mark(self, round_mark, state):
        c, side = self.colors, self.px(16)
        on, disabled = state.endswith("on"), state.startswith("disabled")
        edge = "line" if disabled else "accent" if "focus" in state else "glass_edge"
        top, low = ("panel", "panel") if disabled else ("heading", "field")
        box = _plate((side, side), side // 2 if round_mark else self.px(3), [(0, c[top]), (1, c[low])],
                     c[edge], 2 if "focus" in state else 1)
        if on:
            big = Image.new("L", (side * SMOOTH, side * SMOOTH))
            u = side * SMOOTH / 16
            draw = ImageDraw.Draw(big)
            if round_mark:
                draw.ellipse((4.5 * u, 4.5 * u, 11.5 * u, 11.5 * u), fill=255)
            else:
                draw.line([(4 * u, 8.3 * u), (7 * u, 11.2 * u), (12.2 * u, 4.9 * u)], fill=255, width=round(2.3 * u), joint="curve")
            box.paste(Image.new("RGBA", box.size, _rgb(c["disabled" if disabled else "accent"]) + (255,)),
                      (0, 0), big.resize(box.size, Image.Resampling.LANCZOS))
        padded = Image.new("RGBA", (side + self.px(7), side + self.px(4)))
        padded.paste(box, (0, self.px(2)))
        return padded

    def _create_elements(self):
        photo, px = self._photos, self.px
        def element(name, base, states, border, **options):
            self.style.element_create(name, "image", photo[base],
                                      *[(*state.split(), photo[image]) for state, image in states],
                                      border=border, padding=0, sticky="nsew", **options)
        half = self.control // 2 - 1
        for kind in ("plain", "primary"):
            element(f"Aqua.{kind}", kind, (("disabled", f"{kind}-disabled"), ("pressed", f"{kind}-pressed"),
                                          ("focus", f"{kind}-focus"), ("active", f"{kind}-active")),
                    (px(8), half, px(8), half))
        element("Aqua.tab", "tab", (("selected focus", "tab-focus"), ("selected", "tab-selected"), ("active", "tab-active")),
                (px(9), self.tab // 2 - 1, px(9), self.tab // 2 - 1))
        for mark in ("check", "radio"):
            self.style.element_create(f"Aqua.{mark}", "image", photo[f"{mark}-off"],
                                      ("disabled", "selected", photo[f"{mark}-disabled-on"]),
                                      ("disabled", photo[f"{mark}-disabled-off"]),
                                      ("focus", "selected", photo[f"{mark}-focus-on"]),
                                      ("focus", photo[f"{mark}-focus-off"]),
                                      ("selected", photo[f"{mark}-on"]), sticky="")
        element("Aqua.trough", "trough", (), (px(6), px(6)))
        element("Aqua.bar", "bar", (), (px(6), px(6)), width=0)
        layout = self.style.layout
        for kind, name in (("plain", "Aqua.TButton"), ("plain", "Danger.Aqua.TButton"), ("primary", "Primary.Aqua.TButton")):
            layout(name, [(f"Aqua.{kind}", {"sticky": "nsew", "children": [("Button.padding", {
                "sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        layout("Aqua.TNotebook.Tab", [("Aqua.tab", {"sticky": "nsew", "children": [("Notebook.padding", {
            "expand": True, "sticky": "nsew", "children": [("Notebook.label", {"expand": True, "sticky": ""})]})]})])
        for mark, widget in (("check", "TCheckbutton"), ("radio", "TRadiobutton")):
            layout(f"Aqua.{widget}", [(f"Aqua.{mark}", {"side": "left", "sticky": ""}),
                                      (f"{widget[1:]}.label", {"side": "left", "sticky": "nsew"})])
        # An image cannot shrink to nothing, so an empty bar has no fill at all.
        layout("Empty.Aqua.Horizontal.TProgressbar", [("Aqua.trough", {"sticky": "nsew"})])
        layout("Aqua.Horizontal.TProgressbar", [("Aqua.trough", {"sticky": "nsew", "children": [
            ("Aqua.bar", {"side": "left", "sticky": "ns"})]})])

    def _configure_styles(self):
        c, px, style = self.colors, self.px, self.style
        for name, fg in (("Aqua.TButton", "text"), ("Danger.Aqua.TButton", "danger"), ("Primary.Aqua.TButton", "on_primary")):
            style.configure(name, background=c["panel"], foreground=c[fg], font=STRONG, anchor="center",
                            padding=(px(13), 0), borderwidth=0)
            style.map(name, foreground=[("disabled", c["disabled"])], background=[])
        style.configure("Aqua.TNotebook", background=c["bg"], borderwidth=0, bordercolor=c["bg"],
                        lightcolor=c["bg"], darkcolor=c["bg"], tabmargins=(px(16), px(10), px(16), 0))
        style.configure("Aqua.TNotebook.Tab", background=c["bg"], foreground=c["muted"], font=TITLE,
                        padding=(px(18), 0), borderwidth=0)
        style.map("Aqua.TNotebook.Tab", foreground=[("selected", c["accent"]), ("active", c["text"])],
                  background=[], padding=[], expand=[])
        field = dict(fieldbackground=c["field"], foreground=c["text"], insertcolor=c["accent"], bordercolor=c["line"],
                     lightcolor=c["field"], darkcolor=c["field"], selectbackground=c["selection"],
                     selectforeground=c["text"], padding=px(5), arrowcolor=c["accent"], background=c["heading"], arrowsize=px(13))
        for name in ("Aqua.TEntry", "Aqua.TCombobox", "Aqua.TSpinbox"):
            style.configure(name, **field)
            style.map(name, bordercolor=[("focus", c["accent"])], lightcolor=[("focus", c["accent"])], darkcolor=[("focus", c["accent"])],
                      fieldbackground=[("disabled", c["panel"]), ("readonly", c["field"])], background=[("active", c["selection"])],
                      foreground=[("disabled", c["disabled"])], arrowcolor=[("disabled", c["disabled"])],
                      selectbackground=[("readonly", c["field"])], selectforeground=[("disabled", c["disabled"]), ("readonly", c["text"])])
        for name in ("Aqua.TCheckbutton", "Aqua.TRadiobutton"):
            style.configure(name, background=c["panel"], foreground=c["text"], font=BODY)
            style.map(name, background=[("active", c["panel"])], foreground=[("disabled", c["disabled"])])
        style.configure("Aqua.Horizontal.TProgressbar", background=c["panel"])
        style.configure("Aqua.Horizontal.TScale", background=c["glass"], troughcolor=c["field"], bordercolor=c["glass_edge"],
                        lightcolor=c["glass_top"], darkcolor=c["glass_low"], sliderlength=px(22))
        style.map("Aqua.Horizontal.TScale", background=[("active", c["selection"])], bordercolor=[("focus", c["accent"])])
        for orient in ("Vertical", "Horizontal"):
            name = f"Aqua.{orient}.TScrollbar"
            style.configure(name, background=c["glass"], troughcolor=c["panel"], bordercolor=c["line"],
                            arrowcolor=c["accent"], lightcolor=c["glass_top"], darkcolor=c["glass_low"])
            style.map(name, background=[("active", c["selection"])])
        line = tkfont.Font(root=self.root, font=BODY).metrics("linespace")
        for name, height in (("Aqua.Treeview", line + px(11)), ("Photos.Aqua.Treeview", px(60))):
            style.configure(name, background=c["field"], fieldbackground=c["field"], foreground=c["text"], font=BODY,
                            rowheight=height, borderwidth=1, bordercolor=c["line"], lightcolor=c["field"], darkcolor=c["field"])
            style.map(name, background=[("selected", c["selection"])], foreground=[("selected", c["text"])],
                      bordercolor=[("focus", c["accent"])])
            style.configure(name + ".Heading", background=c["heading"], foreground=c["muted"], font=SMALL, relief="flat",
                            bordercolor=c["line"], lightcolor=c["heading"], darkcolor=c["heading"], padding=(px(6), px(4)))
            style.map(name + ".Heading", background=[("active", c["heading"])])
        for option, role in (("background", "field"), ("foreground", "text"), ("selectBackground", "selection"), ("selectForeground", "text")):
            self.root.option_add("*TCombobox*Listbox." + option, c[role])
        self.root.option_add("*TCombobox*Listbox.font", BODY)
        self._repaint(self.root)

    def _repaint(self, widget):
        """Popup lists and row tags copy colors once, so refresh them by hand."""
        c = self.colors
        if isinstance(widget, ttk.Treeview):
            widget.tag_configure("done", foreground=c["success"])
            widget.tag_configure("error", foreground=c["danger"])
            widget.tag_configure("chosen", background=c["selection"])
        elif isinstance(widget, ttk.Combobox):
            popup = widget.tk.call("ttk::combobox::PopdownWindow", str(widget))
            widget.tk.call(f"{popup}.f.l", "configure", "-background", c["field"], "-foreground", c["text"],
                           "-selectbackground", c["selection"], "-selectforeground", c["text"])
        for child in widget.winfo_children():
            self._repaint(child)

    # Controls -------------------------------------------------------------

    def frame(self, parent, bg="panel", **options):
        return self.paint(tk.Frame(parent, **options), bg=bg)

    def label(self, parent, text="", fg="text", font=BODY, bg="panel", **options):
        return self.paint(tk.Label(parent, text=text, font=font, anchor=options.pop("anchor", "w"), justify="left",
                                   bd=0, padx=0, pady=0, **options), bg=bg, fg=fg)

    def wrapped(self, parent, **options):
        """Label that wraps to whatever width it receives."""
        label = self.label(parent, width=1, **options)
        label.bind("<Configure>", lambda event: label.configure(wraplength=max(80, event.width)))
        return label

    def button(self, parent, text, command, kind=""):
        button = ttk.Button(parent, text=text, command=command, style=f"{kind}{'.' if kind else ''}Aqua.TButton", cursor="hand2")
        button.bind("<Return>", lambda _event: button.invoke())
        return button

    def entry(self, parent, variable, **options):
        return ttk.Entry(parent, textvariable=variable, style="Aqua.TEntry", font=BODY, **options)

    def combo(self, parent, variable, values, **options):
        combo = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly", style="Aqua.TCombobox",
                             font=BODY, **options)
        combo.bind("<<ComboboxSelected>>", lambda _event: combo.selection_clear(), add="+")
        return combo

    def check(self, parent, text, variable, command=None):
        return ttk.Checkbutton(parent, text=text, variable=variable, command=command or "", style="Aqua.TCheckbutton", cursor="hand2")

    def radio(self, parent, text, variable, value, command):
        return ttk.Radiobutton(parent, text=text, variable=variable, value=value, command=command,
                               style="Aqua.TRadiobutton", cursor="hand2")

    def page(self, notebook, title):
        """A tab: the task on the left, its options on the right, the action below."""
        page = self.frame(notebook, "bg", padx=self.px(16), pady=self.px(14))
        page.columnconfigure(0, weight=1)
        page.columnconfigure(1, minsize=self.px(340))
        page.rowconfigure(0, weight=1)
        notebook.add(page, text=title)
        return page

    def panel(self, parent, title):
        outer = self.frame(parent, highlightthickness=1, padx=self.px(PAD), pady=self.px(12))
        self.paint(outer, highlightbackground="line", highlightcolor="line")
        outer.columnconfigure(0, weight=1)
        head = self.frame(outer, height=self.control)
        head.grid(row=0, column=0, sticky="ew", pady=(0, self.px(GAP)))
        self.label(head, title, font=TITLE).pack(side="left")
        outer.head = head
        return outer

    def task_panel(self, page, title):
        panel = self.panel(page, title)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, self.px(12)))
        panel.rowconfigure(1, weight=1)
        return panel

    def options_panel(self, page, title):
        panel = self.panel(page, title)
        panel.grid(row=0, column=1, sticky="nsew")
        return panel

    def field(self, parent, row, text, control):
        """Label above its control, on a single column."""
        self.label(parent, text, "muted", SMALL).grid(row=row, column=0, sticky="w", pady=(0, self.px(3)))
        control.grid(row=row + 1, column=0, sticky="ew", pady=(0, self.px(10)))
        return control

    def table(self, parent, columns, empty, *, style="Aqua.Treeview", **options):
        """columns: (key, heading, width, stretch). Returns the tree; its holder is .holder."""
        holder = self.frame(parent)
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        tree = ttk.Treeview(holder, columns=[column[0] for column in columns], style=style, **options)
        for key, heading, width, stretch in columns:
            tree.heading(key, text=heading, anchor="w")
            tree.column(key, width=self.px(width), minwidth=self.px(min(width, 60)), stretch=stretch)
        tree.grid(row=0, column=0, sticky="nsew")
        bar = AutoScrollbar(holder, orient="vertical", command=tree.yview, style="Aqua.Vertical.TScrollbar")
        bar.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=bar.set)
        tree.holder, tree.empty = holder, self.label(tree, empty, "muted", bg="field")
        self._repaint(tree)
        self.show_empty(tree)
        return tree

    @staticmethod
    def show_empty(tree):
        if tree.get_children():
            tree.empty.place_forget()
        else:
            tree.empty.place(relx=.5, rely=.55, anchor="center")


class ActivityLog(tk.Frame):
    """Hidden until there is something to read."""

    def __init__(self, kit, parent, row):
        super().__init__(parent)
        kit.paint(self, bg="panel")
        self.columnconfigure(0, weight=1)
        self.grid(row=row, column=0, sticky="ew", pady=(kit.px(10), 0))
        kit.label(self, "Atividade", "muted", SMALL).grid(row=0, column=0, sticky="w", pady=(0, kit.px(3)))
        self.text = tk.Text(self, height=4, width=20, wrap="word", state="disabled", font=SMALL, bd=0, highlightthickness=1,
                            padx=kit.px(8), pady=kit.px(6), takefocus=False)
        kit.paint(self.text, bg="panel", fg="text", highlightbackground="line", highlightcolor="line", selectbackground="selection", selectforeground="text")
        self.text.grid(row=1, column=0, sticky="ew")
        bar = AutoScrollbar(self, orient="vertical", command=self.text.yview, style="Aqua.Vertical.TScrollbar")
        bar.grid(row=1, column=1, sticky="ns")
        self.text.configure(yscrollcommand=bar.set)
        self.grid_remove()

    def add(self, line):
        self.grid()
        self.text.configure(state="normal")
        self.text.insert("end", str(line).strip() + "\n")
        if int(self.text.index("end-1c").split(".")[0]) > 300:
            self.text.delete("1.0", "51.0")
        self.text.see("end")
        self.text.configure(state="disabled")


class ActionBar(tk.Frame):
    """Where to save, how it is going and the main action, equal in every tab."""

    def __init__(self, kit, page, folder, action, start, stop):
        super().__init__(page, highlightthickness=1, padx=kit.px(PAD), pady=kit.px(12))
        kit.paint(self, bg="panel", highlightbackground="line", highlightcolor="line")
        self.kit = kit
        self.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(kit.px(12), 0))
        self.columnconfigure(1, weight=1)
        self.folder_var, self.status_var = tk.StringVar(value=str(folder)), tk.StringVar()
        self.progress_var = tk.DoubleVar(value=0)
        gap = kit.px(GAP)
        kit.label(self, "Salvar em").grid(row=0, column=0, sticky="w", padx=(0, gap))
        self.entry = kit.entry(self, self.folder_var)
        self.entry.grid(row=0, column=1, sticky="ew")
        self.browse = kit.button(self, "Alterar…", self._choose)
        self.browse.grid(row=0, column=2, sticky="ew", padx=(gap, 0))
        kit.button(self, "Abrir pasta", self._open).grid(row=0, column=3, sticky="ew", padx=(gap, 0))
        self.status = kit.label(self, textvariable=self.status_var)
        self.status.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(kit.px(10), kit.px(4)))
        self.progress = ttk.Progressbar(self, variable=self.progress_var, maximum=100, style="Empty.Aqua.Horizontal.TProgressbar")
        self.progress_var.trace_add("write", self._show_fill)
        self.progress.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.stop_button = kit.button(self, "Parar", stop, "Danger")
        self.stop_button.grid(row=1, column=2, rowspan=2, sticky="sew", padx=(gap, 0))
        self.start_button = kit.button(self, action, start, "Primary")
        self.start_button.configure(width=20)
        self.start_button.grid(row=1, column=3, rowspan=2, sticky="sew", padx=(gap, 0))
        self.set_busy(False, False)

    def _show_fill(self, *_):
        empty = self.progress_var.get() < 1
        self.progress.configure(style=("Empty." if empty else "") + "Aqua.Horizontal.TProgressbar")

    def say(self, text, tone="text"):
        self.status_var.set(text)
        self.kit.paint(self.status, fg=tone)

    def set_busy(self, busy, ready):
        """ready: whether the main action has something to work on."""
        self.start_button.configure(state="normal" if ready and not busy else "disabled")
        self.stop_button.configure(state="normal" if busy else "disabled")
        for control in (self.entry, self.browse):
            control.configure(state="disabled" if busy else "normal")

    def folder(self):
        """The typed folder, or None after telling the user it is missing."""
        text = self.folder_var.get().strip()
        if text:
            return str(Path(text).expanduser())
        messagebox.showwarning("Salvar em", "Escolha a pasta onde salvar.", parent=self.winfo_toplevel())
        self.entry.focus_set()
        return None

    def _choose(self):
        folder = filedialog.askdirectory(parent=self.winfo_toplevel(), title="Salvar em",
                                         initialdir=self.folder_var.get(), mustexist=False)
        if folder:
            self.folder_var.set(folder)

    def _open(self):
        folder = self.folder()
        if folder is None:
            return
        try:
            os.makedirs(folder, exist_ok=True)
            open_folder(folder)
        except OSError as error:
            messagebox.showerror("Abrir pasta", f"Não foi possível abrir a pasta.\n\n{error}", parent=self.winfo_toplevel())


class Header(tk.Canvas):
    """Sky, hill and water from AquaLink 4, redrawn with smooth edges."""

    def __init__(self, kit, parent, icon):
        self.kit, self.height = kit, kit.px(78)
        super().__init__(parent, height=self.height, highlightthickness=0, bd=0)
        self.icon, self.status, self.tone = icon, "", "success"
        self.scene = self.pill = None
        self.bind("<Configure>", lambda _event: self._place())

    def redraw(self):
        self.scene = ImageTk.PhotoImage(self._scene(), master=self)
        self._place()

    def say(self, text, tone):
        if (text, tone) != (self.status, self.tone):
            self.status, self.tone = text, tone
            self._place()

    def _scene(self):
        c = self.kit.colors
        scale, width, height = 2, max(1280, self.winfo_screenwidth()), self.height
        big = (width * scale, height * scale)
        unit = scale * self.kit.scale
        scene = _gradient(big, [(0, c["sky_top"]), (1, c["sky_low"])])
        def land(curve, top, low, alpha):
            """Fill below a curve. x counts from the right edge, y from the bottom."""
            mask = Image.new("L", big)
            points = [(x, big[1] - curve((big[0] - x) / unit) * unit) for x in range(0, big[0] + 8, 8)]
            ImageDraw.Draw(mask).polygon(points + [(big[0], big[1]), (0, big[1])], fill=alpha)
            scene.paste(_gradient(big, [(0, top), (.35, top), (1, low)]), (0, 0), mask)
            return points
        land(lambda x: 58 * math.exp(-((x - 60) / 230) ** 2), c["hill"], c["hill_low"], 255)
        land(lambda x: 40 * math.exp(-((x - 430) / 210) ** 2), c["hill"], c["hill_low"], 190)
        land(lambda x: 17 + 8 * math.sin(x / 120 + .4), c["wave"], c["wave_low"], 150)
        crest = land(lambda x: 11 + 6 * math.sin(x / 165 + 2.2), c["wave"], c["wave_low"], 235)
        light = Image.new("L", big)
        draw = ImageDraw.Draw(light)
        draw.line(crest, fill=190, width=round(1.4 * unit), joint="curve")
        for x, y, r in ((560, 30, 13), (610, 52, 6), (655, 24, 8), (505, 56, 5), (725, 46, 11)):
            cx, cy = big[0] - x * unit, y * unit
            r *= unit
            ball = (cx - r, cy - r, cx + r, cy + r)
            draw.ellipse(ball, fill=46, outline=170, width=max(1, round(unit)))
            draw.ellipse((cx - r * .55, cy - r * .7, cx + r * .1, cy - r * .2), fill=210)
        # A soft sheet of light over the upper half.
        sheet = Image.new("L", big)
        ImageDraw.Draw(sheet).ellipse((-big[0] * .2, -big[1] * 1.5, big[0] * 1.2, big[1] * .5), fill=46)
        light = ImageChops.lighter(light, sheet.filter(ImageFilter.GaussianBlur(unit)))
        scene.paste(Image.new("RGB", big, _rgb(c["glow"])), (0, 0), light)
        return scene.resize((width, height), Image.Resampling.LANCZOS)

    def _place(self):
        if self.scene is None:
            return
        c, px, width, middle = self.kit.colors, self.kit.px, self.winfo_width(), self.height // 2 - self.kit.px(5)
        self.delete("all")
        self.create_image(width, 0, image=self.scene, anchor="ne")
        self.create_image(px(50), middle + px(2), image=self.icon)
        self.create_text(px(90), middle, text="AquaLink", anchor="w", fill=c["text"], font=BRAND)
        if not self.status:
            return
        # The status sits on its own plate: text must not depend on the scenery.
        text = tkfont.Font(root=self, font=STRONG).measure(self.status)
        size = (text + px(42), px(32))
        plate = _plate(size, px(16), [(0, c["glass_top"]), (.5, c["panel"]), (1, c["glass_glow"])], c["glass_edge"])
        self.pill = ImageTk.PhotoImage(plate, master=self)
        left = width - px(16) - size[0]
        self.create_image(left, middle, image=self.pill, anchor="w")
        dot = px(4)
        self.create_oval(left + px(18) - dot, middle - dot, left + px(18) + dot, middle + dot, fill=c[self.tone], outline="")
        self.create_text(left + px(29), middle, text=self.status, anchor="w", fill=c["text"], font=STRONG)
