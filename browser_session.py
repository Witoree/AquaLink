"""Explicit, per-download authentication without retaining cookie files."""
from contextlib import contextmanager
from pathlib import Path
import shutil
import tempfile

SESSION_OPTIONS = {
    "Sem sessão": None,
    "Brave": "brave",
    "Chrome": "chrome",
    "Edge": "edge",
    "Firefox": "firefox",
    "Arquivo cookies.txt": "file",
}


@contextmanager
def session_arguments(session=None, cookie_file=None):
    if session is None:
        yield []
    elif session in {"brave", "chrome", "edge", "firefox"}:
        yield ["--cookies-from-browser", session]
    elif session == "file":
        if not cookie_file or not Path(cookie_file).is_file():
            raise ValueError("Selecione um arquivo cookies.txt válido em Sessão do navegador.")
        # yt-dlp may rewrite its cookie jar. Keep the user's exported file intact
        # and remove our private working copy even when the download fails.
        with tempfile.TemporaryDirectory(prefix="aqualink-session-") as folder:
            temporary = Path(folder) / "cookies.txt"
            shutil.copyfile(cookie_file, temporary)
            yield ["--cookies", str(temporary)]
    else:
        raise ValueError("Sessão de navegador não reconhecida.")
