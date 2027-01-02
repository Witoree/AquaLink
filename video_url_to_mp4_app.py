import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlparse

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from compression_panel import CompressionPanel
from converter_panel import ConverterPanel
from gif_panel import GifPanel
from aqua_theme import LIGHT, DARK, WidgetPalette, load_theme, save_theme
from download_errors import friendly_error as describe_download_error
from engine_support import detect_js_runtime, ensure_managed_engine, download_official_engine
from browser_media import browser_candidates, find_chromium
from browser_session import SESSION_OPTIONS, session_arguments
from reddit_support import allow_silent, find_public_video, is_reddit_url
from window_chrome import apply_window_chrome
from startup_support import start_startup_worker
from platform_support import (MONO_FONT, UI_FONT, UI_FONT_STRONG,
                              app_data_dir, find_tool, open_folder, process_group_options,
                              restore_child_environment, terminate_tree)

APP_STARTED_AT = time.perf_counter()


APP_NAME = "AquaLink"
APP_VERSION = "7.2.0"
APP_TITLE = f"{APP_NAME} {APP_VERSION} — baixar, converter e comprimir"

VIDEO_MODE = "Vídeo + áudio (MP4)"
VIDEO_ONLY_MODE = "Somente vídeo (sem áudio)"
AUDIO_MODE = "Somente áudio"
VIDEO_QUALITY_OPTIONS = ("Melhor qualidade", "Até 1080p", "Até 720p", "Arquivo menor")
AUDIO_QUALITY_OPTIONS = (
    "M4A (recomendado para Vegas)",
    "MP3 (qualidade máxima)",
    "WAV (sem compressão)",
)


COLORS = dict(LIGHT)


PLATFORMS = (
    ("YouTube", ("youtube.com", "youtu.be")),
    ("TikTok", ("tiktok.com",)),
    ("Instagram", ("instagram.com",)),
    ("X / Twitter", ("x.com", "twitter.com")),
    ("Reddit", ("reddit.com", "redd.it")),
    ("ZStream", ("zstream.page.gd",)),
)


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def bundled_path(name):
    if hasattr(sys, "_MEIPASS"):
        candidate = os.path.join(sys._MEIPASS, name)
        if os.path.exists(candidate):
            return candidate
    candidate = os.path.join(app_dir(), name)
    return candidate if os.path.exists(candidate) else name


def binary_name(name):
    return f"{name}.exe" if os.name == "nt" and not name.lower().endswith(".exe") else name


def tool_path(name):
    return find_tool(bundled_path(binary_name(name)), app_dir())


def managed_bin_dir():
    path = os.path.join(app_data_dir(), "bin")
    os.makedirs(path, exist_ok=True)
    return path


def platform_for(url):
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return "Outro site"
    for label, domains in PLATFORMS:
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return label
    return "Outro site"


def valid_public_url(url):
    try:
        parsed = urlparse(url)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname)
    except ValueError:
        return False


class DownloadFailure(RuntimeError):
    def __init__(self, detail, *, transfer_started, unsupported_page):
        super().__init__(detail)
        self.transfer_started = transfer_started
        self.unsupported_page = unsupported_page


def stop_browser_probe(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        terminate_tree(process)
    if process.poll() is None and os.name == "nt":
        process.terminate()


class HoverButton(tk.Button):
    def __init__(self, master, *, primary=False, danger=False, compact=False, **kwargs):
        if danger:
            bg, fg, active = COLORS["white"], COLORS["danger"], COLORS["danger_hover"]
        elif primary:
            bg, fg, active = COLORS["primary"], COLORS["on_accent"], COLORS["primary_hover"]
        else:
            bg, fg, active = COLORS["white"], COLORS["navy"], COLORS["sky_light"]
        super().__init__(
            master,
            bg=bg,
            fg=fg,
            activebackground=active,
            activeforeground=fg,
            disabledforeground=COLORS["disabled"],
            bd=0,
            relief="flat",
            highlightthickness=0,
            cursor="hand2",
            font=(UI_FONT_STRONG, 9 if compact else 10),
            padx=10 if compact else 16,
            pady=5 if compact else 9,
            **kwargs,
        )
        self.normal_bg = bg
        self.hover_bg = active
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

    def _enter(self, _event):
        if str(self["state"]) != "disabled":
            self.configure(bg=self.hover_bg)

    def _leave(self, _event):
        self.configure(bg=self.normal_bg)


class Section(tk.Frame):
    def __init__(self, master, number, title, subtitle="", **kwargs):
        super().__init__(
            master,
            bg=COLORS["panel"],
            highlightbackground=COLORS["line"],
            highlightthickness=1,
            bd=0,
            **kwargs,
        )
        head = tk.Frame(self, bg=COLORS["panel"], height=43)
        self.head = head
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(
            head,
            text=f"{number:02d}",
            bg=COLORS["panel"],
            fg=COLORS["water_dark"],
            font=(UI_FONT_STRONG, 8),
            width=5,
        ).pack(side="left", fill="y")
        tk.Label(
            head,
            text=title,
            bg=COLORS["panel"],
            fg=COLORS["navy"],
            font=(UI_FONT_STRONG, 11),
            padx=0,
        ).pack(side="left", fill="y")
        if subtitle:
            tk.Label(
                head,
                text=subtitle,
                bg=COLORS["panel"],
                fg=COLORS["muted"],
                font=(UI_FONT, 8),
                padx=14,
            ).pack(side="right", fill="y")
        self.body = tk.Frame(self, bg=COLORS["panel"], padx=16, pady=10)
        self.body.pack(fill="both", expand=True)


class DownloaderApp:
    def __init__(self, root, show_ui=True):
        self.started_at = time.perf_counter()
        self.show_ui = show_ui
        COLORS.update(LIGHT)
        self.theme_name = "light"
        self.root = root
        self.root.withdraw()
        self.root.title(APP_TITLE)
        app_icon = tk.PhotoImage(master=self.root, file=bundled_path("aqualink.png"))
        self.header_icon = app_icon.subsample(2, 2)
        try:
            self.root.iconbitmap(default=bundled_path("aqualink.ico"))
        except tk.TclError:
            self.root.iconphoto(True, app_icon)
        width = min(1200, self.root.winfo_screenwidth() - 60)
        height = min(840, self.root.winfo_screenheight() - 90)
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 2 - 20)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(1040, 760)
        self.root.configure(bg=COLORS["bg"])

        self.output_folder = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))
        self.media_mode = tk.StringVar(value=VIDEO_MODE)
        self.quality = tk.StringVar(value=VIDEO_QUALITY_OPTIONS[0])
        self.compatible_mp4 = tk.BooleanVar(value=True)
        self.embed_metadata = tk.BooleanVar(value=True)
        self.embed_thumbnail = tk.BooleanVar(value=False)
        self.current_process = None
        self.is_running = False
        self.ui_queue = queue.Queue()
        self.items_done = 0
        self.items_total = 0
        self.download_cancel = threading.Event()
        self.engine_updating = False
        self.closing = False
        self.session_choice = tk.StringVar(value="Sem sessão")
        self.cookie_file = None
        self.startup_pending = True
        self.startup_ready = False
        self.startup_cancel = threading.Event()
        self.startup_report = {"version": APP_VERSION}
        self.ytdlp_path = tool_path("yt-dlp")
        self.ffmpeg_path = tool_path("ffmpeg")
        self.ffprobe_path = tool_path("ffprobe")
        self.js_runtime = None

        self.configure_styles()
        self.build_ui()
        self.widget_palette = WidgetPalette(self.root)
        self.set_theme(load_theme(), persist=False)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.download_btn.configure(state="disabled")
        self.update_btn.configure(state="disabled")
        self.status_label.configure(text="Preparando ferramentas")
        self.engine_label.configure(text="Só um instante, já vamos começar")
        self.root.bind("<Map>", self._on_map, add="+")
        self.root.update_idletasks()
        apply_window_chrome(self.root, COLORS, self.theme_name == "dark")
        self.root.after(60, self.process_ui_queue)
        self.root.after_idle(self.show_window)

    def _on_map(self, event):
        if event.widget == self.root:
            self.root.after_idle(lambda: apply_window_chrome(self.root, COLORS, self.theme_name == "dark"))

    def show_window(self):
        if self.closing:
            return
        if self.show_ui:
            self.root.deiconify()
        self.root.update_idletasks()
        self.startup_report["window_seconds"] = round(time.perf_counter() - APP_STARTED_AT, 3)
        self.write_startup_report()
        self.startup_thread = start_startup_worker(
            self.ui_queue, self.ytdlp_path,
            os.path.join(app_data_dir(), "bin", binary_name("yt-dlp")),
            getattr(sys, "_MEIPASS", app_dir()), self.ffmpeg_path, self.ffprobe_path, self.startup_cancel,
        )

    def write_startup_report(self):
        if "--startup-report" not in sys.argv:
            return
        try:
            index = sys.argv.index("--startup-report")
            path = sys.argv[index + 1]
            with open(path, "w", encoding="utf-8") as output:
                json.dump(self.startup_report, output, ensure_ascii=False, indent=2)
        except (ValueError, IndexError, OSError):
            pass

    def finish_startup(self, result=None, error=None):
        if self.closing:
            return
        self.startup_pending = False
        self.startup_ready = result is not None and not result.missing
        if result is not None:
            self.ytdlp_path = result.ytdlp_path
            self.js_runtime = result.js_runtime
            self.engine_label.configure(text=f"AquaLink {APP_VERSION}  ·  Motor {result.engine_version or 'indisponível'}")
            if result.missing:
                self.log("Ferramentas não encontradas: " + ", ".join(result.missing))
            else:
                self.log(f"Tudo pronto. Motor {result.engine_version} + FFmpeg disponíveis.")
                if not self.js_runtime:
                    self.log("JavaScript externo não encontrado; alguns formatos do YouTube podem ficar indisponíveis.")
        else:
            self.log(f"Não foi possível preparar o motor: {error}")
        self.download_btn.configure(state="normal" if self.startup_ready else "disabled")
        self.update_btn.configure(state="normal")
        self.startup_report["ready_seconds"] = round(time.perf_counter() - APP_STARTED_AT, 3)
        self.startup_report["ready"] = self.startup_ready
        self.write_startup_report()
        self.refresh_status()

    def prepare_ytdlp(self):
        bundled = tool_path("yt-dlp")
        target = os.path.join(managed_bin_dir(), binary_name("yt-dlp"))
        try:
            return ensure_managed_engine(bundled, target)
        except (OSError, RuntimeError):
            return bundled

    def configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Aqua.TNotebook", background=COLORS["bg"], borderwidth=0, bordercolor=COLORS["bg"], lightcolor=COLORS["bg"], darkcolor=COLORS["bg"], tabmargins=[18, 8, 18, 0])
        style.configure("Aqua.TNotebook.Tab", background=COLORS["tab"], foreground=COLORS["muted"],
                        padding=[24, 10], font=(UI_FONT_STRONG, 11), borderwidth=0, bordercolor=COLORS["bg"], lightcolor=COLORS["bg"], darkcolor=COLORS["bg"])
        style.map("Aqua.TNotebook.Tab", background=[("selected", COLORS["white"]), ("active", COLORS["glass"])],
                  foreground=[("selected", COLORS["water_dark"])], padding=[("selected", [24, 10])])
        style.configure(
            "Aqua.TCombobox",
            fieldbackground=COLORS["white"],
            background=COLORS["panel_alt"],
            foreground=COLORS["navy"],
            arrowcolor=COLORS["water_dark"],
            bordercolor=COLORS["line"],
            lightcolor=COLORS["line"],
            darkcolor=COLORS["line"],
            padding=7,
        )
        style.map(
            "Aqua.TCombobox",
            fieldbackground=[("readonly", COLORS["white"])],
            selectbackground=[("readonly", COLORS["white"])],
            selectforeground=[("readonly", COLORS["navy"])],
        )
        style.configure(
            "Aqua.Horizontal.TProgressbar",
            troughcolor=COLORS["white"],
            background=COLORS["lime"],
            bordercolor=COLORS["line"],
            lightcolor=COLORS["progress_glow"],
            darkcolor=COLORS["lime_dark"],
            thickness=8,
        )
        style.configure(
            "Aqua.TCheckbutton",
            background=COLORS["panel"],
            foreground=COLORS["navy"],
            font=(UI_FONT, 9),
        )
        style.map(
            "Aqua.TCheckbutton",
            background=[("active", COLORS["panel"])],
            indicatorcolor=[("selected", COLORS["lime"])],
        )

        for orientation in ("Vertical", "Horizontal"):
            style.configure(f"{orientation}.TScrollbar", background=COLORS["panel_alt"],
                            troughcolor=COLORS["panel"], bordercolor=COLORS["line"],
                            arrowcolor=COLORS["water_dark"], lightcolor=COLORS["line"], darkcolor=COLORS["line"])
            style.map(f"{orientation}.TScrollbar", background=[("active", COLORS["line"])])
        style.map("Aqua.TCombobox", foreground=[("disabled", COLORS["disabled"]), ("readonly", COLORS["navy"])])
        self.root.option_add("*TCombobox*Listbox.background", COLORS["white"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["navy"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", COLORS["selection"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", COLORS["navy"])
        # Existing popup listboxes outlive a theme switch after first opening.
        if hasattr(self, "quality_box"):
            def update_popups(widget):
                if isinstance(widget, ttk.Combobox):
                    popup = widget.tk.call("ttk::combobox::PopdownWindow", str(widget))
                    widget.tk.call(str(popup) + ".f.l", "configure", "-background", COLORS["white"],
                                   "-foreground", COLORS["navy"], "-selectbackground", COLORS["selection"],
                                   "-selectforeground", COLORS["navy"])
                for child in widget.winfo_children(): update_popups(child)
            update_popups(self.root)

    def build_header(self):
        header = tk.Canvas(self.root, height=96, bg=COLORS["bg"], highlightthickness=0)
        header.pack(fill="x")
        self.header = header
        header.bind("<Configure>", lambda event: self.draw_header(header, event.width))
        status = tk.Frame(header, bg=COLORS["bg"], padx=12, pady=7)
        self.status_window = header.create_window(1090, 22, anchor="ne", window=status)
        self.status_dot = tk.Label(status, text="●", bg=COLORS["bg"], fg=COLORS["success"], font=(UI_FONT, 10))
        self.status_dot.grid(row=0, column=0, rowspan=2, padx=(0, 8))
        self.status_label = tk.Label(status, text="Tudo pronto", bg=COLORS["bg"], fg=COLORS["navy"], font=(UI_FONT_STRONG, 10))
        self.status_label.grid(row=0, column=1, sticky="w")
        self.engine_label = tk.Label(status, text=f"AquaLink {APP_VERSION}", bg=COLORS["bg"], fg=COLORS["muted"], font=(UI_FONT, 8))
        self.engine_label.grid(row=1, column=1, sticky="w")

        theme_box = tk.Frame(header, bg=COLORS["glass"], padx=3, pady=3,
                             highlightbackground=COLORS["line"], highlightthickness=1)
        self.theme_window = header.create_window(850, 31, anchor="ne", window=theme_box)
        self.theme_buttons = {}
        for name, icon, label in (("light", "Claro", "Modo claro"), ("dark", "Escuro", "Modo escuro")):
            button = tk.Button(theme_box, text=icon, name=name, width=6, bd=0, relief="flat",
                               font=(UI_FONT_STRONG, 9), pady=7, bg=COLORS["glass"], fg=COLORS["water_dark"],
                               activebackground=COLORS["panel_alt"], activeforeground=COLORS["navy"],
                               cursor="hand2", highlightthickness=1, highlightbackground=COLORS["glass"],
                               highlightcolor=COLORS["water_dark"], takefocus=True,
                               command=lambda selected=name: self.set_theme(selected))
            button.pack(side="left", padx=1)
            button.bind("<Return>", lambda event, selected=name: self.set_theme(selected))
            self.theme_buttons[name] = button

    def set_theme(self, name, persist=True):
        if name not in ("light", "dark"):
            return
        old = dict(COLORS)
        new = LIGHT if name == "light" else DARK
        self.widget_palette.apply(old, new)
        COLORS.update(new)
        self.theme_name = name
        self.configure_styles()
        self.converter.configure_styles()
        self.gif_creator.configure_styles()
        self.compressor.configure_styles()
        for selected, button in self.theme_buttons.items():
            button.configure(bg=COLORS["panel_alt"] if selected == name else COLORS["glass"],
                             fg=COLORS["sun"] if selected == name and name == "dark" else COLORS["water_dark"],
                             relief="flat")
        self.draw_header(self.header, max(self.header.winfo_width(), self.root.winfo_width()))
        apply_window_chrome(self.root, COLORS, name == "dark")
        if persist and not save_theme(name):
            self.log("Tema aplicado. Não foi possível salvar a preferência para a próxima abertura.")

    def draw_header(self, canvas, width):
        canvas.delete("scenery")
        canvas.configure(bg=COLORS["bg"])
        canvas.create_image(54, 47, image=self.header_icon, tags="scenery")
        canvas.create_text(100,37,text="AquaLink",anchor="w",fill=COLORS["navy"],
                           font=(UI_FONT_STRONG,27),tags="scenery")
        canvas.create_text(102,68,text="Sua mídia, do seu jeito.",anchor="w",fill=COLORS["muted"],
                           font=(UI_FONT,10),tags="scenery")
        canvas.create_line(24,95,width-24,95,fill=COLORS["line"],tags="scenery")
        canvas.tag_lower("scenery")
        canvas.coords(self.status_window, width-24, 24)
        canvas.coords(self.theme_window, width-390, 29)

    def build_ui(self):
        self.build_header()
        footer = tk.Frame(self.root, bg=COLORS["footer"], height=28)
        footer.pack(side="bottom", fill="x")
        footer.pack_propagate(False)
        tk.Label(footer, text="     ●  Processamento no seu computador", bg=COLORS["footer"], fg=COLORS["footer_text"], font=(UI_FONT, 8)).pack(side="left", fill="y")
        tk.Label(footer, text=f"AquaLink  {APP_VERSION}     ", bg=COLORS["footer"], fg=COLORS["footer_text"], font=(UI_FONT, 8)).pack(side="right", fill="y")
        self.notebook = ttk.Notebook(self.root, style="Aqua.TNotebook")
        self.notebook.pack(fill="both", expand=True)
        self.download_page = tk.Frame(self.notebook, bg=COLORS["bg"])
        self.notebook.add(self.download_page, text="↓  Baixar mídia")
        self.build_download_ui(self.download_page)
        self.converter = ConverterPanel(self.notebook, self.ffmpeg_path, self.ffprobe_path, COLORS, on_busy=self.refresh_status)
        self.notebook.add(self.converter, text="⇄  Converter arquivos")
        self.gif_creator = GifPanel(self.notebook, self.ffmpeg_path, self.ffprobe_path, COLORS,
                                   on_busy=self.refresh_status)
        self.notebook.add(self.gif_creator, text="▧  Criar GIFs")
        self.compressor = CompressionPanel(self.notebook, self.ffmpeg_path, self.ffprobe_path,
                                           COLORS, on_busy=self.refresh_status)
        self.notebook.add(self.compressor, text="Comprimir vídeos")
        self.root.bind("<Control-Key-1>", lambda event: self.notebook.select(0))
        self.root.bind("<Control-Key-2>", lambda event: self.notebook.select(1))
        self.root.bind("<Control-Key-3>", lambda event: self.notebook.select(2))
        self.root.bind("<Control-Key-4>", lambda event: self.notebook.select(3))
        self.update_output_mode()
        self.log(f"{APP_NAME} {APP_VERSION} iniciado.")
        self.log("Cole links para baixar, converta arquivos ou monte uma sequência em Criar GIFs.")

    def build_download_ui(self, parent):
        shell = tk.Frame(parent, bg=COLORS["bg"], padx=18, pady=14)
        shell.pack(fill="both", expand=True)
        shell.grid_columnconfigure(0, weight=3)
        shell.grid_columnconfigure(1, weight=2)
        shell.grid_rowconfigure(1, weight=1)
        intro = tk.Frame(shell, bg=COLORS["bg"])
        intro.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        tk.Label(intro, text="O próximo download começa aqui.", bg=COLORS["bg"], fg=COLORS["navy"],
                 font=(UI_FONT_STRONG, 20)).pack(anchor="w")
        tk.Label(intro, text="Cole um ou vários links e escolha como quer salvar.", bg=COLORS["bg"], fg=COLORS["muted"],
                 font=(UI_FONT, 10)).pack(anchor="w", pady=(3, 0))

        left = tk.Frame(shell, bg=COLORS["bg"])
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 7))
        right = tk.Frame(shell, bg=COLORS["bg"])
        right.grid(row=1, column=1, sticky="nsew", padx=(7, 0))

        source = Section(left, 1, "Links de origem", "1 URL POR LINHA")
        source.pack(fill="both", expand=True)
        tk.Label(
            source.body,
            text="YouTube  ·  TikTok  ·  Instagram  ·  X/Twitter  ·  Reddit  ·  players na web",
            bg=COLORS["panel"], fg=COLORS["muted"], font=(UI_FONT, 9),
        ).pack(anchor="w", pady=(0, 7))

        text_wrap = tk.Frame(source.body, bg=COLORS["water"], padx=1, pady=1)
        text_wrap.pack(fill="both", expand=True)
        self.url_text = tk.Text(
            text_wrap, height=8, wrap="word", undo=True, bd=0, highlightthickness=0,
            bg=COLORS["white"], fg=COLORS["navy"], insertbackground=COLORS["water_dark"],
            selectbackground=COLORS["selection"], font=(MONO_FONT, 10), padx=10, pady=10,
        )
        url_scroll = ttk.Scrollbar(text_wrap, command=self.url_text.yview)
        url_scroll.pack(side="right", fill="y")
        self.url_text.configure(yscrollcommand=url_scroll.set)
        self.url_text.pack(side="left", fill="both", expand=True)
        self.url_text.bind("<KeyRelease>", self.refresh_platforms)
        self.url_text.bind("<<Paste>>", lambda _event: self.root.after(30, self.refresh_platforms))

        platform_bar = tk.Frame(source.body, bg=COLORS["panel"])
        platform_bar.pack(fill="x", pady=(8, 0))
        self.platform_label = tk.Label(
            platform_bar, text="Aguardando links", bg=COLORS["panel"], fg=COLORS["muted"], font=(UI_FONT_STRONG, 8)
        )
        self.platform_label.pack(side="left")
        HoverButton(platform_bar, text="Limpar", compact=True, command=self.clear_urls).pack(side="right")
        HoverButton(platform_bar, text="Colar links", compact=True, command=self.paste_urls).pack(side="right", padx=6)

        session_row = tk.Frame(source.body, bg=COLORS["panel"])
        session_row.pack(fill="x", pady=(10, 0))
        tk.Label(session_row, text="Sessão do navegador", bg=COLORS["panel"], fg=COLORS["muted"],
                 font=(UI_FONT, 9)).pack(side="left", padx=(0, 8))
        self.session_box = ttk.Combobox(session_row, textvariable=self.session_choice, state="readonly",
                                      style="Aqua.TCombobox", values=list(SESSION_OPTIONS), width=19)
        self.session_box.pack(side="left", fill="x", expand=True)
        self.session_box.bind("<<ComboboxSelected>>", self.select_session)
        self.session_file_btn = HoverButton(session_row, text="Arquivo…", compact=True, command=self.choose_cookie_file)
        self.session_file_btn.pack(side="left", padx=(6, 0))
        HoverButton(session_row, text="?", compact=True, command=self.session_help).pack(side="left", padx=(6, 0))
        self.session_hint = tk.Label(source.body, text="Opcional: use sua sessão quando o site pedir verificação.",
                                     bg=COLORS["panel"], fg=COLORS["muted"], font=(UI_FONT, 8),
                                     anchor="w", justify="left", wraplength=500)
        self.session_hint.pack(fill="x", pady=(5, 0))

        output = Section(left, 2, "Destino", "PASTA LOCAL")
        output.pack(fill="x", pady=(14, 0))
        output.body.grid_columnconfigure(0, weight=1)
        self.output_entry = tk.Entry(
            output.body, textvariable=self.output_folder, bg=COLORS["white"], fg=COLORS["navy"],
            insertbackground=COLORS["water_dark"], relief="solid", bd=1, font=(MONO_FONT, 9),
        )
        self.output_entry.grid(row=0, column=0, sticky="ew", ipady=7)
        HoverButton(output.body, text="Escolher", command=self.choose_output_folder, compact=True).grid(row=0, column=1, padx=(8, 0))
        HoverButton(output.body, text="Abrir", command=self.open_output_folder, compact=True).grid(row=0, column=2, padx=(8, 0))

        options = Section(right, 3, "Qualidade e formato", "VÍDEO / ÁUDIO")
        options.pack(fill="x")
        selectors = tk.Frame(options.body, bg=COLORS["panel"])
        selectors.pack(fill="x", pady=(0, 8))
        selectors.columnconfigure(0, weight=3)
        selectors.columnconfigure(1, weight=2)
        tk.Label(selectors, text="O que baixar", bg=COLORS["panel"], fg=COLORS["muted"], font=(UI_FONT, 9)).grid(row=0, column=0, sticky="w", pady=(0, 5))
        mode_box = ttk.Combobox(selectors, textvariable=self.media_mode, state="readonly", style="Aqua.TCombobox",
                                values=[VIDEO_MODE, VIDEO_ONLY_MODE, AUDIO_MODE], width=25)
        self.mode_box = mode_box
        mode_box.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        mode_box.bind("<<ComboboxSelected>>", self.update_output_mode)
        self.profile_label = tk.Label(selectors, text="Qualidade", bg=COLORS["panel"], fg=COLORS["muted"], font=(UI_FONT, 9))
        self.profile_label.grid(row=0, column=1, sticky="w", pady=(0, 5))
        self.quality_box = ttk.Combobox(selectors, textvariable=self.quality, state="readonly", style="Aqua.TCombobox",
                                       values=VIDEO_QUALITY_OPTIONS, width=17)
        self.quality_box.grid(row=1, column=1, sticky="ew")
        self.format_hint = tk.Label(
            options.body,
            text="O MP4 sempre inclui vídeo e áudio.",
            bg=COLORS["panel"], fg=COLORS["muted"], font=(UI_FONT, 8),
            justify="left", wraplength=350,
        )
        self.format_hint.pack(anchor="w", pady=(0, 6))
        self.compatibility_check = ttk.Checkbutton(
            options.body, text="Compatibilidade máxima H.264 / AAC", variable=self.compatible_mp4, style="Aqua.TCheckbutton"
        )
        self.compatibility_check.pack(anchor="w", pady=1)
        metadata_row = tk.Frame(options.body, bg=COLORS["panel"])
        metadata_row.pack(fill="x", pady=1)
        ttk.Checkbutton(
            metadata_row, text="Título e metadados", variable=self.embed_metadata, style="Aqua.TCheckbutton"
        ).pack(side="left")
        self.thumbnail_check = ttk.Checkbutton(
            metadata_row, text="Embutir capa", variable=self.embed_thumbnail, style="Aqua.TCheckbutton"
        )
        self.thumbnail_check.pack(side="left", padx=(10, 0))

        transfer = Section(right, 4, "Transferência", "LOCAL")
        transfer.pack(fill="x", pady=(14, 0))
        button_row = tk.Frame(transfer.body, bg=COLORS["panel"])
        button_row.pack(fill="x")
        self.download_btn = HoverButton(button_row, text="▶  BAIXAR MP4", command=self.start_downloads, primary=True, compact=True)
        self.download_btn.pack(side="left", fill="x", expand=True)
        self.stop_btn = HoverButton(button_row, text="■  PARAR", command=self.stop_downloads, danger=True, compact=True, state="disabled")
        self.stop_btn.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(transfer.body, mode="determinate", maximum=100, style="Aqua.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(11, 3))
        progress_row = tk.Frame(transfer.body, bg=COLORS["panel"])
        progress_row.pack(fill="x")
        self.current_label = tk.Label(progress_row, text="0%", bg=COLORS["panel"], fg=COLORS["water_dark"], font=(MONO_FONT, 8))
        self.current_label.pack(side="left")
        self.progress_label = tk.Label(progress_row, text="0 / 0 ITENS", bg=COLORS["panel"], fg=COLORS["muted"], font=(MONO_FONT, 8))
        self.progress_label.pack(side="right")

        console = Section(right, 5, "Atividade")
        console.pack(fill="both", expand=True, pady=(14, 0))
        self.log_box = tk.Text(
            console.body, height=3, wrap="word", state="disabled", bg=COLORS["console"], fg=COLORS["console_text"],
            insertbackground=COLORS["white"], selectbackground=COLORS["water_dark"], bd=0,
            highlightthickness=0, font=(UI_FONT, 9), padx=9, pady=8,
        )
        self.log_box.pack(fill="both", expand=True)
        self.update_btn = HoverButton(console.head, text="Atualizar motor", compact=True, command=self.update_engine)
        self.update_btn.pack(side="right", padx=8, pady=3)

    def refresh_status(self, _busy=None):
        download = self.is_running
        convert = hasattr(self, "converter") and self.converter.is_running
        gif = hasattr(self, "gif_creator") and self.gif_creator.is_running
        compress = hasattr(self, "compressor") and self.compressor.is_running
        if self.startup_pending:
            text = "Preparando ferramentas"
        elif self.engine_updating:
            text = "Atualizando motor"
        elif compress:
            text = "Processando mídia em paralelo" if download or convert or gif else "Comprimindo vídeos"
        elif gif and (download or convert):
            text = "Processando mídia e GIF"
        elif gif:
            text = "Criando GIF"
        elif download and convert:
            text = "Baixando e convertendo"
        elif download:
            text = "Baixando mídia"
        elif convert:
            text = "Convertendo arquivos"
        elif not self.startup_ready:
            text = "Reparo necessário"
        else:
            text = "Tudo pronto"
        self.status_label.configure(text=text)
        self.status_dot.configure(fg=COLORS["water"] if download or convert or gif or compress or self.engine_updating or self.startup_pending
                                  else COLORS["success"] if self.startup_ready else COLORS["danger"])

    def paste_urls(self):
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            return
        if text:
            if self.url_text.get("1.0", "end").strip():
                self.url_text.insert("end", "\n")
            self.url_text.insert("end", text)
            self.refresh_platforms()

    def on_close(self):
        self.closing = True
        self.startup_cancel.set()
        if self.is_running:
            self.stop_downloads()
        self.converter.stop()
        self.gif_creator.stop()
        self.compressor.stop()
        self.root.withdraw()
        self.wait_for_close()

    def wait_for_close(self):
        if (self.is_running or self.converter.is_running or self.gif_creator.is_running
                or self.compressor.is_running or self.engine_updating):
            self.root.after(100, self.wait_for_close)
        else:
            self.root.destroy()

    def update_output_mode(self, _event=None):
        audio_only = self.media_mode.get() == AUDIO_MODE
        video_only = self.media_mode.get() == VIDEO_ONLY_MODE
        if hasattr(self, "thumbnail_check"):
            self.thumbnail_check.configure(state="disabled" if video_only else "normal")
        if audio_only:
            self.profile_label.configure(text="Formato do áudio")
            self.quality_box.configure(values=AUDIO_QUALITY_OPTIONS)
            if self.quality.get() not in AUDIO_QUALITY_OPTIONS:
                self.quality.set(AUDIO_QUALITY_OPTIONS[0])
            self.format_hint.configure(
                text="M4A, MP3 ou WAV: áudio pronto para editar no Vegas."
            )
            self.compatibility_check.configure(state="disabled")
            self.download_btn.configure(text="♪  BAIXAR ÁUDIO")
        else:
            self.profile_label.configure(text="Qualidade do vídeo")
            self.quality_box.configure(values=VIDEO_QUALITY_OPTIONS)
            if self.quality.get() not in VIDEO_QUALITY_OPTIONS:
                self.quality.set(VIDEO_QUALITY_OPTIONS[0])
            self.format_hint.configure(text="MP4 sem faixa de áudio, pronto para montar e editar." if video_only
                                       else "MP4 com vídeo e áudio no mesmo arquivo.")
            self.compatibility_check.configure(state="normal")
            self.download_btn.configure(text="▶  BAIXAR VÍDEO" if video_only else "▶  BAIXAR MP4")

    def post_ui(self, action, *args):
        self.ui_queue.put((action, args))

    def process_ui_queue(self):
        try:
            while True:
                action, args = self.ui_queue.get_nowait()
                if action == "startup_ready":
                    self.finish_startup(result=args[0])
                elif action == "startup_failed":
                    self.finish_startup(error=args[0])
                elif action == "log":
                    self.log(*args)
                elif action == "item_progress":
                    self.set_item_progress(*args)
                elif action == "item_done":
                    self.items_done = args[0]
                    self.progress_label.configure(text=f"{self.items_done} / {self.items_total} ITENS")
                elif action == "engine_updated":
                    self.finish_engine_update(*args)
                elif action == "finished":
                    self.finish_downloads(*args)
        except queue.Empty:
            pass
        self.root.after(60, self.process_ui_queue)

    def log(self, message):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"› {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def check_binaries(self):
        missing = []
        for label, path in (("yt-dlp", self.ytdlp_path), ("ffmpeg", self.ffmpeg_path), ("ffprobe", self.ffprobe_path)):
            if not os.path.exists(path):
                missing.append(label)
        if missing:
            self.log("Faltando: " + ", ".join(missing))
            self.status_label.configure(text="REPARO NECESSÁRIO")
            self.status_dot.configure(fg=COLORS["danger"])
            return
        version = self.binary_version(self.ytdlp_path)
        self.engine_label.configure(text=f"APP {APP_VERSION}  •  MOTOR {version}")
        self.log(f"Motor {version} + FFmpeg detectados.")
        if self.js_runtime:
            self.log(f"JavaScript {self.js_runtime.split(':', 1)[0]} ativo para o YouTube.")
        else:
            self.log("JavaScript externo não encontrado; alguns formatos do YouTube podem ficar indisponíveis.")

    @staticmethod
    def binary_version(path):
        try:
            result = subprocess.run(
                [path, "--version"], capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            return result.stdout.strip() or "desconhecido"
        except (OSError, subprocess.SubprocessError):
            return "desconhecido"

    def refresh_platforms(self, _event=None):
        urls = self.get_urls()
        if not urls:
            self.platform_label.configure(text="Aguardando links", fg=COLORS["muted"])
            return
        valid = [url for url in urls if valid_public_url(url)]
        labels = []
        for url in valid:
            label = platform_for(url)
            if label not in labels:
                labels.append(label)
        invalid_count = len(urls) - len(valid)
        text = " • ".join(labels) if labels else "Nenhum link válido"
        if invalid_count:
            text += f"  |  {invalid_count} inválido(s)"
        self.platform_label.configure(text=text, fg=COLORS["water_dark"] if valid else COLORS["danger"])

    def clear_urls(self):
        self.url_text.delete("1.0", "end")
        self.refresh_platforms()

    def select_session(self, _event=None):
        choice = self.session_choice.get()
        if SESSION_OPTIONS.get(choice) == "file":
            if not self.cookie_file:
                self.choose_cookie_file()
                return
            hint = "Arquivo selecionado: " + os.path.basename(self.cookie_file)
        elif choice == "Sem sessão":
            hint = "Opcional: use sua sessão quando o site pedir verificação."
        else:
            hint = f"Usará a sessão do {choice}. Feche o navegador antes de baixar."
        self.session_hint.configure(text=hint)

    def choose_cookie_file(self):
        if self.is_running:
            return
        filename = filedialog.askopenfilename(title="Selecionar cookies exportados pelo navegador",
                                              filetypes=[("Cookies Netscape", "*.txt"), ("Todos os arquivos", "*.*")])
        if filename:
            self.cookie_file = filename
            self.session_choice.set("Arquivo cookies.txt")
        elif not self.cookie_file and self.session_choice.get() == "Arquivo cookies.txt":
            self.session_choice.set("Sem sessão")
        self.select_session()

    def session_help(self):
        messagebox.showinfo(APP_TITLE, "O YouTube pode pedir verificação mesmo em vídeos públicos.\n\n"
                            "Escolha Brave para usar sua sessão local. Feche também os processos do navegador em segundo plano.\n\n"
                            "Se o sistema impedir a leitura, use Arquivo cookies.txt com cookies do YouTube exportados por você no formato Netscape.\n\n"
                            "A seleção vale apenas enquanto o AquaLink está aberto. Cookies são dados de acesso: não compartilhe o arquivo. A cópia temporária é apagada ao terminar.")

    def choose_output_folder(self):
        folder = filedialog.askdirectory(title="Escolher pasta de saída")
        if folder:
            self.output_folder.set(folder)

    def open_output_folder(self):
        folder = self.output_folder.get().strip()
        if not folder:
            return
        os.makedirs(folder, exist_ok=True)
        try:
            open_folder(folder)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Não foi possível abrir a pasta.\n\n{exc}")

    def get_urls(self):
        raw = self.url_text.get("1.0", "end").strip()
        return [line.strip() for line in raw.splitlines() if line.strip()]

    def get_format_selector(self):
        if self.media_mode.get() == AUDIO_MODE:
            return "bestaudio[ext=m4a]/bestaudio[acodec!*=opus]/bestaudio/best"
        selected = self.quality.get()
        if self.media_mode.get() == VIDEO_ONLY_MODE:
            if selected == "Até 1080p":
                return "bv[height<=1080]/b[height<=1080]"
            if selected == "Até 720p":
                return "bv[height<=720]/b[height<=720]"
            if selected == "Arquivo menor":
                return "wv/w"
            return "bv/b"
        if selected == "Até 1080p":
            return "bv*[height<=1080]+ba/b[height<=1080]"
        if selected == "Até 720p":
            return "bv*[height<=720]+ba/b[height<=720]"
        if selected == "Arquivo menor":
            return "worstvideo*+worstaudio/worst"
        return "bv*+ba/b"

    def get_audio_format(self):
        selected = self.quality.get()
        if selected == "MP3 (qualidade máxima)":
            return "mp3"
        if selected == "WAV (sem compressão)":
            return "wav"
        return "m4a"

    def start_downloads(self):
        if self.is_running or self.engine_updating or getattr(self, "startup_pending", False):
            return
        urls = self.get_urls()
        invalid = [url for url in urls if not valid_public_url(url)]
        out_dir = self.output_folder.get().strip()
        if not urls:
            messagebox.showwarning(APP_TITLE, "Cole pelo menos uma URL pública.")
            return
        if invalid:
            messagebox.showwarning(APP_TITLE, "Há links inválidos. Use uma URL http:// ou https:// por linha.")
            return
        if not out_dir:
            messagebox.showwarning(APP_TITLE, "Escolha uma pasta de saída.")
            return
        session = SESSION_OPTIONS.get(self.session_choice.get())
        if session == "file" and (not self.cookie_file or not os.path.isfile(self.cookie_file)):
            messagebox.showwarning(APP_TITLE, "Selecione o arquivo cookies.txt antes de baixar.")
            return
        if not all(os.path.exists(path) for path in (self.ytdlp_path, self.ffmpeg_path, self.ffprobe_path)):
            messagebox.showerror(APP_TITLE, "O motor de download ou o FFmpeg não foi encontrado.")
            return

        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Não foi possível criar a pasta de saída.\n\n{exc}")
            return

        self.is_running = True
        self.download_cancel.clear()
        self.items_done = 0
        self.items_total = len(urls)
        self.download_btn.configure(state="disabled")
        self.update_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.session_box.configure(state="disabled")
        self.session_file_btn.configure(state="disabled")
        self.progress["value"] = 0
        self.current_label.configure(text="0%")
        self.progress_label.configure(text=f"0 / {len(urls)} ITENS")
        self.refresh_status()

        settings = (
            self.media_mode.get(), self.get_format_selector(), self.get_audio_format(), self.compatible_mp4.get(),
            self.embed_metadata.get(), self.embed_thumbnail.get(),
            session, self.cookie_file,
        )
        threading.Thread(target=self.download_all, args=(urls, out_dir, *settings), daemon=True).start()

    def stop_downloads(self):
        self.download_cancel.set()
        self.stop_btn.configure(state="disabled")
        process = self.current_process
        if process and process.poll() is None:
            try:
                if os.name == "nt":
                    threading.Thread(target=subprocess.run, args=(["taskkill", "/PID", str(process.pid), "/T", "/F"],),
                                     kwargs={"capture_output": True, "creationflags": subprocess.CREATE_NO_WINDOW}, daemon=True).start()
                else:
                    terminate_tree(process)
                self.log("Parando a transferência atual...")
            except OSError as exc:
                self.log(f"Não foi possível parar: {exc}")

    def download_all(self, urls, out_dir, media_mode, format_selector, audio_format, compatible_mp4, embed_metadata, embed_thumbnail, session=None, cookie_file=None):
        completed = 0
        failed = 0
        self.post_ui("log", f"Fila iniciada: {len(urls)} item(ns).")
        for index, url in enumerate(urls, start=1):
            if self.download_cancel.is_set():
                break
            self.post_ui("log", f"[{index}/{len(urls)}] {platform_for(url)}")
            try:
                self.download_one(
                    url, out_dir, media_mode, format_selector, audio_format,
                    compatible_mp4, embed_metadata, embed_thumbnail,
                    session, cookie_file,
                )
                if self.download_cancel.is_set():
                    break
                completed += 1
            except Exception as exc:
                if self.download_cancel.is_set():
                    break
                failed += 1
                self.post_ui("log", self.friendly_error(str(exc)))
            self.post_ui("item_done", index)
            self.post_ui("item_progress", 0.0)
        was_stopped = self.download_cancel.is_set()
        self.current_process = None
        self.post_ui("finished", completed, failed, was_stopped)

    def set_item_progress(self, percent):
        self.progress["value"] = max(0.0, min(100.0, percent))
        self.current_label.configure(text=f"{percent:.1f}%")

    def finish_downloads(self, completed, failed, was_stopped):
        self.is_running = False
        self.download_btn.configure(state="normal")
        self.update_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.session_box.configure(state="readonly")
        self.session_file_btn.configure(state="normal")
        self.status_label.configure(text="PRONTO")
        self.status_dot.configure(fg=COLORS["success"] if failed == 0 else COLORS["danger"])
        self.refresh_status()
        if was_stopped:
            self.log("Fila interrompida.")
        else:
            self.progress["value"] = 100
            self.current_label.configure(text="100%")
            self.log(f"Fila concluída: {completed} pronto(s), {failed} falha(s).")

    def download_one(
        self, url, out_dir, media_mode, format_selector, audio_format,
        compatible_mp4, embed_metadata, embed_thumbnail, session=None, cookie_file=None,
    ):
        if self.download_cancel.is_set():
            return
        with session_arguments(session, cookie_file) as auth_args:
            if media_mode == VIDEO_ONLY_MODE:
                # Keep any combined fallback private until FFmpeg has removed
                # its audio track. A cancelled download never publishes it.
                with tempfile.TemporaryDirectory(prefix=".aqualink-video-", dir=out_dir) as staging:
                    paths = self._download_one(url, staging, media_mode, format_selector, audio_format,
                                               compatible_mp4, embed_metadata, False, auth_args)
                    if not self.download_cancel.is_set():
                        self._finish_video_only(paths, out_dir)
                return
            return self._download_one(url, out_dir, media_mode, format_selector, audio_format,
                                      compatible_mp4, embed_metadata, embed_thumbnail, auth_args)

    def _finish_video_only(self, paths, out_dir):
        if len(paths) != 1 or not os.path.isfile(paths[0]):
            raise RuntimeError("Não foi possível localizar o vídeo para remover o áudio.")
        source = paths[0]
        destination = os.path.join(out_dir, os.path.splitext(os.path.basename(source))[0] + " [sem áudio].mp4")
        if os.path.exists(destination):
            self.post_ui("log", "Vídeo sem áudio já existe; nada foi sobrescrito.")
            return
        clean = os.path.join(os.path.dirname(source), "aqualink-video-final.mp4")
        cmd = [self.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-i", source,
               "-map", "0:v:0", "-map_metadata", "0", "-c:v", "copy", "-an", "-sn", "-dn",
               "-movflags", "+faststart", clean]
        self.post_ui("log", "Preparando MP4 sem faixa de áudio...")
        self.current_process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                text=True, encoding="utf-8", errors="replace",
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if self.download_cancel.is_set():
            self.current_process.terminate()
        details, _ = self.current_process.communicate()
        if self.download_cancel.is_set():
            return
        if self.current_process.returncode:
            raise RuntimeError("Não foi possível preparar o vídeo sem áudio.\n" + details[-2000:])
        try:
            # Staging and destination share a volume. Publishing a hard link is
            # atomic and cannot overwrite an existing file, even across instances.
            os.link(clean, destination)
        except FileExistsError:
            self.post_ui("log", "Vídeo sem áudio já existe; nada foi sobrescrito.")
            return
        except OSError:
            # FAT/exFAT and some network shares do not support hard links.
            created = False
            try:
                with open(clean, "rb") as input_file, open(destination, "xb") as output:
                    created = True
                    while True:
                        if self.download_cancel.is_set():
                            raise InterruptedError("Preparação de vídeo interrompida.")
                        chunk = input_file.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
            except FileExistsError:
                self.post_ui("log", "Vídeo sem áudio já existe; nada foi sobrescrito.")
                return
            except BaseException:
                if created:
                    os.unlink(destination)
                raise
        self.post_ui("item_progress", 100.0)
        self.post_ui("log", "Vídeo sem áudio pronto.")

    def _download_one(
        self, url, out_dir, media_mode, format_selector, audio_format,
        compatible_mp4, embed_metadata, embed_thumbnail, auth_args,
    ):
        request_args = auth_args
        hidden_post = False
        if not auth_args and is_reddit_url(url):
            self.post_ui("log", "Procurando o vídeo na página pública do Reddit…")
            found = find_public_video(url, f"AquaLink/{APP_VERSION}")
            if self.download_cancel.is_set():
                return []
            if found:
                url, request_args = found
                if media_mode != AUDIO_MODE and is_reddit_url(url):
                    format_selector = allow_silent(format_selector)
            else:
                hidden_post = True
        settings = (out_dir, media_mode, format_selector, audio_format,
                    compatible_mp4, embed_metadata, embed_thumbnail)
        try:
            return self._run_download(url, *settings, request_args)
        except DownloadFailure as failure:
            if hidden_post and re.search(r"authentication is required|login required", str(failure), re.IGNORECASE):
                raise RuntimeError(
                    "O Reddit não mostra um vídeo público neste link. O post pode ter sido removido ou ser restrito. "
                    "Se a sua conta tem acesso a ele, escolha a sessão do navegador."
                ) from failure
            if auth_args or not failure.unsupported_page or self.download_cancel.is_set():
                raise

        sources = self._find_browser_sources(url)
        last_failure = None
        for source, headers in sources:
            if self.download_cancel.is_set():
                return []
            try:
                return self._run_download(source, *settings, headers)
            except DownloadFailure as failure:
                last_failure = failure
                if failure.transfer_started or re.search(r"\bdrm\b", str(failure), re.IGNORECASE):
                    break
        if self.download_cancel.is_set():
            return []
        if last_failure:
            reason = self.friendly_error(str(last_failure))
            reason = re.sub(r"https?://\S+", "[endereço da mídia]", reason)
            raise RuntimeError(f"O player forneceu mídia, mas o download falhou. {reason}") from last_failure
        raise RuntimeError("Nenhuma mídia foi encontrada no player da página. Verifique se o vídeo está disponível.")

    def _find_browser_sources(self, url):
        browser = find_chromium()
        if not browser:
            raise RuntimeError("Instale o Chrome, o Chromium, o Edge ou o Brave para localizar mídias em players na web.")
        node = shutil.which(tool_path("node"))
        if not node:
            raise RuntimeError("Node.js não foi encontrado para abrir o player da página.")
        interactive = platform_for(url) == "ZStream"
        self.post_ui("log", "Procurando a mídia no navegador…")
        if interactive:
            self.post_ui("log", "Dê play na janela do navegador. Se o site pedir verificação, conclua-a por lá.")
        with tempfile.TemporaryDirectory(prefix="aqualink-browser-", ignore_cleanup_errors=True) as profile:
            if self.download_cancel.is_set():
                return []
            command = [node, bundled_path("browser_media_probe.cjs"), browser, profile, url]
            if interactive:
                command.append("--interactive")
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                **process_group_options(),
            )
            self.current_process = process
            if self.download_cancel.is_set():
                stop_browser_probe(process)
            try:
                payload, _ = process.communicate(timeout=100 if interactive else 35)
            except subprocess.TimeoutExpired:
                stop_browser_probe(process)
                process.communicate()
                raise RuntimeError("O navegador excedeu o tempo de espera ao abrir o player.") from None
            if self.download_cancel.is_set():
                return []
            if process.returncode:
                raise RuntimeError("Não foi possível abrir o player no navegador.")
            return browser_candidates(payload)

    def _run_download(
        self, url, out_dir, media_mode, format_selector, audio_format,
        compatible_mp4, embed_metadata, embed_thumbnail, request_args,
    ):
        audio_only = media_mode == AUDIO_MODE
        video_only = media_mode == VIDEO_ONLY_MODE
        output_paths = []
        output_template = os.path.join(out_dir, "%(title).180B [%(id)s].%(ext)s")
        ffmpeg_location = os.path.dirname(self.ffmpeg_path) if os.path.exists(self.ffmpeg_path) else app_dir()
        cmd = [
            self.ytdlp_path,
            "--ignore-config",
            "--no-playlist",
            "--windows-filenames",
            "--newline",
            "--progress",
            "--progress-delta", "0.5",
            "--concurrent-fragments", "4",
            "--no-overwrites",
            "-f", format_selector,
            "--ffmpeg-location", ffmpeg_location,
            "-o", output_template,
        ]
        if self.js_runtime:
            cmd.extend(["--no-js-runtimes", "--js-runtimes", self.js_runtime])
        if video_only:
            cmd.extend(["--print", "after_move:__AQUALINK_FILE__%(filepath)j", "--no-simulate", "--no-quiet"])
        cmd.extend(request_args)
        if audio_only:
            cmd.extend(["--extract-audio", "--audio-format", audio_format])
            if audio_format in {"mp3", "m4a"}:
                cmd.extend(["--audio-quality", "0"])
        else:
            cmd.extend(["--merge-output-format", "mp4", "--remux-video", "mp4"])
        if compatible_mp4 and not audio_only:
            cmd.extend(["-S", "vcodec:h264,acodec:aac,res,br"])
        if embed_metadata:
            cmd.append("--embed-metadata")
        if embed_thumbnail:
            cmd.append("--embed-thumbnail")
        cmd.extend(["--", url])

        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = subprocess.CREATE_NO_WINDOW

        self.current_process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", startupinfo=startupinfo, creationflags=creationflags,
            **process_group_options(),
        )
        if self.download_cancel.is_set():
            if os.name == "nt":
                self.current_process.terminate()
            else:
                terminate_tree(self.current_process)
        error_lines = []
        transfer_started = False
        for raw_line in self.current_process.stdout:
            line = raw_line.strip()
            if not line:
                continue
            if video_only and line.startswith("__AQUALINK_FILE__"):
                output_paths.append(json.loads(line[len("__AQUALINK_FILE__"):]))
                continue
            match = re.search(r"\[download\]\s+([\d.]+)%", line)
            if match:
                transfer_started = True
                self.post_ui("item_progress", float(match.group(1)))
                continue
            if "Destination:" in line:
                transfer_started = True
                self.post_ui("log", "Baixando a melhor faixa de áudio..." if audio_only else "Baixando mídia...")
            elif line.startswith("[ExtractAudio]"):
                self.post_ui("log", "Preparando o arquivo de áudio...")
            elif not audio_only and (line.startswith("[Merger]") or line.startswith("[VideoRemuxer]")):
                self.post_ui("log", "Finalizando MP4 com FFmpeg...")
            elif line.startswith("[Metadata]") or line.startswith("[EmbedThumbnail]"):
                self.post_ui("log", "Incluindo metadados...")
            elif "has already been downloaded" in line:
                transfer_started = True
                self.post_ui("log", "Arquivo já existe; nada foi sobrescrito.")
            elif line.startswith(("ERROR:", "WARNING:")):
                error_lines.append(line)
                error_lines = error_lines[-12:]

        return_code = self.current_process.wait()
        if return_code != 0 and self.is_running and not self.download_cancel.is_set():
            detail = "\n".join(error_lines) if error_lines else f"código {return_code}"
            unsupported_page = not transfer_started and bool(error_lines) and bool(re.match(
                r"ERROR:\s+(?:\[generic\]\s+)?Unsupported URL\b", error_lines[-1], re.IGNORECASE,
            ))
            raise DownloadFailure(detail, transfer_started=transfer_started, unsupported_page=unsupported_page)
        if return_code == 0:
            if not video_only:
                self.post_ui("item_progress", 100.0)
                self.post_ui("log", "Áudio pronto." if audio_only else "MP4 pronto.")
        return output_paths

    @staticmethod
    def friendly_error(detail):
        return describe_download_error(detail)

    def update_engine(self):
        if self.is_running or self.engine_updating or self.startup_pending:
            return
        self.engine_updating = True
        self.update_btn.configure(state="disabled")
        self.download_btn.configure(state="disabled")
        self.status_label.configure(text="ATUALIZANDO MOTOR")
        self.status_dot.configure(fg=COLORS["water"])
        self.log("Consultando a versão oficial do yt-dlp...")
        threading.Thread(target=self.update_engine_worker, daemon=True).start()

    def update_engine_worker(self):
        try:
            target = os.path.join(managed_bin_dir(), binary_name("yt-dlp"))
            self.ytdlp_path, version = download_official_engine(target, f"AquaLink/{APP_VERSION}")
            self.post_ui("engine_updated", True, version)
        except Exception as exc:
            self.post_ui("engine_updated", False, str(exc))

    def finish_engine_update(self, success, detail):
        self.engine_updating = False
        if success:
            self.startup_ready = all(os.path.isfile(path) for path in (self.ytdlp_path, self.ffmpeg_path, self.ffprobe_path))
        self.update_btn.configure(state="normal")
        self.download_btn.configure(state="normal" if self.startup_ready else "disabled")
        self.status_label.configure(text="PRONTO" if success else "FALHA NA ATUALIZAÇÃO")
        self.status_dot.configure(fg=COLORS["success"] if success else COLORS["danger"])
        self.refresh_status()
        if success:
            self.engine_label.configure(text=f"APP {APP_VERSION}  •  MOTOR {detail}")
            self.log(f"Motor atualizado e verificado: {detail}.")
        else:
            self.log(f"Não foi possível atualizar o motor: {detail}")


def main():
    restore_child_environment()
    if len(sys.argv) == 3 and sys.argv[1] in ("--self-test", "--self-test-headless"):
        import packaged_check
        raise SystemExit(packaged_check.run(sys.modules[__name__], sys.argv[2],
                                           headless=sys.argv[1] == "--self-test-headless"))
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AquaLink.Desktop")
    root = tk.Tk(className=APP_NAME)
    root.withdraw()
    DownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
