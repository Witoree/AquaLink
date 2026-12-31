"""Ordered photo sequences rendered to GIF without touching the source files.

Pillow normalizes EXIF orientation and mixed image dimensions. FFmpeg computes a
shared palette, then encodes to an isolated temporary file. Callbacks run on the
calling thread; GUI callers must relay them through a queue.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import shutil
import tempfile

from PIL import Image, ImageOps

from media_converter import (CancelledError, ConversionError, _check_cancel,
                             _run_ffmpeg, probe_media)


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
MAX_IMAGES = 1000


def natural_key(value):
    return tuple((1, int(part)) if part.isdigit() else (0, part.casefold())
                 for part in re.split(r"(\d+)", str(value)))


@dataclass(frozen=True)
class GifSettings:
    delay_ms: int = 200
    max_size: int = 640
    fit: str = "contain"
    loop: bool = True
    ping_pong: bool = False
    colors: int = 256
    background: str = "white"


def frame_order(count, ping_pong=False):
    order = list(range(count))
    if ping_pong and count > 2:
        order.extend(range(count - 2, 0, -1))
    return order


def effective_delay(value):
    """GIF stores centiseconds; use the same rounded timing in the UI."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConversionError("Informe um tempo por foto entre 20 e 10.000 ms.") from exc
    if not math.isfinite(number) or not 20 <= number <= 10000:
        raise ConversionError("Informe um tempo por foto entre 20 e 10.000 ms.")
    return max(20, int(round(number / 10)) * 10)


def _load_image(path):
    try:
        with Image.open(path) as source:
            source.seek(0)
            return ImageOps.exif_transpose(source).convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ConversionError(f"Não foi possível ler a imagem {Path(path).name}: {exc}") from exc


def thumbnail(path, size=(72, 52)):
    image = _load_image(path)
    image.thumbnail(size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size, "#e6f1f4")
    canvas.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2), image)
    image.close()
    return canvas


def _publish(temporary, output_dir, name, cancel_event):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")[:100] or "Meu GIF"
    if stem.lower().endswith(".gif"):
        stem = stem[:-4].strip(" .") or "Meu GIF"
    # Avoid Windows reserved device names even when an extension is present.
    if stem.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        stem = "GIF - " + stem
    for index in range(100000):
        _check_cancel(cancel_event)
        destination = output_dir / f"{stem}{f' ({index + 1})' if index else ''}.gif"
        try:
            if os.name == "nt":
                os.rename(temporary, destination)
            else:
                os.link(temporary, destination)
                os.unlink(temporary)
            return destination
        except FileExistsError:
            continue
    raise ConversionError("Não foi possível escolher um nome livre para o GIF.")


def create_gif(ffmpeg, ffprobe, images, output_dir, settings=GifSettings(),
               cancel_event=None, on_progress=None, on_log=None, name="Meu GIF"):
    """Export exactly the supplied order, including intentionally repeated paths.

    Source GIF/WebP/TIFF files contribute their first frame. The output canvas
    follows the first photo's aspect ratio, limited by max_size without upscaling.
    All images are resized to that canvas with borders or a centered crop.
    """
    progress = on_progress or (lambda value: None)
    log = on_log or (lambda line: None)
    _check_cancel(cancel_event)
    paths = [Path(path).expanduser().resolve() for path in images]
    if not 1 <= len(paths) <= MAX_IMAGES:
        raise ConversionError(f"Selecione de 1 a {MAX_IMAGES} imagens para criar o GIF.")
    delay = effective_delay(settings.delay_ms)
    if settings.max_size not in (320, 480, 640, 800, 1024, 1280, 1920):
        raise ConversionError("Tamanho do GIF não suportado.")
    if settings.fit not in ("contain", "crop") or settings.background not in ("white", "black"):
        raise ConversionError("Enquadramento ou fundo do GIF não suportado.")
    if settings.colors not in (64, 128, 256):
        raise ConversionError("Escolha 64, 128 ou 256 cores.")
    for path in paths:
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            raise ConversionError(f"Imagem não encontrada ou não suportada: {path.name}")
    output_dir = Path(output_dir).expanduser().resolve()
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        progress(0)
        with tempfile.TemporaryDirectory(prefix=".aqualink-gif-", dir=output_dir) as folder:
            stage = Path(folder)
            first = _load_image(paths[0])
            ratio = min(1.0, settings.max_size / max(first.size))
            size = (max(1, round(first.width * ratio)), max(1, round(first.height * ratio)))
            first.close()
            log(f"Preparando {len(paths)} foto(s), {size[0]} × {size[1]}, {delay} ms por foto.")
            normalized = []
            for index, path in enumerate(paths):
                _check_cancel(cancel_event)
                image = _load_image(path)
                if settings.fit == "crop":
                    fitted = ImageOps.fit(image, size, Image.Resampling.LANCZOS)
                else:
                    fitted = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
                image.close()
                canvas = Image.new("RGB", size, settings.background)
                canvas.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2), fitted)
                fitted.close()
                target = stage / f"photo-{index:06d}.png"
                canvas.save(target)
                canvas.close()
                normalized.append(target)
                progress(20 * (index + 1) / len(paths))
            order = frame_order(len(paths), settings.ping_pong)
            # A numbered sequence avoids concat quoting and Windows path issues.
            for index, original in enumerate(order):
                _check_cancel(cancel_event)
                frame_path = stage / f"frame-{index:06d}.png"
                try:
                    os.link(normalized[original], frame_path)
                except OSError:
                    # Portable USB drives can use filesystems without hardlinks.
                    shutil.copyfile(normalized[original], frame_path)
            duration = len(order) * delay / 1000
            sequence = str(stage / "frame-%06d.png")
            prefix = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "warning", "-nostats", "-n", "-progress", "pipe:1"]
            input_args = ["-framerate", f"1000/{delay}", "-i", sequence]
            palette = stage / "palette.png"
            log("Calculando uma paleta de cores para a sequência…")
            _run_ffmpeg(prefix + input_args + ["-vf", f"palettegen=max_colors={settings.colors}:reserve_transparent=0", "-frames:v", "1", "-update", "1", str(palette)],
                        duration, cancel_event, lambda p: progress(20 + p * .35), log)
            _check_cancel(cancel_event)
            target = stage / "animation.gif"
            log("Criando o GIF…")
            _run_ffmpeg(prefix + input_args + ["-i", str(palette), "-lavfi", "paletteuse=dither=sierra2_4a", "-loop", "0" if settings.loop else "-1",
                        "-final_delay", str(delay // 10), str(target)], duration, cancel_event, lambda p: progress(55 + p * .44), log)
            _check_cancel(cancel_event)
            info = probe_media(ffprobe, target, cancel_event)
            streams = [s for s in info["streams"] if s.get("codec_type") == "video"]
            if len(streams) != 1 or streams[0].get("codec_name") != "gif" or (streams[0].get("width"), streams[0].get("height")) != size:
                raise ConversionError("A verificação do GIF criado falhou.")
            # Decode all frames, checking order length and final-frame timing.
            with Image.open(target) as verified:
                if verified.n_frames != len(order):
                    raise ConversionError("O GIF criado não contém todas as fotos da sequência.")
                for index in range(verified.n_frames):
                    _check_cancel(cancel_event)
                    verified.seek(index)
                    verified.load()
                    if verified.info.get("duration") != delay:
                        raise ConversionError("O GIF criado não preservou o tempo por foto.")
            result = _publish(target, output_dir, name, cancel_event)
    except OSError as exc:
        raise ConversionError(f"Não foi possível salvar o GIF: {exc}") from exc
    progress(100)
    log(f"Salvo: {result}")
    return result
