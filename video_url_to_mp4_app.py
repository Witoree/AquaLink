import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_TITLE = "AQUA//LINK - Video to MP4"


COLORS = {
    "bg": "#dcecf2",
    "panel": "#edf7fa",
    "panel_alt": "#d5e8ef",
    "white": "#f8fdff",
    "line": "#9dbbc7",
    "line_bright": "#66d7ed",
    "navy": "#17334a",
    "blue": "#167ca6",
    "cyan": "#13afd0",
    "cyan_dark": "#08718f",
    "muted": "#607d8b",
    "success": "#2d9e8f",
    "danger": "#c74b62",
}


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource_path(name):
    if hasattr(sys, "_MEIPASS"):
        candidate = os.path.join(sys._MEIPASS, name)
        if os.path.exists(candidate):
            return candidate

    candidate = os.path.join(app_dir(), name)
    if os.path.exists(candidate):
        return candidate
    return name


def binary_name(name):
    if os.name == "nt" and not name.lower().endswith(".exe"):
        return name + ".exe"
    return name


class AquaButton(tk.Button):
    def __init__(self, master, *, primary=False, danger=False, **kwargs):
        self.primary = primary
        self.danger = danger
        if danger:
            bg, fg, active = COLORS["white"], COLORS["danger"], "#f8dce3"
        elif primary:
            bg, fg, active = COLORS["cyan"], COLORS["white"], COLORS["blue"]
        else:
            bg, fg, active = COLORS["white"], COLORS["navy"], "#d8f5fb"

        super().__init__(
            master,
            bg=bg,
            fg=fg,
            activebackground=active,
            activeforeground=fg,
            disabledforeground="#91a5ad",
            bd=1,
            relief="solid",
            highlightthickness=0,
            cursor="hand2",
            font=("Segoe UI Semibold", 9),
            padx=16,
            pady=8,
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
    def __init__(self, master, number, title, **kwargs):
        super().__init__(
            master,
            bg=COLORS["panel"],
            highlightbackground=COLORS["line"],
            highlightthickness=1,
            bd=0,
            **kwargs,
        )
        head = tk.Frame(self, bg=COLORS["panel_alt"], height=32)
        head.pack(fill="x")
        head.pack_propagate(False)

        tk.Label(
            head,
            text=f"  {number:02d}",
            bg=COLORS["cyan_dark"],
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
        tk.Label(
            head,
            text="CONNECTED  //",
            bg=COLORS["panel_alt"],
            fg=COLORS["cyan_dark"],
            font=("Consolas", 8),
            padx=10,
        ).pack(side="right", fill="y")

        self.body = tk.Frame(self, bg=COLORS["panel"], padx=12, pady=11)
        self.body.pack(fill="both", expand=True)


class DownloaderApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        app_icon = tk.PhotoImage(master=self.root, file=resource_path("aqualink.png"))
        self.header_icon = app_icon.subsample(2, 2)
        try:
            self.root.iconbitmap(default=resource_path("aqualink.ico"))
        except tk.TclError:
            self.root.iconphoto(True, app_icon)
        self.root.geometry("1040x760")
        self.root.minsize(900, 680)
        self.root.configure(bg=COLORS["bg"])

        self.output_folder = tk.StringVar(
            value=os.path.join(os.path.expanduser("~"), "Downloads")
        )
        self.quality = tk.StringVar(value="Melhor MP4 disponível")
        self.compatible_mp4 = tk.BooleanVar(value=True)
        self.embed_thumbnail = tk.BooleanVar(value=False)
        self.current_process = None
        self.is_running = False
        self.ui_queue = queue.Queue()

        self.ytdlp_path = resource_path(binary_name("yt-dlp"))
        self.ffmpeg_path = resource_path(binary_name("ffmpeg"))
        self.ffprobe_path = resource_path(binary_name("ffprobe"))

        self.configure_styles()
        self.build_ui()
        self.check_binaries()
        self.root.after(60, self.process_ui_queue)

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
            arrowcolor=COLORS["cyan_dark"],
            bordercolor=COLORS["line"],
            lightcolor=COLORS["line"],
            darkcolor=COLORS["line"],
            padding=6,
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
            background=COLORS["cyan"],
            bordercolor=COLORS["line"],
            lightcolor=COLORS["line_bright"],
            darkcolor=COLORS["blue"],
            thickness=12,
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
            indicatorcolor=[("selected", COLORS["cyan"])],
        )

    def build_ui(self):
        top = tk.Frame(self.root, bg=COLORS["white"], height=92)
        top.pack(fill="x")
        top.pack_propagate(False)

        mark = tk.Label(top, image=self.header_icon, bg=COLORS["white"], bd=0)
        mark.pack(side="left", padx=(19, 9), pady=10)

        title_box = tk.Frame(top, bg=COLORS["white"])
        title_box.pack(side="left", fill="y", pady=14)
        tk.Label(
            title_box,
            text="AQUA//LINK",
            bg=COLORS["white"],
            fg=COLORS["navy"],
            font=("Segoe UI Semibold", 22),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="MEDIA TRANSPORT TERMINAL  /  MP4 NODE",
            bg=COLORS["white"],
            fg=COLORS["blue"],
            font=("Consolas", 9),
        ).pack(anchor="w")

        status = tk.Frame(top, bg=COLORS["white"])
        status.pack(side="right", padx=24, pady=18)
        self.status_dot = tk.Label(status, text="●", bg=COLORS["white"], fg=COLORS["success"], font=("Segoe UI", 11))
        self.status_dot.grid(row=0, column=0, rowspan=2, padx=(0, 6))
        self.status_label = tk.Label(status, text="SYSTEM READY", bg=COLORS["white"], fg=COLORS["navy"], font=("Segoe UI Semibold", 9))
        self.status_label.grid(row=0, column=1, sticky="w")
        tk.Label(status, text="BUILD 2K.06 / LOCAL", bg=COLORS["white"], fg=COLORS["muted"], font=("Consolas", 8)).grid(row=1, column=1, sticky="w")

        accent = tk.Frame(self.root, bg=COLORS["cyan"], height=3)
        accent.pack(fill="x")

        shell = tk.Frame(self.root, bg=COLORS["bg"], padx=18, pady=15)
        shell.pack(fill="both", expand=True)
        shell.grid_columnconfigure(0, weight=3)
        shell.grid_columnconfigure(1, weight=2)
        shell.grid_rowconfigure(0, weight=1)

        left = tk.Frame(shell, bg=COLORS["bg"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        right = tk.Frame(shell, bg=COLORS["bg"])
        right.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

        source = Section(left, 1, "Source links")
        source.pack(fill="both", expand=True)
        tk.Label(
            source.body,
            text="Cole uma URL por linha",
            bg=COLORS["panel"],
            fg=COLORS["muted"],
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 6))

        text_wrap = tk.Frame(source.body, bg=COLORS["cyan"], padx=1, pady=1)
        text_wrap.pack(fill="both", expand=True)
        self.url_text = tk.Text(
            text_wrap,
            height=10,
            wrap="word",
            undo=True,
            bd=0,
            highlightthickness=0,
            bg=COLORS["white"],
            fg=COLORS["navy"],
            insertbackground=COLORS["cyan_dark"],
            selectbackground="#b9edf5",
            font=("Consolas", 10),
            padx=10,
            pady=10,
        )
        self.url_text.pack(fill="both", expand=True)

        output = Section(left, 2, "Output destination")
        output.pack(fill="x", pady=(14, 0))
        output.body.grid_columnconfigure(0, weight=1)
        self.output_entry = tk.Entry(
            output.body,
            textvariable=self.output_folder,
            bg=COLORS["white"],
            fg=COLORS["navy"],
            insertbackground=COLORS["cyan_dark"],
            relief="solid",
            bd=1,
            font=("Consolas", 9),
        )
        self.output_entry.grid(row=0, column=0, sticky="ew", ipady=7)
        AquaButton(output.body, text="BROWSE", command=self.choose_output_folder).grid(row=0, column=1, padx=(8, 0))

        options = Section(right, 3, "Encoding profile")
        options.pack(fill="x")
        tk.Label(options.body, text="FORMATO / QUALIDADE", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8)).pack(anchor="w")
        quality_box = ttk.Combobox(
            options.body,
            textvariable=self.quality,
            state="readonly",
            style="Aqua.TCombobox",
            values=[
                "Melhor MP4 disponível",
                "Até 1080p MP4",
                "Até 720p MP4",
                "Menor arquivo MP4",
            ],
        )
        quality_box.pack(fill="x", pady=(5, 10))
        ttk.Checkbutton(
            options.body,
            text="Forçar compatibilidade H.264 / AAC",
            variable=self.compatible_mp4,
            style="Aqua.TCheckbutton",
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            options.body,
            text="Tentar embutir thumbnail",
            variable=self.embed_thumbnail,
            style="Aqua.TCheckbutton",
        ).pack(anchor="w", pady=2)

        transfer = Section(right, 4, "Transfer control")
        transfer.pack(fill="x", pady=(14, 0))
        button_row = tk.Frame(transfer.body, bg=COLORS["panel"])
        button_row.pack(fill="x")
        self.download_btn = AquaButton(button_row, text="▶  START MP4", command=self.start_downloads, primary=True)
        self.download_btn.pack(side="left", fill="x", expand=True)
        self.stop_btn = AquaButton(button_row, text="■  STOP", command=self.stop_downloads, danger=True, state="disabled")
        self.stop_btn.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(transfer.body, mode="determinate", style="Aqua.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(12, 4))
        self.progress_label = tk.Label(transfer.body, text="0 / 0 TRANSFERS", bg=COLORS["panel"], fg=COLORS["muted"], font=("Consolas", 8))
        self.progress_label.pack(anchor="e")

        log_section = Section(right, 5, "System console")
        log_section.pack(fill="both", expand=True, pady=(14, 0))
        self.log_box = tk.Text(
            log_section.body,
            height=9,
            wrap="word",
            state="disabled",
            bg="#102d3b",
            fg="#a7ebee",
            insertbackground=COLORS["white"],
            selectbackground=COLORS["blue"],
            bd=0,
            highlightthickness=0,
            font=("Consolas", 8),
            padx=9,
            pady=8,
        )
        self.log_box.pack(fill="both", expand=True)

        footer = tk.Frame(self.root, bg=COLORS["navy"], height=25)
        footer.pack(fill="x")
        footer.pack_propagate(False)
        tk.Label(footer, text="  LOCAL PROCESSING CHANNEL", bg=COLORS["navy"], fg="#9bddea", font=("Consolas", 8)).pack(side="left", fill="y")
        tk.Label(footer, text="AUTHORIZED MEDIA ONLY  //  AQUA NETWORK  ", bg=COLORS["navy"], fg="#9bddea", font=("Consolas", 8)).pack(side="right", fill="y")

        self.log("AQUA//LINK initialized.")
        self.log("Cole uma URL por linha e pressione START MP4.")

    def post_ui(self, action, *args):
        self.ui_queue.put((action, args))

    def process_ui_queue(self):
        try:
            while True:
                action, args = self.ui_queue.get_nowait()
                if action == "log":
                    self.log(*args)
                elif action == "progress":
                    done, total = args
                    self.progress["value"] = done
                    self.progress_label.configure(text=f"{done} / {total} TRANSFERS")
                elif action == "finished":
                    self.finish_downloads()
        except queue.Empty:
            pass
        self.root.after(60, self.process_ui_queue)

    def log(self, msg):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"> {msg}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def check_binaries(self):
        missing = []
        for label, path in [
            ("yt-dlp", self.ytdlp_path),
            ("ffmpeg", self.ffmpeg_path),
            ("ffprobe", self.ffprobe_path),
        ]:
            if not os.path.exists(path) and path == binary_name(label):
                missing.append(label)

        if missing:
            self.log("WARNING: binários ausentes: " + ", ".join(missing))
            self.status_label.configure(text="CHECK BINARIES")
            self.status_dot.configure(fg=COLORS["danger"])
        else:
            self.log("yt-dlp / ffmpeg / ffprobe detected.")

    def choose_output_folder(self):
        folder = filedialog.askdirectory(title="Escolher pasta de saída")
        if folder:
            self.output_folder.set(folder)

    def get_urls(self):
        raw = self.url_text.get("1.0", "end").strip()
        return [line.strip() for line in raw.splitlines() if line.strip()]

    def get_format_selector(self):
        selected = self.quality.get()
        if selected == "Até 1080p MP4":
            return "bv*[ext=mp4][height<=1080]+ba[ext=m4a]/b[ext=mp4][height<=1080]/bv*[height<=1080]+ba/b[height<=1080]"
        if selected == "Até 720p MP4":
            return "bv*[ext=mp4][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]/bv*[height<=720]+ba/b[height<=720]"
        if selected == "Menor arquivo MP4":
            return "worst[ext=mp4]/worst"
        return "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"

    def start_downloads(self):
        if self.is_running:
            return

        urls = self.get_urls()
        out_dir = self.output_folder.get().strip()
        if not urls:
            messagebox.showwarning(APP_TITLE, "Cole pelo menos uma URL.")
            return
        if not out_dir:
            messagebox.showwarning(APP_TITLE, "Escolha uma pasta de saída.")
            return

        os.makedirs(out_dir, exist_ok=True)
        self.is_running = True
        self.download_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress["value"] = 0
        self.progress["maximum"] = len(urls)
        self.progress_label.configure(text=f"0 / {len(urls)} TRANSFERS")
        self.status_label.configure(text="TRANSFER ACTIVE")
        self.status_dot.configure(fg=COLORS["cyan"])

        format_selector = self.get_format_selector()
        compatible_mp4 = self.compatible_mp4.get()
        embed_thumbnail = self.embed_thumbnail.get()
        threading.Thread(
            target=self.download_all,
            args=(urls, out_dir, format_selector, compatible_mp4, embed_thumbnail),
            daemon=True,
        ).start()

    def stop_downloads(self):
        self.is_running = False
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.terminate()
                self.log("Stopping current process...")
            except Exception as exc:
                self.log(f"Stop error: {exc}")

    def download_all(
        self, urls, out_dir, format_selector, compatible_mp4, embed_thumbnail
    ):
        done = 0
        self.post_ui("log", "Transfer sequence started.")
        for url in urls:
            if not self.is_running:
                break
            try:
                self.download_one(
                    url,
                    out_dir,
                    format_selector,
                    compatible_mp4,
                    embed_thumbnail,
                )
            except Exception as exc:
                self.post_ui("log", f"ERROR: {exc}")
            done += 1
            self.post_ui("progress", done, len(urls))

        self.current_process = None
        self.is_running = False
        self.post_ui("finished")

    def finish_downloads(self):
        self.download_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.status_label.configure(text="SYSTEM READY")
        self.status_dot.configure(fg=COLORS["success"])
        self.log("Transfer sequence finished.")

    def download_one(
        self, url, out_dir, format_selector, compatible_mp4, embed_thumbnail
    ):
        self.post_ui("log", f"URL: {url}")
        output_template = os.path.join(out_dir, "%(title).180B [%(id)s].%(ext)s")
        ffmpeg_location = (
            os.path.dirname(self.ffmpeg_path)
            if os.path.exists(self.ffmpeg_path)
            else app_dir()
        )
        cmd = [
            self.ytdlp_path,
            "--no-playlist",
            "--windows-filenames",
            "--newline",
            "--progress",
            "-f",
            format_selector,
            "--merge-output-format",
            "mp4",
            "--ffmpeg-location",
            ffmpeg_location,
            "-o",
            output_template,
        ]
        if compatible_mp4:
            cmd.extend(["--recode-video", "mp4"])
        if embed_thumbnail:
            cmd.extend(["--embed-thumbnail"])
        cmd.append(url)

        startupinfo = None
        creationflags = 0
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = subprocess.CREATE_NO_WINDOW

        self.current_process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=startupinfo,
            creationflags=creationflags,
        )
        for line in self.current_process.stdout:
            line = line.strip()
            if not line:
                continue
            progress_match = re.search(r"\[download\]\s+([\d.]+)%", line)
            if progress_match:
                self.post_ui("log", f"download {progress_match.group(1)}%")
            elif not line.startswith("[download]") or "Destination" in line:
                self.post_ui("log", line)

        return_code = self.current_process.wait()
        if return_code != 0 and self.is_running:
            raise RuntimeError(f"yt-dlp terminou com erro. Código: {return_code}")
        if return_code == 0:
            self.post_ui("log", "MP4 ready.")


def main():
    root = tk.Tk()
    DownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
