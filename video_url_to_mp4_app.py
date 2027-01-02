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
from aqua_theme import LIGHT, DARK, load_theme, save_theme
from aqua_ui import BODY, SMALL, ActionBar, ActivityLog, AutoScrollbar, Header, Kit, plural
from download_errors import friendly_error as describe_download_error
from engine_support import detect_js_runtime, ensure_managed_engine, download_official_engine
from browser_media import browser_candidates, find_chromium
from browser_session import SESSION_OPTIONS, session_arguments
from reddit_support import allow_silent, find_public_video, is_reddit_url
from window_chrome import apply_window_chrome
from startup_support import start_startup_worker
from platform_support import (app_data_dir, find_tool, process_group_options,
                              restore_child_environment, terminate_tree)

APP_STARTED_AT = time.perf_counter()


APP_NAME = "AquaLink"
APP_VERSION = "8.0.0"
APP_TITLE = APP_NAME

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
    ("X", ("x.com", "twitter.com")),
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


class DownloaderApp:
    def __init__(self, root, show_ui=True):
        self.started_at = time.perf_counter()
        self.show_ui = show_ui
        self.root = root
        self.root.withdraw()
        self.root.title(APP_TITLE)
        app_icon = tk.PhotoImage(master=self.root, file=bundled_path("aqualink.png"))
        self.header_icon = app_icon.subsample(2, 2)
        try:
            self.root.iconbitmap(default=bundled_path("aqualink.ico"))
        except tk.TclError:
            self.root.iconphoto(True, app_icon)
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

        self.problem = ""
        self.theme_name = load_theme()
        COLORS.update(LIGHT if self.theme_name == "light" else DARK)
        self.kit = Kit(self.root, COLORS)
        self.build_ui()
        self.fit_window()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Map>", self._on_map, add="+")
        self.root.update_idletasks()
        apply_window_chrome(self.root, COLORS, self.theme_name == "dark")
        self.root.after(60, self.process_ui_queue)
        self.root.after_idle(self.show_window)

    def fit_window(self):
        """Never let the window get smaller than what its tabs need."""
        self.root.update_idletasks()
        screen = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        least = (min(max(1000, self.root.winfo_reqwidth()), screen[0] - 40),
                 min(self.root.winfo_reqheight(), screen[1] - 80))
        width, height = (max(small, min(wanted, room)) for small, wanted, room in
                         zip(least, (self.kit.px(1120), self.kit.px(780)), (screen[0] - 60, screen[1] - 90)))
        self.root.minsize(*least)
        self.root.geometry(f"{width}x{height}+{(screen[0] - width) // 2}+{max(0, (screen[1] - height) // 2 - 20)}")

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
            self.show_engine(result.engine_version or "indisponível")
            if result.missing:
                self.log("Ferramentas não encontradas: " + ", ".join(result.missing) + ". Reinstale o AquaLink.")
            elif not self.js_runtime:
                self.log("Node.js não encontrado. Alguns formatos do YouTube podem faltar.")
        else:
            self.log(f"Não foi possível preparar o motor de download: {error}")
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

    def build_ui(self):
        kit = self.kit
        kit.paint(self.root, bg="bg")
        self.header = Header(kit, self.root, self.header_icon)
        self.header.pack(fill="x")
        footer = kit.frame(self.root, padx=kit.px(16), pady=kit.px(6))
        footer.pack(side="bottom", fill="x")
        self.engine_label = kit.label(footer, f"{APP_NAME} {APP_VERSION}", "muted", SMALL)
        self.engine_label.pack(side="left")
        self.theme_btn = kit.button(footer, "", self.toggle_theme)
        self.theme_btn.pack(side="right")
        self.update_btn = kit.button(footer, "Atualizar motor", self.update_engine)
        self.update_btn.pack(side="right", padx=kit.px(8))
        self.notebook = ttk.Notebook(self.root, style="Aqua.TNotebook")
        self.notebook.pack(fill="both", expand=True)
        self.build_download_ui(kit.page(self.notebook, "Baixar mídia"))
        tools = (self.ffmpeg_path, self.ffprobe_path, self.refresh_status)
        self.converter = ConverterPanel(self.notebook, kit, *tools)
        self.gif_creator = GifPanel(self.notebook, kit, *tools)
        self.compressor = CompressionPanel(self.notebook, kit, *tools)
        for number in range(4):
            self.root.bind(f"<Control-Key-{number + 1}>", lambda _event, tab=number: self.notebook.select(tab))
        self.update_output_mode()
        self.set_theme(self.theme_name, persist=False)
        self.refresh_platforms()
        self.refresh_status()

    def toggle_theme(self):
        self.set_theme("light" if self.theme_name == "dark" else "dark")

    def set_theme(self, name, persist=True):
        if name not in ("light", "dark"):
            return
        COLORS.update(LIGHT if name == "light" else DARK)
        self.theme_name = name
        self.kit.restyle()
        self.header.redraw()
        self.theme_btn.configure(text="Tema claro" if name == "dark" else "Tema escuro")
        apply_window_chrome(self.root, COLORS, name == "dark")
        if persist and not save_theme(name):
            self.log("Não foi possível salvar a escolha do tema.")

    def show_engine(self, version):
        self.engine_label.configure(text=f"{APP_NAME} {APP_VERSION} · Motor yt-dlp {version}")

    def build_download_ui(self, page):
        kit, gap = self.kit, self.kit.px(8)
        source = kit.task_panel(page, "Links, um por linha")
        self.clear_btn = kit.button(source.head, "Limpar", self.clear_urls)
        self.clear_btn.pack(side="right")
        self.paste_btn = kit.button(source.head, "Colar", self.paste_urls)
        self.paste_btn.pack(side="right", padx=gap)
        holder = kit.frame(source)
        holder.grid(row=1, column=0, sticky="nsew")
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.url_text = tk.Text(holder, height=7, width=40, wrap="word", undo=True, bd=0, highlightthickness=1, font=BODY,
                                padx=kit.px(10), pady=kit.px(8))
        kit.paint(self.url_text, bg="field", fg="text", insertbackground="accent", selectbackground="selection",
                  selectforeground="text", highlightbackground="line", highlightcolor="accent")
        self.url_text.grid(row=0, column=0, sticky="nsew")
        scroll = AutoScrollbar(holder, orient="vertical", command=self.url_text.yview, style="Aqua.Vertical.TScrollbar")
        scroll.grid(row=0, column=1, sticky="ns")
        self.url_text.configure(yscrollcommand=scroll.set)
        # Tab leaves the field; links never contain one.
        self.url_text.bind("<Tab>", lambda event: (event.widget.tk_focusNext().focus_set(), "break")[1])
        self.url_text.bind("<<Modified>>", self._urls_modified)
        self.url_empty = kit.label(self.url_text, "YouTube, TikTok, Instagram, X, Reddit e outros sites", "muted", bg="field", cursor="xterm")
        self.url_empty.bind("<Button-1>", lambda _event: self.url_text.focus_set())
        self.activity = ActivityLog(kit, source, 2)
        self.log_box = self.activity.text

        options = kit.options_panel(page, "Formato")
        self.mode_box = kit.field(options, 1, "Baixar", kit.combo(options, self.media_mode, (VIDEO_MODE, VIDEO_ONLY_MODE, AUDIO_MODE)))
        self.mode_box.bind("<<ComboboxSelected>>", self.update_output_mode, add="+")
        self.quality_box = kit.field(options, 3, "Qualidade", kit.combo(options, self.quality, VIDEO_QUALITY_OPTIONS))
        self.compatibility_check = kit.check(options, "Priorizar H.264 e AAC", self.compatible_mp4)
        self.metadata_check = kit.check(options, "Incluir título e metadados", self.embed_metadata)
        self.thumbnail_check = kit.check(options, "Incluir capa", self.embed_thumbnail)
        for row, check in enumerate((self.compatibility_check, self.metadata_check, self.thumbnail_check), 5):
            check.grid(row=row, column=0, sticky="w", pady=(0, kit.px(2)))
        session = kit.frame(options)
        session.grid(row=8, column=0, sticky="ew", pady=(kit.px(14), 0))
        session.columnconfigure(0, weight=1)
        kit.label(session, "Sessão do navegador", "muted", SMALL).grid(row=0, column=0, sticky="w", pady=(0, kit.px(3)))
        self.session_box = kit.combo(session, self.session_choice, tuple(SESSION_OPTIONS))
        self.session_box.grid(row=1, column=0, sticky="ew")
        self.session_box.bind("<<ComboboxSelected>>", self.select_session, add="+")
        kit.button(session, "Ajuda", self.session_help).grid(row=1, column=1, padx=(gap, 0))
        self.session_hint = kit.wrapped(session, fg="muted", font=SMALL)
        self.session_hint.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(kit.px(4), 0))
        self.session_file_btn = kit.button(session, "Trocar arquivo…", self.choose_cookie_file)
        self.session_file_btn.grid(row=3, column=0, sticky="w", pady=(kit.px(6), 0))
        self.select_session()

        self.bar = ActionBar(kit, page, os.path.join(os.path.expanduser("~"), "Downloads"), "Baixar",
                             self.start_downloads, self.stop_downloads)
        self.download_btn = self.bar.start_button

    def refresh_status(self):
        """Header: work in progress first, then unresolved failures."""
        if not hasattr(self, "compressor"):
            return
        working = [text for active, text in (
            (self.startup_pending, "Preparando"), (self.engine_updating, "Atualizando motor"),
            (self.is_running, "Baixando"), (self.converter.is_running, "Convertendo"),
            (self.gif_creator.is_running, "Criando GIF"), (self.compressor.is_running, "Comprimindo")) if active]
        problems = [tab.problem for tab in (self, self.converter, self.gif_creator, self.compressor) if tab.problem]
        if working:
            self.header.say(" · ".join(working), "accent")
        elif not self.startup_ready:
            self.header.say("Reinstale o AquaLink", "danger")
        elif problems:
            self.header.say(problems[0], "danger")
        else:
            self.header.say("Pronto", "success")
        idle = not (self.is_running or self.engine_updating or self.startup_pending)
        self.update_btn.configure(state="normal" if idle else "disabled")
        self.bar.set_busy(self.is_running, bool(idle and self.startup_ready and self.get_urls()))
        if self.download_cancel.is_set():
            self.bar.stop_button.configure(state="disabled")
        self.session_box.configure(state="disabled" if self.is_running else "readonly")
        self.session_file_btn.configure(state="disabled" if self.is_running else "normal")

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
        if self.closing:
            return
        if (self.is_running or self.converter.is_running or self.gif_creator.is_running
                or self.compressor.is_running) and not messagebox.askyesno(
                    APP_NAME, "Há uma tarefa em andamento. Cancelar e fechar?", icon="warning", default="no"):
            return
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
        choices = AUDIO_QUALITY_OPTIONS if audio_only else VIDEO_QUALITY_OPTIONS
        self.quality_box.configure(values=choices)
        if self.quality.get() not in choices:
            self.quality.set(choices[0])
        self.compatibility_check.configure(state="disabled" if audio_only else "normal")
        self.thumbnail_check.configure(state="disabled" if self.media_mode.get() == VIDEO_ONLY_MODE else "normal")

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
                elif action == "engine_updated":
                    self.finish_engine_update(*args)
                elif action == "finished":
                    self.finish_downloads(*args)
        except queue.Empty:
            pass
        self.root.after(60, self.process_ui_queue)

    def log(self, message):
        self.activity.add(message)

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

    def _urls_modified(self, _event=None):
        if self.url_text.edit_modified():
            self.url_text.edit_modified(False)
            self.refresh_platforms()

    def refresh_platforms(self):
        """The link list was edited: say what was recognized."""
        if self.url_text.get("1.0", "end-1c"):
            self.url_empty.place_forget()
        else:
            self.url_empty.place(x=self.kit.px(10), y=self.kit.px(8))
        if self.is_running:
            return
        urls = self.get_urls()
        valid = [url for url in urls if valid_public_url(url)]
        invalid = len(urls) - len(valid)
        self.problem = ""
        self.bar.progress_var.set(0)
        self.clear_btn.configure(state="normal" if urls else "disabled")
        self.download_btn.configure(text=f"Baixar {len(urls)} links" if len(urls) > 1 else "Baixar")
        if invalid:
            self.bar.say(f"{plural(invalid, 'link inválido', 'links inválidos')}. Use endereços com http:// ou https://.", "danger")
        elif urls:
            self.bar.say(f"{plural(len(urls), 'link', 'links')}: " + ", ".join(dict.fromkeys(map(platform_for, urls))))
        else:
            self.bar.say("Nenhum link na lista")
        self.refresh_status()

    def clear_urls(self):
        self.url_text.delete("1.0", "end")

    def select_session(self, _event=None):
        choice = self.session_choice.get()
        from_file = SESSION_OPTIONS.get(choice) == "file"
        if from_file and not self.cookie_file:
            self.choose_cookie_file()
            return
        if from_file:
            self.session_file_btn.grid()
            hint = os.path.basename(self.cookie_file)
        else:
            self.session_file_btn.grid_remove()
            hint = ("Use só se o site pedir login ou verificação." if choice == "Sem sessão"
                    else f"Feche o {choice} antes de baixar.")
        self.session_hint.configure(text=hint)

    def choose_cookie_file(self):
        if self.is_running:
            return
        filename = filedialog.askopenfilename(title="Escolher cookies.txt",
                                              filetypes=[("Cookies Netscape", "*.txt"), ("Todos os arquivos", "*.*")])
        if filename:
            self.cookie_file = filename
            self.session_choice.set("Arquivo cookies.txt")
        elif not self.cookie_file and self.session_choice.get() == "Arquivo cookies.txt":
            self.session_choice.set("Sem sessão")
        self.select_session()

    def session_help(self):
        messagebox.showinfo("Sessão do navegador",
                            "Alguns sites pedem login ou verificação, mesmo em vídeos públicos.\n\n"
                            "Escolha o navegador em que você já entrou no site e feche-o por completo antes de baixar.\n\n"
                            "Se não funcionar, exporte os cookies do site no formato Netscape e escolha Arquivo cookies.txt. "
                            "Esse arquivo dá acesso à sua conta: não o compartilhe.\n\n"
                            "A escolha vale até fechar o AquaLink.")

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
        if not urls:
            return
        if invalid:
            messagebox.showwarning(APP_TITLE, "Há links inválidos. Use um endereço http:// ou https:// por linha.")
            return
        out_dir = self.bar.folder()
        if out_dir is None:
            return
        session = SESSION_OPTIONS.get(self.session_choice.get())
        if session == "file" and (not self.cookie_file or not os.path.isfile(self.cookie_file)):
            messagebox.showwarning(APP_TITLE, "Escolha o arquivo cookies.txt antes de baixar.")
            return
        if not all(os.path.exists(path) for path in (self.ytdlp_path, self.ffmpeg_path, self.ffprobe_path)):
            messagebox.showerror(APP_TITLE, "O motor de download ou o FFmpeg não foi encontrado. Reinstale o AquaLink.")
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
        self.problem = ""
        self.bar.progress_var.set(0)
        self.bar.say("Preparando…")
        self.refresh_status()

        settings = (
            self.media_mode.get(), self.get_format_selector(), self.get_audio_format(), self.compatible_mp4.get(),
            self.embed_metadata.get(), self.embed_thumbnail.get(),
            session, self.cookie_file,
        )
        threading.Thread(target=self.download_all, args=(urls, out_dir, *settings), daemon=True).start()

    def stop_downloads(self):
        if not self.is_running:
            return
        self.download_cancel.set()
        self.bar.stop_button.configure(state="disabled")
        self.bar.say("Parando…")
        process = self.current_process
        if process and process.poll() is None:
            try:
                if os.name == "nt":
                    threading.Thread(target=subprocess.run, args=(["taskkill", "/PID", str(process.pid), "/T", "/F"],),
                                     kwargs={"capture_output": True, "creationflags": subprocess.CREATE_NO_WINDOW}, daemon=True).start()
                else:
                    terminate_tree(process)
            except OSError as exc:
                self.log(f"Não foi possível parar: {exc}")

    def download_all(self, urls, out_dir, media_mode, format_selector, audio_format, compatible_mp4, embed_metadata, embed_thumbnail, session=None, cookie_file=None):
        completed = 0
        failed = 0
        for index, url in enumerate(urls, start=1):
            if self.download_cancel.is_set():
                break
            self.post_ui("log", f"{index} de {len(urls)}: {platform_for(url)}")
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
        self.bar.progress_var.set(max(0.0, min(100.0, percent)))
        if self.is_running and not self.download_cancel.is_set():
            self.bar.say(f"Baixando {min(self.items_done + 1, self.items_total)} de {self.items_total} · {percent:.0f}%")

    def finish_downloads(self, completed, failed, was_stopped):
        self.is_running = False
        self.download_cancel.clear()
        self.refresh_platforms()
        result = plural(completed, "download pronto", "downloads prontos")
        if was_stopped:
            result = f"Interrompido · {result}"
        if failed:
            result += f" · {plural(failed, 'falhou', 'falharam')}"
            self.problem = plural(failed, "download falhou", "downloads falharam")
        self.bar.progress_var.set(100 if completed and not was_stopped else 0)
        self.bar.say(result, "danger" if failed else "text" if was_stopped else "success")
        self.refresh_status()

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
            self.post_ui("log", "O vídeo sem áudio já existe. Nada foi substituído.")
            return
        clean = os.path.join(os.path.dirname(source), "aqualink-video-final.mp4")
        cmd = [self.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-i", source,
               "-map", "0:v:0", "-map_metadata", "0", "-c:v", "copy", "-an", "-sn", "-dn",
               "-movflags", "+faststart", clean]
        self.post_ui("log", "Preparando MP4 sem faixa de áudio…")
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
            self.post_ui("log", "O vídeo sem áudio já existe. Nada foi substituído.")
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
                self.post_ui("log", "O vídeo sem áudio já existe. Nada foi substituído.")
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
                self.post_ui("log", "Baixando o áudio…" if audio_only else "Baixando…")
            elif line.startswith("[ExtractAudio]"):
                self.post_ui("log", "Preparando o arquivo de áudio…")
            elif not audio_only and (line.startswith("[Merger]") or line.startswith("[VideoRemuxer]")):
                self.post_ui("log", "Finalizando o MP4…")
            elif line.startswith("[Metadata]") or line.startswith("[EmbedThumbnail]"):
                self.post_ui("log", "Incluindo metadados…")
            elif "has already been downloaded" in line:
                transfer_started = True
                self.post_ui("log", "O arquivo já existe. Nada foi substituído.")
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
        self.engine_updating, self.problem = True, ""
        self.refresh_status()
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
            self.show_engine(detail)
            self.log(f"Motor atualizado: {detail}.")
        else:
            self.problem = "Motor não atualizado"
            self.log(f"Não foi possível atualizar o motor: {detail}")
        self.refresh_status()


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
