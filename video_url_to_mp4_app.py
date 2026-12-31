import hashlib
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_NAME = "AquaLink"
APP_VERSION = "3.1.0"
APP_TITLE = f"{APP_NAME} {APP_VERSION} — mídia pública"
YTDLP_DOWNLOAD_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
YTDLP_SUMS_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/SHA2-256SUMS"

VIDEO_MODE = "Vídeo + áudio (MP4)"
AUDIO_MODE = "Somente áudio"
VIDEO_QUALITY_OPTIONS = ("Melhor qualidade", "Até 1080p", "Até 720p", "Arquivo menor")
AUDIO_QUALITY_OPTIONS = (
    "Melhor áudio original",
    "FLAC (sem perdas adicionais)",
    "MP3 (qualidade máxima)",
    "M4A (mais compatível)",
)


COLORS = {
    "sky": "#8fddff",
    "sky_light": "#e8faff",
    "water": "#27b9db",
    "water_dark": "#087ca5",
    "lime": "#81c94a",
    "lime_dark": "#3f9d56",
    "sun": "#fff38a",
    "bg": "#dff5fb",
    "panel": "#f7fdff",
    "panel_alt": "#d9f2f7",
    "white": "#ffffff",
    "line": "#9bcad7",
    "navy": "#123b56",
    "muted": "#557684",
    "success": "#2e9f68",
    "danger": "#d65268",
    "console": "#123847",
}


PLATFORMS = (
    ("YouTube", ("youtube.com", "youtu.be")),
    ("TikTok", ("tiktok.com",)),
    ("Instagram", ("instagram.com",)),
    ("X / Twitter", ("x.com", "twitter.com")),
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


def managed_bin_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "AquaLink", "bin")
    os.makedirs(path, exist_ok=True)
    return path


def detect_js_runtime():
    for runtime, executable in (("deno", "deno"), ("node", "node"), ("quickjs", "qjs")):
        if shutil.which(executable):
            return runtime
    return None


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


class HoverButton(tk.Button):
    def __init__(self, master, *, primary=False, danger=False, compact=False, **kwargs):
        if danger:
            bg, fg, active = COLORS["white"], COLORS["danger"], "#ffe7ec"
        elif primary:
            bg, fg, active = COLORS["water"], COLORS["white"], COLORS["water_dark"]
        else:
            bg, fg, active = COLORS["white"], COLORS["navy"], COLORS["sky_light"]
        super().__init__(
            master,
            bg=bg,
            fg=fg,
            activebackground=active,
            activeforeground=fg,
            disabledforeground="#8fa5ad",
            bd=1,
            relief="solid",
            highlightthickness=0,
            cursor="hand2",
            font=("Segoe UI Semibold", 8 if compact else 9),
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
        head = tk.Frame(self, bg=COLORS["panel_alt"], height=34)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(
            head,
            text=f"{number:02d}",
            bg=COLORS["water_dark"],
            fg=COLORS["white"],
            font=("Segoe UI Semibold", 8),
            width=5,
        ).pack(side="left", fill="y")
        tk.Label(
            head,
            text=title.upper(),
            bg=COLORS["panel_alt"],
            fg=COLORS["navy"],
            font=("Segoe UI Semibold", 9),
            padx=10,
        ).pack(side="left", fill="y")
        if subtitle:
            tk.Label(
                head,
                text=subtitle,
                bg=COLORS["panel_alt"],
                fg=COLORS["water_dark"],
                font=("Consolas", 8),
                padx=10,
            ).pack(side="right", fill="y")
        self.body = tk.Frame(self, bg=COLORS["panel"], padx=12, pady=11)
        self.body.pack(fill="both", expand=True)


class DownloaderApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        app_icon = tk.PhotoImage(master=self.root, file=bundled_path("aqualink.png"))
        self.header_icon = app_icon.subsample(2, 2)
        try:
            self.root.iconbitmap(default=bundled_path("aqualink.ico"))
        except tk.TclError:
            self.root.iconphoto(True, app_icon)
        self.root.geometry("1120x790")
        self.root.minsize(940, 700)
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

        self.ytdlp_path = self.prepare_ytdlp()
        self.ffmpeg_path = bundled_path(binary_name("ffmpeg"))
        self.ffprobe_path = bundled_path(binary_name("ffprobe"))
        self.js_runtime = detect_js_runtime()

        self.configure_styles()
        self.build_ui()
        self.check_binaries()
        self.root.after(60, self.process_ui_queue)

    def prepare_ytdlp(self):
        bundled = bundled_path(binary_name("yt-dlp"))
        target = os.path.join(managed_bin_dir(), binary_name("yt-dlp"))
        try:
            if not os.path.exists(target) and os.path.exists(bundled):
                shutil.copy2(bundled, target)
            return target if os.path.exists(target) else bundled
        except OSError:
            return bundled

    def configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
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
            lightcolor="#b9ef8f",
            darkcolor=COLORS["lime_dark"],
            thickness=14,
        )
        style.configure(
            "Aqua.TCheckbutton",
            background=COLORS["panel"],
            foreground=COLORS["navy"],
            font=("Segoe UI", 9),
        )
        style.map(
            "Aqua.TCheckbutton",
            background=[("active", COLORS["panel"])],
            indicatorcolor=[("selected", COLORS["lime"])],
        )

    def build_header(self):
        header = tk.Canvas(self.root, height=116, bg=COLORS["sky"], highlightthickness=0)
        header.pack(fill="x")
        header.bind("<Configure>", lambda event: self.draw_header(header, event.width))

        title_box = tk.Frame(header, bg=COLORS["sky_light"], padx=15, pady=8)
        self.title_window = header.create_window(103, 18, anchor="nw", window=title_box)
        tk.Label(
            title_box,
            text="AQUA/LINK",
            bg=COLORS["sky_light"],
            fg=COLORS["navy"],
            font=("Segoe UI Semibold", 24),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="PUBLIC MEDIA TRANSPORT  •  VIDEO + AUDIO",
            bg=COLORS["sky_light"],
            fg=COLORS["water_dark"],
            font=("Consolas", 9),
        ).pack(anchor="w")

        status = tk.Frame(header, bg=COLORS["white"], padx=12, pady=8)
        self.status_window = header.create_window(1090, 20, anchor="ne", window=status)
        self.status_dot = tk.Label(status, text="●", bg=COLORS["white"], fg=COLORS["success"], font=("Segoe UI", 12))
        self.status_dot.grid(row=0, column=0, rowspan=2, padx=(0, 6))
        self.status_label = tk.Label(status, text="PRONTO", bg=COLORS["white"], fg=COLORS["navy"], font=("Segoe UI Semibold", 9))
        self.status_label.grid(row=0, column=1, sticky="w")
        self.engine_label = tk.Label(status, text=f"APP {APP_VERSION}  •  MOTOR ...", bg=COLORS["white"], fg=COLORS["muted"], font=("Consolas", 8))
        self.engine_label.grid(row=1, column=1, sticky="w")

    def draw_header(self, canvas, width):
        canvas.delete("scenery")
        canvas.create_rectangle(0, 0, width, 116, fill=COLORS["sky"], outline="", tags="scenery")
        canvas.create_oval(width - 260, -36, width - 155, 70, fill=COLORS["sun"], outline="#fff9c6", width=4, tags="scenery")
        for x, y, r in ((width - 390, 18, 17), (width - 350, 48, 9), (width - 305, 80, 6), (420, 22, 8)):
            canvas.create_oval(x-r, y-r, x+r, y+r, fill=COLORS["sky_light"], outline=COLORS["white"], tags="scenery")
        canvas.create_arc(-80, 72, width // 2 + 120, 165, start=0, extent=180, fill=COLORS["lime"], outline="", tags="scenery")
        canvas.create_arc(width // 3, 78, width + 160, 170, start=0, extent=180, fill=COLORS["lime_dark"], outline="", tags="scenery")
        canvas.create_rectangle(0, 105, width, 116, fill=COLORS["water"], outline="", tags="scenery")
        canvas.create_image(55, 57, image=self.header_icon, tags="scenery")
        canvas.tag_lower("scenery")
        canvas.coords(self.status_window, width - 24, 20)

    def build_ui(self):
        self.build_header()
        shell = tk.Frame(self.root, bg=COLORS["bg"], padx=18, pady=14)
        shell.pack(fill="both", expand=True)
        shell.grid_columnconfigure(0, weight=3)
        shell.grid_columnconfigure(1, weight=2)
        shell.grid_rowconfigure(0, weight=1)

        left = tk.Frame(shell, bg=COLORS["bg"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        right = tk.Frame(shell, bg=COLORS["bg"])
        right.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

        source = Section(left, 1, "Links de origem", "1 URL POR LINHA")
        source.pack(fill="both", expand=True)
        tk.Label(
            source.body,
            text="Vídeos públicos • YouTube • TikTok • Instagram • X/Twitter • outros sites compatíveis",
            bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 7))

        text_wrap = tk.Frame(source.body, bg=COLORS["water"], padx=1, pady=1)
        text_wrap.pack(fill="both", expand=True)
        self.url_text = tk.Text(
            text_wrap, height=11, wrap="word", undo=True, bd=0, highlightthickness=0,
            bg=COLORS["white"], fg=COLORS["navy"], insertbackground=COLORS["water_dark"],
            selectbackground="#c4f1f7", font=("Consolas", 10), padx=10, pady=10,
        )
        self.url_text.pack(fill="both", expand=True)
        self.url_text.bind("<KeyRelease>", self.refresh_platforms)
        self.url_text.bind("<<Paste>>", lambda _event: self.root.after(30, self.refresh_platforms))

        platform_bar = tk.Frame(source.body, bg=COLORS["panel"])
        platform_bar.pack(fill="x", pady=(8, 0))
        self.platform_label = tk.Label(
            platform_bar, text="Aguardando links", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI Semibold", 8)
        )
        self.platform_label.pack(side="left")
        HoverButton(platform_bar, text="LIMPAR", compact=True, command=self.clear_urls).pack(side="right")

        output = Section(left, 2, "Destino", "PASTA LOCAL")
        output.pack(fill="x", pady=(14, 0))
        output.body.grid_columnconfigure(0, weight=1)
        self.output_entry = tk.Entry(
            output.body, textvariable=self.output_folder, bg=COLORS["white"], fg=COLORS["navy"],
            insertbackground=COLORS["water_dark"], relief="solid", bd=1, font=("Consolas", 9),
        )
        self.output_entry.grid(row=0, column=0, sticky="ew", ipady=7)
        HoverButton(output.body, text="ESCOLHER", command=self.choose_output_folder).grid(row=0, column=1, padx=(8, 0))
        HoverButton(output.body, text="ABRIR", command=self.open_output_folder).grid(row=0, column=2, padx=(8, 0))

        options = Section(right, 3, "Qualidade e formato", "VÍDEO / ÁUDIO")
        options.pack(fill="x")
        tk.Label(options.body, text="O QUE BAIXAR", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8)).pack(anchor="w")
        mode_box = ttk.Combobox(
            options.body, textvariable=self.media_mode, state="readonly", style="Aqua.TCombobox",
            values=[VIDEO_MODE, AUDIO_MODE],
        )
        mode_box.pack(fill="x", pady=(5, 8))
        mode_box.bind("<<ComboboxSelected>>", self.update_output_mode)
        self.profile_label = tk.Label(
            options.body, text="QUALIDADE DO VÍDEO", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8)
        )
        self.profile_label.pack(anchor="w")
        self.quality_box = ttk.Combobox(
            options.body, textvariable=self.quality, state="readonly", style="Aqua.TCombobox",
            values=VIDEO_QUALITY_OPTIONS,
        )
        self.quality_box.pack(fill="x", pady=(5, 6))
        self.format_hint = tk.Label(
            options.body,
            text="O MP4 sempre inclui vídeo e áudio.",
            bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8),
            justify="left", wraplength=350,
        )
        self.format_hint.pack(anchor="w", pady=(0, 6))
        self.compatibility_check = ttk.Checkbutton(
            options.body, text="Compatibilidade máxima H.264 / AAC", variable=self.compatible_mp4, style="Aqua.TCheckbutton"
        )
        self.compatibility_check.pack(anchor="w", pady=1)
        ttk.Checkbutton(
            options.body, text="Incluir título e metadados", variable=self.embed_metadata, style="Aqua.TCheckbutton"
        ).pack(anchor="w", pady=1)
        ttk.Checkbutton(
            options.body, text="Tentar embutir capa", variable=self.embed_thumbnail, style="Aqua.TCheckbutton"
        ).pack(anchor="w", pady=1)

        transfer = Section(right, 4, "Transferência", "LOCAL")
        transfer.pack(fill="x", pady=(14, 0))
        button_row = tk.Frame(transfer.body, bg=COLORS["panel"])
        button_row.pack(fill="x")
        self.download_btn = HoverButton(button_row, text="▶  BAIXAR MP4", command=self.start_downloads, primary=True)
        self.download_btn.pack(side="left", fill="x", expand=True)
        self.stop_btn = HoverButton(button_row, text="■  PARAR", command=self.stop_downloads, danger=True, state="disabled")
        self.stop_btn.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(transfer.body, mode="determinate", maximum=100, style="Aqua.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(11, 3))
        progress_row = tk.Frame(transfer.body, bg=COLORS["panel"])
        progress_row.pack(fill="x")
        self.current_label = tk.Label(progress_row, text="0%", bg=COLORS["panel"], fg=COLORS["water_dark"], font=("Consolas", 8))
        self.current_label.pack(side="left")
        self.progress_label = tk.Label(progress_row, text="0 / 0 ITENS", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8))
        self.progress_label.pack(side="right")

        console = Section(right, 5, "Atividade", "SEM NUVEM")
        console.pack(fill="both", expand=True, pady=(14, 0))
        self.log_box = tk.Text(
            console.body, height=8, wrap="word", state="disabled", bg=COLORS["console"], fg="#b9f4ea",
            insertbackground=COLORS["white"], selectbackground=COLORS["water_dark"], bd=0,
            highlightthickness=0, font=("Consolas", 8), padx=9, pady=8,
        )
        self.log_box.pack(fill="both", expand=True)
        engine_row = tk.Frame(console.body, bg=COLORS["panel"])
        engine_row.pack(fill="x", pady=(8, 0))
        tk.Label(
            engine_row, text="Sem login, cookies, DRM ou bypass.", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 8)
        ).pack(side="left")
        self.update_btn = HoverButton(engine_row, text="ATUALIZAR MOTOR", compact=True, command=self.update_engine)
        self.update_btn.pack(side="right")

        footer = tk.Frame(self.root, bg=COLORS["navy"], height=27)
        footer.pack(fill="x")
        footer.pack_propagate(False)
        tk.Label(footer, text="  PROCESSAMENTO LOCAL", bg=COLORS["navy"], fg="#b9e9ef", font=("Consolas", 8)).pack(side="left", fill="y")
        tk.Label(footer, text="BAIXE SOMENTE CONTEÚDO SEU OU AUTORIZADO  ", bg=COLORS["navy"], fg="#b9e9ef", font=("Consolas", 8)).pack(side="right", fill="y")

        self.update_output_mode()
        self.log(f"{APP_NAME} {APP_VERSION} iniciado.")
        self.log("Cole links públicos e escolha vídeo completo ou somente áudio.")

    def update_output_mode(self, _event=None):
        audio_only = self.media_mode.get() == AUDIO_MODE
        if audio_only:
            self.profile_label.configure(text="FORMATO DO ÁUDIO")
            self.quality_box.configure(values=AUDIO_QUALITY_OPTIONS)
            if self.quality.get() not in AUDIO_QUALITY_OPTIONS:
                self.quality.set(AUDIO_QUALITY_OPTIONS[0])
            self.format_hint.configure(
                text="Original preserva a melhor faixa disponível. FLAC evita novas perdas, mas não recupera compressão da fonte."
            )
            self.compatibility_check.configure(state="disabled")
            self.download_btn.configure(text="♪  BAIXAR ÁUDIO")
        else:
            self.profile_label.configure(text="QUALIDADE DO VÍDEO")
            self.quality_box.configure(values=VIDEO_QUALITY_OPTIONS)
            if self.quality.get() not in VIDEO_QUALITY_OPTIONS:
                self.quality.set(VIDEO_QUALITY_OPTIONS[0])
            self.format_hint.configure(text="O MP4 sempre inclui vídeo e áudio.")
            self.compatibility_check.configure(state="normal")
            self.download_btn.configure(text="▶  BAIXAR MP4")

    def post_ui(self, action, *args):
        self.ui_queue.put((action, args))

    def process_ui_queue(self):
        try:
            while True:
                action, args = self.ui_queue.get_nowait()
                if action == "log":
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
            self.log(f"JavaScript {self.js_runtime} ativo para compatibilidade completa com YouTube.")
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
            os.startfile(folder)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Não foi possível abrir a pasta.\n\n{exc}")

    def get_urls(self):
        raw = self.url_text.get("1.0", "end").strip()
        return [line.strip() for line in raw.splitlines() if line.strip()]

    def get_format_selector(self):
        if self.media_mode.get() == AUDIO_MODE:
            return "bestaudio/best"
        selected = self.quality.get()
        if selected == "Até 1080p":
            return "bv*[height<=1080]+ba/b[height<=1080]"
        if selected == "Até 720p":
            return "bv*[height<=720]+ba/b[height<=720]"
        if selected == "Arquivo menor":
            return "worstvideo*+worstaudio/worst"
        return "bv*+ba/b"

    def get_audio_format(self):
        selected = self.quality.get()
        if selected == "FLAC (sem perdas adicionais)":
            return "flac"
        if selected == "MP3 (qualidade máxima)":
            return "mp3"
        if selected == "M4A (mais compatível)":
            return "m4a"
        return "best"

    def start_downloads(self):
        if self.is_running:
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
        if not all(os.path.exists(path) for path in (self.ytdlp_path, self.ffmpeg_path, self.ffprobe_path)):
            messagebox.showerror(APP_TITLE, "O motor de download ou o FFmpeg não foi encontrado.")
            return

        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Não foi possível criar a pasta de saída.\n\n{exc}")
            return

        self.is_running = True
        self.items_done = 0
        self.items_total = len(urls)
        self.download_btn.configure(state="disabled")
        self.update_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress["value"] = 0
        self.current_label.configure(text="0%")
        self.progress_label.configure(text=f"0 / {len(urls)} ITENS")
        self.status_label.configure(text="TRANSFERINDO")
        self.status_dot.configure(fg=COLORS["water"])

        settings = (
            self.media_mode.get(), self.get_format_selector(), self.get_audio_format(), self.compatible_mp4.get(),
            self.embed_metadata.get(), self.embed_thumbnail.get(),
        )
        threading.Thread(target=self.download_all, args=(urls, out_dir, *settings), daemon=True).start()

    def stop_downloads(self):
        self.is_running = False
        process = self.current_process
        if process and process.poll() is None:
            try:
                process.terminate()
                self.log("Parando a transferência atual...")
            except OSError as exc:
                self.log(f"Não foi possível parar: {exc}")

    def download_all(self, urls, out_dir, media_mode, format_selector, audio_format, compatible_mp4, embed_metadata, embed_thumbnail):
        completed = 0
        failed = 0
        self.post_ui("log", f"Fila iniciada: {len(urls)} item(ns).")
        for index, url in enumerate(urls, start=1):
            if not self.is_running:
                break
            self.post_ui("log", f"[{index}/{len(urls)}] {platform_for(url)}")
            try:
                self.download_one(
                    url, out_dir, media_mode, format_selector, audio_format,
                    compatible_mp4, embed_metadata, embed_thumbnail,
                )
                completed += 1
            except Exception as exc:
                failed += 1
                self.post_ui("log", self.friendly_error(str(exc)))
            self.post_ui("item_done", index)
            self.post_ui("item_progress", 0.0)
        was_stopped = not self.is_running
        self.current_process = None
        self.is_running = False
        self.post_ui("finished", completed, failed, was_stopped)

    def set_item_progress(self, percent):
        self.progress["value"] = max(0.0, min(100.0, percent))
        self.current_label.configure(text=f"{percent:.1f}%")

    def finish_downloads(self, completed, failed, was_stopped):
        self.download_btn.configure(state="normal")
        self.update_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.status_label.configure(text="PRONTO")
        self.status_dot.configure(fg=COLORS["success"] if failed == 0 else COLORS["danger"])
        if was_stopped:
            self.log("Fila interrompida.")
        else:
            self.progress["value"] = 100
            self.current_label.configure(text="100%")
            self.log(f"Fila concluída: {completed} pronto(s), {failed} falha(s).")

    def download_one(
        self, url, out_dir, media_mode, format_selector, audio_format,
        compatible_mp4, embed_metadata, embed_thumbnail,
    ):
        audio_only = media_mode == AUDIO_MODE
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
            cmd.extend(["--js-runtimes", self.js_runtime])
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
        cmd.append(url)

        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = subprocess.CREATE_NO_WINDOW

        self.current_process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", startupinfo=startupinfo, creationflags=creationflags,
        )
        error_lines = []
        for raw_line in self.current_process.stdout:
            line = raw_line.strip()
            if not line:
                continue
            match = re.search(r"\[download\]\s+([\d.]+)%", line)
            if match:
                self.post_ui("item_progress", float(match.group(1)))
                continue
            if "Destination:" in line:
                self.post_ui("log", "Baixando a melhor faixa de áudio..." if audio_only else "Baixando mídia...")
            elif line.startswith("[ExtractAudio]"):
                self.post_ui("log", "Preparando o arquivo de áudio...")
            elif not audio_only and (line.startswith("[Merger]") or line.startswith("[VideoRemuxer]")):
                self.post_ui("log", "Finalizando MP4 com FFmpeg...")
            elif line.startswith("[Metadata]") or line.startswith("[EmbedThumbnail]"):
                self.post_ui("log", "Incluindo metadados...")
            elif "has already been downloaded" in line:
                self.post_ui("log", "Arquivo já existe; nada foi sobrescrito.")
            elif line.startswith("ERROR:"):
                error_lines.append(line)

        return_code = self.current_process.wait()
        if return_code != 0 and self.is_running:
            detail = error_lines[-1] if error_lines else f"código {return_code}"
            raise RuntimeError(detail)
        if return_code == 0:
            self.post_ui("item_progress", 100.0)
            self.post_ui("log", "Áudio pronto." if audio_only else "MP4 pronto.")

    @staticmethod
    def friendly_error(detail):
        lower = detail.lower()
        if "login" in lower or "sign in" in lower or "cookies" in lower:
            return "Este conteúdo exige login/cookies. O AquaLink aceita apenas mídia pública."
        if "private" in lower:
            return "Este conteúdo é privado e não pode ser baixado."
        if "drm" in lower:
            return "Este conteúdo usa DRM e não é compatível."
        if "unsupported url" in lower:
            return "Este link ainda não é suportado pelo motor atual."
        if "video unavailable" in lower or "not available" in lower:
            return "O vídeo não está disponível publicamente."
        cleaned = re.sub(r"^ERROR:\s*", "", detail, flags=re.IGNORECASE)
        return f"Falha: {cleaned[:260]}"

    def update_engine(self):
        if self.is_running:
            return
        self.update_btn.configure(state="disabled")
        self.download_btn.configure(state="disabled")
        self.status_label.configure(text="ATUALIZANDO MOTOR")
        self.status_dot.configure(fg=COLORS["water"])
        self.log("Consultando a versão oficial do yt-dlp...")
        threading.Thread(target=self.update_engine_worker, daemon=True).start()

    def update_engine_worker(self):
        temp_path = None
        try:
            request = urllib.request.Request(YTDLP_SUMS_URL, headers={"User-Agent": f"AquaLink/{APP_VERSION}"})
            with urllib.request.urlopen(request, timeout=30) as response:
                sums = response.read().decode("utf-8", errors="replace")
            expected = None
            for line in sums.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[-1].lstrip("*") == "yt-dlp.exe":
                    expected = parts[0].lower()
                    break
            if not expected or not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise RuntimeError("checksum oficial não encontrado")

            target = os.path.join(managed_bin_dir(), "yt-dlp.exe")
            fd, temp_path = tempfile.mkstemp(prefix="yt-dlp-", suffix=".exe", dir=managed_bin_dir())
            os.close(fd)
            request = urllib.request.Request(YTDLP_DOWNLOAD_URL, headers={"User-Agent": f"AquaLink/{APP_VERSION}"})
            with urllib.request.urlopen(request, timeout=120) as response, open(temp_path, "wb") as output:
                shutil.copyfileobj(response, output)
            digest = hashlib.sha256(Path(temp_path).read_bytes()).hexdigest().lower()
            if digest != expected:
                raise RuntimeError("o arquivo baixado não passou na verificação SHA-256")
            os.replace(temp_path, target)
            temp_path = None
            self.ytdlp_path = target
            version = self.binary_version(target)
            self.post_ui("engine_updated", True, version)
        except Exception as exc:
            self.post_ui("engine_updated", False, str(exc))
        finally:
            if temp_path:
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

    def finish_engine_update(self, success, detail):
        self.update_btn.configure(state="normal")
        self.download_btn.configure(state="normal")
        self.status_label.configure(text="PRONTO" if success else "FALHA NA ATUALIZAÇÃO")
        self.status_dot.configure(fg=COLORS["success"] if success else COLORS["danger"])
        if success:
            self.engine_label.configure(text=f"APP {APP_VERSION}  •  MOTOR {detail}")
            self.log(f"Motor atualizado e verificado: {detail}.")
        else:
            self.log(f"Não foi possível atualizar o motor: {detail}")


def main():
    root = tk.Tk()
    DownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
