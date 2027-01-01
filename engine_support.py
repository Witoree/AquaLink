"""Locate JavaScript runtimes and maintain a verified, local yt-dlp engine."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from platform_support import app_data_dir, engine_asset_name


NIGHTLY_API_URL = "https://api.github.com/repos/yt-dlp/yt-dlp-nightly-builds/releases/latest"
NIGHTLY_RELEASE_ROOT = "https://github.com/yt-dlp/yt-dlp-nightly-builds/releases"
_VERSION_PATTERN = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})(?:\.(\d+))?")
_MAX_ENGINE_BYTES = 512 * 1024 * 1024
_VERSION_CACHE = None
_VERSION_CACHE_LOCK = threading.RLock()
_MAX_CACHED_VERSIONS = 48


def _version_cache_path():
    return app_data_dir() / "cache" / "binary-versions.json"


def _file_fingerprint(executable):
    """A changed or moved executable must be checked again before reuse."""
    try:
        path = Path(executable).resolve()
        if not path.is_file():
            return None
        stat = path.stat()
        return os.path.normcase(str(path)), stat.st_mtime_ns, stat.st_size
    except (OSError, RuntimeError):
        return None


def _load_version_cache():
    global _VERSION_CACHE
    if _VERSION_CACHE is None:
        _VERSION_CACHE = {}
        try:
            path = _version_cache_path()
            if path.stat().st_size > 64 * 1024:
                return _VERSION_CACHE
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key, record in list(data.items())[-_MAX_CACHED_VERSIONS:]:
                    if (isinstance(key, str) and isinstance(record, list) and len(record) == 3
                            and isinstance(record[0], int) and isinstance(record[1], int)
                            and isinstance(record[2], str) and len(record[2]) <= 256):
                        _VERSION_CACHE[key] = record
        except (OSError, ValueError, TypeError):
            pass
    return _VERSION_CACHE


def _save_version_cache():
    """The optional cache never prevents startup or engine installation."""
    temporary = None
    try:
        path = _version_cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".versions-", suffix=".json", dir=str(path.parent))
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(_VERSION_CACHE, stream, ensure_ascii=False)
        os.replace(temporary, path)
    except OSError:
        pass
    finally:
        if temporary:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass


def _cached_command_version(executable, validate, *, force_refresh=False):
    """Cache successful probes only; a bad/missing binary is always retried."""
    fingerprint = _file_fingerprint(executable)
    if fingerprint is None:
        return None
    identity, modified, size = fingerprint
    with _VERSION_CACHE_LOCK:
        cache = _load_version_cache()
        record = cache.get(identity)
        if (not force_refresh and record and record[:2] == [modified, size]
                and validate(record[2])):
            return record[2]
        version = _command_version(executable)
        # A concurrent updater can replace the file while its version is read.
        # Do not associate that answer with the replacement's fingerprint.
        unchanged = _file_fingerprint(executable) == fingerprint
        if version and validate(version) and unchanged:
            cache.pop(identity, None)
            cache[identity] = [modified, size, version]
            while len(cache) > _MAX_CACHED_VERSIONS:
                cache.pop(next(iter(cache)))
            _save_version_cache()
            return version
        if identity in cache:
            cache.pop(identity)
            _save_version_cache()
        return version if unchanged and version and validate(version) else None


def _command_version(executable):
    try:
        result = subprocess.run(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _version_key(version):
    match = _VERSION_PATTERN.fullmatch(version or "")
    if not match:
        return None
    year, month, day = (int(value) for value in match.groups()[:3])
    try:
        date(year, month, day)
    except ValueError:
        return None
    return year, month, day, int(match.group(4) or 0)


def engine_version(executable, *, force_refresh=False):
    """Return a valid dated version; unchanged binaries need no child process."""
    return _cached_command_version(executable, _version_key, force_refresh=force_refresh)


def detect_js_runtime(bundled_dir=None):
    """Return yt-dlp's runtime:path syntax for a supported Deno or Node binary.

    An optional bundle directory is checked first. Absolute paths are retained
    so that a desktop shortcut does not depend on the launching shell's PATH.
    """
    directories = []
    if bundled_dir:
        directories.append(Path(bundled_dir))
    if getattr(sys, "_MEIPASS", None):
        directories.append(Path(sys._MEIPASS))
    directories.extend((Path(sys.executable).parent, Path(__file__).parent))
    candidates = []
    names = (("deno", "deno.exe"), ("node", "node.exe")) if os.name == "nt" else (
        ("deno", "deno"), ("node", "node"))
    for directory in directories:
        for runtime, filename in names:
            candidates.append((runtime, directory / filename))
            candidates.append((runtime, directory / "bin" / filename))
    for runtime, filename in names:
        executable = shutil.which(filename)
        if executable:
            candidates.append((runtime, Path(executable)))
    if os.name == "nt":
        for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            if os.environ.get(variable):
                candidates.append(("node", Path(os.environ[variable]) / "nodejs" / "node.exe"))
        if os.environ.get("LOCALAPPDATA"):
            candidates.append(("node", Path(os.environ["LOCALAPPDATA"]) / "Programs" / "nodejs" / "node.exe"))
        if os.environ.get("USERPROFILE"):
            candidates.append(("deno", Path(os.environ["USERPROFILE"]) / ".deno" / "bin" / "deno.exe"))
    visited = set()
    for runtime, candidate in candidates:
        try:
            candidate = candidate.resolve()
            identity = os.path.normcase(str(candidate))
            if identity in visited or not candidate.is_file():
                continue
        except (OSError, RuntimeError):
            continue
        visited.add(identity)
        pattern = r"^deno (\d+)\.(\d+)\.(\d+)(?:\s|$)" if runtime == "deno" else r"^v(\d+)\.(\d+)\.(\d+)$"
        minimum = (2, 3, 0) if runtime == "deno" else (22, 0, 0)
        def supported(version):
            match = re.match(pattern, version)
            return bool(match and tuple(map(int, match.groups())) >= minimum)
        if _cached_command_version(candidate, supported):
            return f"{runtime}:{candidate}"
    return None


def _new_stage(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".aqualink-engine-", suffix=".exe" if os.name == "nt" else "", dir=str(target.parent))
    os.close(descriptor)
    return Path(name)


def _remove_stage(stage):
    if stage is not None:
        try:
            stage.unlink(missing_ok=True)
        except OSError:
            pass


def ensure_managed_engine(bundled, target):
    """Install a newer bundled engine atomically, preserving usable fallbacks.

    A locked or unwritable managed copy never prevents using the bundle. A
    newer managed version is kept across upgrades and subsequent app launches.
    """
    bundled, target = Path(bundled), Path(target)
    managed_version = engine_version(target)
    bundled_version = engine_version(bundled)
    if managed_version and (not bundled_version or _version_key(managed_version) >= _version_key(bundled_version)):
        return str(target)
    if not bundled_version:
        raise RuntimeError("Nenhum motor yt-dlp válido está disponível.")
    if bundled.resolve() == target.resolve():
        return str(bundled)
    stage = None
    try:
        stage = _new_stage(target)
        shutil.copy2(bundled, stage)
        if engine_version(stage, force_refresh=True) != bundled_version:
            raise RuntimeError("A cópia do motor não passou na verificação.")
        # Another app instance may have updated it while the copy was staged.
        current_version = engine_version(target)
        if current_version and _version_key(current_version) >= _version_key(bundled_version):
            return str(target)
        os.replace(stage, target)
        return str(target)
    except (OSError, RuntimeError):
        # The bundle is known to be newer and executable here. Using the old
        # managed copy would reintroduce the failure this update fixes.
        return str(bundled)
    finally:
        _remove_stage(stage)


class _OfficialRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        # GitHub serves assets through its own signed object-storage URLs.
        if (parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port not in (None, 443)
                or parsed.hostname not in {"github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}):
            raise RuntimeError("O GitHub retornou um redirecionamento de download inesperado.")
        if parsed.hostname == "github.com" and parsed.path != urlparse(request.full_url).path:
            raise RuntimeError("O download tentou mudar a versão selecionada do motor.")
        if parsed.hostname == "api.github.com" and newurl != NIGHTLY_API_URL:
            raise RuntimeError("O endereço da versão oficial do motor é inválido.")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def _open_url(url, user_agent):
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/vnd.github+json" if url == NIGHTLY_API_URL else "application/octet-stream"})
    return urllib.request.build_opener(_OfficialRedirectHandler()).open(request, timeout=30)


def _read_url(url, user_agent, limit):
    with _open_url(url, user_agent) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError("A resposta da atualização excedeu o tamanho esperado.")
    return data


def _release_assets(release, engine):
    if not isinstance(release, dict) or release.get("draft"):
        raise RuntimeError("O GitHub não retornou uma versão oficial disponível.")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not _version_key(tag):
        raise RuntimeError("A identificação da versão oficial do motor é inválida.")
    expected_page = f"{NIGHTLY_RELEASE_ROOT}/tag/{tag}"
    if release.get("html_url") != expected_page:
        raise RuntimeError("A versão recebida não pertence ao repositório oficial do motor.")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise RuntimeError("A versão oficial não contém os arquivos necessários.")
    urls = {}
    for filename in (engine, "SHA2-256SUMS"):
        matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == filename]
        expected_url = f"{NIGHTLY_RELEASE_ROOT}/download/{tag}/{filename}"
        if len(matches) != 1 or matches[0].get("browser_download_url") != expected_url:
            raise RuntimeError("O endereço de download não corresponde à versão oficial selecionada.")
        urls[filename] = expected_url
    return tag, urls


def _expected_digest(checksums, engine):
    matches = []
    for line in checksums.decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?" + re.escape(engine), line.strip())
        if match:
            matches.append(match.group(1).lower())
    if len(matches) != 1:
        raise RuntimeError("Não foi possível obter a soma de verificação SHA256 do motor.")
    return matches[0]


def _download_asset(url, stage, user_agent):
    digest = hashlib.sha256()
    size = 0
    with _open_url(url, user_agent) as response, stage.open("wb") as output:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > _MAX_ENGINE_BYTES:
                raise RuntimeError("O download do motor excedeu o tamanho esperado.")
            output.write(chunk)
            digest.update(chunk)
        output.flush()
        os.fsync(output.fileno())
    return digest.hexdigest()


def download_official_engine(target, user_agent):
    """Download one official nightly release, verify it, and atomically install.

    The release API is resolved once. Both the binary and its checksum use
    that exact release tag, avoiding the moving/latest checksum race.
    """
    target = Path(target)
    engine = engine_asset_name()
    release = json.loads(_read_url(NIGHTLY_API_URL, user_agent, 4 * 1024 * 1024))
    tag, urls = _release_assets(release, engine)
    current_version = engine_version(target)
    if current_version and _version_key(current_version) >= _version_key(tag):
        return str(target), current_version
    checksum = _expected_digest(_read_url(urls["SHA2-256SUMS"], user_agent, 4 * 1024 * 1024), engine)
    stage = None
    try:
        stage = _new_stage(target)
        actual = _download_asset(urls[engine], stage, user_agent)
        if actual != checksum:
            raise RuntimeError("O SHA256 do motor baixado não corresponde ao arquivo oficial.")
        if os.name != "nt":
            stage.chmod(0o755)
        version = engine_version(stage, force_refresh=True)
        if version != tag:
            raise RuntimeError("O motor baixado não executou corretamente ou informou uma versão inesperada.")
        current_version = engine_version(target)
        if current_version and _version_key(current_version) >= _version_key(version):
            return str(target), current_version
        os.replace(stage, target)
        return str(target), version
    finally:
        _remove_stage(stage)
