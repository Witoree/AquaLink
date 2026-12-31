"""Locate JavaScript runtimes and maintain a verified, local yt-dlp engine."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import urlparse


NIGHTLY_API_URL = "https://api.github.com/repos/yt-dlp/yt-dlp-nightly-builds/releases/latest"
NIGHTLY_RELEASE_ROOT = "https://github.com/yt-dlp/yt-dlp-nightly-builds/releases"
_VERSION_PATTERN = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})(?:\.(\d+))?")
_MAX_ENGINE_BYTES = 512 * 1024 * 1024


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


def engine_version(executable):
    """Return a validated dated engine version, or None for an unusable file."""
    try:
        exists = Path(executable).is_file()
    except OSError:
        return None
    if not exists:
        return None
    version = _command_version(executable)
    return version if _version_key(version) else None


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
        version = _command_version(candidate) or ""
        pattern = r"^deno (\d+)\.(\d+)\.(\d+)(?:\s|$)" if runtime == "deno" else r"^v(\d+)\.(\d+)\.(\d+)$"
        match = re.match(pattern, version)
        minimum = (2, 3, 0) if runtime == "deno" else (22, 0, 0)
        if match and tuple(map(int, match.groups())) >= minimum:
            return f"{runtime}:{candidate}"
    return None


def _new_stage(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".aqualink-engine-", suffix=".exe", dir=str(target.parent))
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
        if engine_version(stage) != bundled_version:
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


def _release_assets(release):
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
    for filename in ("yt-dlp.exe", "SHA2-256SUMS"):
        matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == filename]
        expected_url = f"{NIGHTLY_RELEASE_ROOT}/download/{tag}/{filename}"
        if len(matches) != 1 or matches[0].get("browser_download_url") != expected_url:
            raise RuntimeError("O endereço de download não corresponde à versão oficial selecionada.")
        urls[filename] = expected_url
    return tag, urls


def _expected_digest(checksums):
    matches = []
    for line in checksums.decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?yt-dlp\.exe", line.strip())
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
    release = json.loads(_read_url(NIGHTLY_API_URL, user_agent, 4 * 1024 * 1024))
    tag, urls = _release_assets(release)
    current_version = engine_version(target)
    if current_version and _version_key(current_version) >= _version_key(tag):
        return str(target), current_version
    checksum = _expected_digest(_read_url(urls["SHA2-256SUMS"], user_agent, 4 * 1024 * 1024))
    stage = None
    try:
        stage = _new_stage(target)
        actual = _download_asset(urls["yt-dlp.exe"], stage, user_agent)
        if actual != checksum:
            raise RuntimeError("O SHA256 do motor baixado não corresponde ao arquivo oficial.")
        version = engine_version(stage)
        if version != tag:
            raise RuntimeError("O motor baixado não executou corretamente ou informou uma versão inesperada.")
        current_version = engine_version(target)
        if current_version and _version_key(current_version) >= _version_key(version):
            return str(target), current_version
        os.replace(stage, target)
        return str(target), version
    finally:
        _remove_stage(stage)
