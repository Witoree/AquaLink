"""Local FFmpeg conversion, independent of Tk and safe to run in a worker thread.

Callbacks run on the calling thread; GUI callers should relay them through their
event queue. Input files are read only and a completed output never replaces a
pre-existing path. A cancellation event also interrupts FFprobe and validation.
"""

from __future__ import annotations

import json
import math
import os
import queue
import subprocess
import tempfile
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


VIDEO_FORMATS = ("mp4", "mkv", "mov", "webm", "avi", "gif")
AUDIO_FORMATS = ("m4a", "mp3", "wav", "flac", "aac", "ogg", "opus", "aiff", "wma")
SUPPORTED_FORMATS = VIDEO_FORMATS + AUDIO_FORMATS
_QUALITY = {"high": (18, "256k", "320k"), "balanced": (22, "192k", "192k"), "small": (27, "128k", "128k")}
_TEXT_SUBTITLES = {"subrip", "srt", "ass", "ssa", "mov_text", "text", "webvtt", "microdvd", "mpl2", "jacosub", "sami", "realtext", "subviewer", "subviewer1", "vplayer", "pjs"}
_MKV_SUBTITLES = {"subrip", "ass", "ssa", "webvtt", "dvd_subtitle", "hdmv_pgs_subtitle", "dvb_subtitle"}
_MKV_COPY_VIDEO = {"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "mpeg2video", "mpeg1video", "theora", "ffv1", "mjpeg"}


class ConversionError(RuntimeError):
    """Media is invalid, unsupported, or FFmpeg could not finish conversion."""


class CancelledError(ConversionError):
    """The caller cancelled the operation; no incomplete output is published."""


@dataclass(frozen=True)
class ConversionSettings:
    output_format: str
    quality: str = "high"
    copy_video: bool = False


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("Conversão cancelada.")


def _spawn(command):
    try:
        return subprocess.Popen(
            [str(part) for part in command], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise ConversionError(f"Não foi possível iniciar {Path(command[0]).name}: {exc}") from exc


def _stop(process):
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def probe_media(ffprobe, path, cancel_event=None) -> dict:
    """Return FFprobe JSON for a local file, optionally with cancellable probing."""
    _check_cancel(cancel_event)
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ConversionError(f"Arquivo não encontrado: {source}")
    process = _spawn([ffprobe, "-v", "error", "-show_format", "-show_streams", "-show_chapters", "-of", "json", str(source)])
    try:
        while True:
            _check_cancel(cancel_event)
            try:
                output, _ = process.communicate(timeout=0.15)
                break
            except subprocess.TimeoutExpired:
                continue
        _check_cancel(cancel_event)
        if process.returncode:
            raise ConversionError(f"Não foi possível ler {source.name}. O arquivo pode estar danificado ou não ser de mídia.")
        try:
            info = json.loads(output)
        except (ValueError, TypeError) as exc:
            raise ConversionError(f"O analisador retornou dados inválidos para {source.name}.") from exc
        if not isinstance(info, dict) or not isinstance(info.get("streams"), list):
            raise ConversionError(f"Nenhuma faixa de mídia foi encontrada em {source.name}.")
        return info
    finally:
        _stop(process)
        if process.stdout:
            process.stdout.close()


def _duration(info):
    values = [info.get("format", {}).get("duration")]
    values.extend(stream.get("duration") for stream in info.get("streams", []))
    for value in values:
        try:
            number = float(value)
            if math.isfinite(number) and number > 0:
                return number
        except (TypeError, ValueError):
            continue
    return 0.0


def _streams(info, kind):
    return [stream for stream in info["streams"] if stream.get("codec_type") == kind]


def _extra_video_options(fmt, video, audios, subtitles, settings, log):
    """Additional containers leave the established MP4/MKV profiles intact."""
    index = video["index"]
    expected = {"video": 1, "audio": 0, "subtitle": 0, "attachment": 0}
    selected = {index}
    crf, aac_rate, mp3_rate = _QUALITY[settings.quality]
    if fmt == "gif":
        fps, width = {"high": (20, 1280), "balanced": (15, 720), "small": (10, 480)}[settings.quality]
        # A fresh palette per frame avoids retaining the entire decoded video
        # while waiting for a global palette, including for long sources.
        graph = (f"[0:{index}]fps={fps},scale=w='min({width},iw)':h=-1:flags=lanczos,"
                 "split[frames][colors];[colors]palettegen=stats_mode=single[palette];"
                 "[frames][palette]paletteuse=new=1:dither=sierra2_4a[gifout]")
        log(f"GIF animado: até {width} px de largura, {fps} quadros/s, repetição contínua; sem áudio.")
        return ["-filter_complex", graph, "-map", "[gifout]", "-an", "-sn", "-dn", "-loop", "0"], expected, selected
    options = ["-map", f"0:{index}"]
    for stream in audios:
        options += ["-map", f"0:{stream['index']}"]
        selected.add(stream["index"])
    expected["audio"] = len(audios)
    codec = video.get("codec_name", "")
    can_copy = ((fmt == "mov" and codec == "h264" and video.get("pix_fmt") == "yuv420p")
                or (fmt == "webm" and codec in {"vp8", "vp9", "av1"})
                or (fmt == "avi" and codec in {"mpeg4", "mjpeg"}))
    if settings.copy_video and can_copy:
        options += ["-c:v", "copy"]
        log(f"Vídeo: cópia direta de {codec.upper()}, sem recodificação.")
    else:
        if settings.copy_video:
            log("O vídeo de origem não é compatível com a cópia direta neste formato; será recodificado.")
        options += ["-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        if fmt == "webm":
            value = {"high": 26, "balanced": 32, "small": 38}[settings.quality]
            options += ["-c:v", "libvpx-vp9", "-crf", str(value), "-b:v", "0", "-deadline", "good", "-cpu-used", "3"]
            log("Vídeo: VP9, WebM; a codificação pode levar mais tempo que MP4.")
        elif fmt == "avi":
            value = {"high": 2, "balanced": 5, "small": 8}[settings.quality]
            options += ["-c:v", "mpeg4", "-q:v", str(value), "-vtag", "XVID"]
            log("Vídeo: MPEG-4, contêiner AVI.")
        else:
            options += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf)]
            log("Vídeo: H.264, contêiner MOV.")
        if video.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
            log("Aviso: este perfil de 8 bits não preserva HDR. Para preservá-lo, use MKV com cópia direta.")
    audio_codec = {"mov": "aac", "webm": "libopus", "avi": "libmp3lame"}[fmt]
    if audios:
        options += ["-c:a", audio_codec, "-b:a", mp3_rate if fmt == "avi" else aac_rate]
        if fmt in {"webm", "avi"}:
            options += ["-ar", "48000"]
            for output_index, stream in enumerate(audios):
                if int(stream.get("channels") or 2) > 2:
                    options += [f"-ac:a:{output_index}", "2"]
                    log(f"Áudio {stream['index']}: convertido para estéreo para compatibilidade com {fmt.upper()}.")
        log(f"Áudio: {len(audios)} faixa(s), codec {audio_codec}.")
    else:
        log("A origem não possui áudio; o vídeo será exportado sem som.")
    for stream in subtitles:
        if fmt == "avi" or stream.get("codec_name") not in _TEXT_SUBTITLES:
            continue
        out_codec = "mov_text" if fmt == "mov" else "webvtt"
        options += ["-map", f"0:{stream['index']}", f"-c:s:{expected['subtitle']}", out_codec]
        selected.add(stream["index"])
        expected["subtitle"] += 1
        log(f"Legenda {stream['index']}: convertida para {out_codec}; estilos podem não ser preservados.")
    if fmt == "mov":
        options += ["-movflags", "+faststart", "-tag:v", "avc1"]
    log(f"Conteúdo da saída: 1 vídeo, {expected['audio']} áudio(s), {expected['subtitle']} legenda(s).")
    return options, expected, selected


def _build_output_options(info, settings, log):
    fmt = settings.output_format.lower().lstrip(".")
    crf, aac_rate, mp3_rate = _QUALITY[settings.quality]
    all_video = _streams(info, "video")
    videos = [s for s in all_video if not s.get("disposition", {}).get("attached_pic")]
    audios = _streams(info, "audio")
    subtitles = _streams(info, "subtitle")
    attachments = _streams(info, "attachment")
    options = []
    selected = set()
    expected = {"video": 0, "audio": 0, "subtitle": 0, "attachment": 0}
    if fmt in VIDEO_FORMATS and fmt not in ("mp4", "mkv"):
        if not videos:
            raise ConversionError("O arquivo não possui uma faixa de vídeo. Escolha um formato de áudio para convertê-lo.")
        options, expected, selected = _extra_video_options(fmt, videos[0], audios, subtitles, settings, log)
    elif fmt in VIDEO_FORMATS:
        if not videos:
            raise ConversionError("O arquivo não possui uma faixa de vídeo. Escolha um formato de áudio para convertê-lo.")
        video = videos[0]
        options += ["-map", f"0:{video['index']}"]
        selected.add(video["index"])
        expected["video"] = 1
        for stream in audios:
            options += ["-map", f"0:{stream['index']}"]
            selected.add(stream["index"])
        expected["audio"] = len(audios)
        codec = video.get("codec_name", "")
        can_copy = (fmt == "mkv" and codec in _MKV_COPY_VIDEO) or (fmt == "mp4" and codec == "h264" and video.get("pix_fmt") == "yuv420p")
        if settings.copy_video and can_copy:
            options += ["-c:v", "copy"]
            log(f"Vídeo: cópia direta de {codec.upper()}, sem recodificação.")
        else:
            if settings.copy_video:
                log("A cópia direta não é compatível com o perfil escolhido; o vídeo será convertido para H.264.")
            options += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
            log(f"Vídeo: H.264, 8 bits; qualidade {settings.quality}; resolução e taxa de quadros preservadas (dimensões ímpares recebem borda de 1 pixel).")
            if video.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
                log("Aviso: origem HDR; este perfil de 8 bits não preserva a faixa dinâmica HDR. Use MKV com cópia direta para preservá-la.")
        if audios:
            options += ["-c:a", "aac", "-b:a", aac_rate]
            log(f"Áudio: {len(audios)} faixa(s) preservada(s), convertida(s) para AAC {aac_rate} por faixa.")
        else:
            log("A origem não possui áudio; o vídeo será exportado sem som.")
        for stream in subtitles:
            codec = stream.get("codec_name", "")
            if fmt == "mkv" and codec in _MKV_SUBTITLES:
                out_codec = "copy"
            elif codec in _TEXT_SUBTITLES:
                out_codec = "mov_text" if fmt == "mp4" else "srt"
            else:
                continue
            subtitle_index = expected["subtitle"]
            options += ["-map", f"0:{stream['index']}", f"-c:s:{subtitle_index}", out_codec]
            selected.add(stream["index"])
            expected["subtitle"] += 1
            if out_codec != "copy":
                log(f"Legenda {stream['index']}: convertida para {out_codec}; estilos e efeitos podem não ser preservados.")
        if fmt == "mkv":
            for stream in attachments:
                options += ["-map", f"0:{stream['index']}"]
                selected.add(stream["index"])
            if attachments:
                options += ["-c:t", "copy"]
            expected["attachment"] = len(attachments)
        if fmt == "mp4":
            options += ["-movflags", "+faststart", "-tag:v", "avc1"]
        log(f"Conteúdo da saída: 1 vídeo, {len(audios)} áudio(s), {expected['subtitle']} legenda(s), {expected['attachment']} anexo(s).")
    else:
        if not audios:
            raise ConversionError("O arquivo não possui faixa de áudio para converter ou extrair.")
        stream = audios[0]
        selected.add(stream["index"])
        options += ["-map", f"0:{stream['index']}", "-vn", "-sn", "-dn"]
        expected["audio"] = 1
        if fmt == "m4a":
            options += ["-c:a", "aac", "-b:a", aac_rate, "-movflags", "+faststart"]
            log(f"Áudio: primeira faixa → AAC {aac_rate}, contêiner M4A.")
        elif fmt == "mp3":
            options += ["-c:a", "libmp3lame", "-b:a", mp3_rate, "-id3v2_version", "3"]
            if int(stream.get("channels") or 2) > 2:
                options += ["-ac", "2"]
                log("O áudio multicanal será convertido para estéreo, como exigido pelo MP3.")
            options += ["-ar", "48000"]
            log(f"Áudio: primeira faixa → MP3 {mp3_rate}, 48 kHz.")
        elif fmt == "wav":
            options += ["-c:a", "pcm_s16le", "-rf64", "auto"]
            log("Áudio: primeira faixa → WAV PCM de 16 bits, sem compressão.")
        elif fmt == "flac":
            options += ["-c:a", "flac", "-compression_level", "8"]
            log("Áudio: primeira faixa → FLAC, compressão sem perdas adicionais do áudio decodificado.")
        elif fmt == "aiff":
            options += ["-c:a", "pcm_s16be"]
            log("Áudio: primeira faixa → AIFF PCM de 16 bits, sem compressão.")
        elif fmt == "aac":
            options += ["-c:a", "aac", "-b:a", aac_rate, "-f", "adts"]
            log(f"Áudio: primeira faixa → AAC {aac_rate}, arquivo ADTS.")
        elif fmt == "ogg":
            options += ["-c:a", "libvorbis", "-q:a", str({"high": 8, "balanced": 5, "small": 2}[settings.quality])]
            log("Áudio: primeira faixa → Ogg Vorbis.")
        elif fmt in ("opus", "wma"):
            codec = "libopus" if fmt == "opus" else "wmav2"
            options += ["-c:a", codec, "-b:a", aac_rate, "-ar", "48000" if fmt == "opus" else "44100"]
            if int(stream.get("channels") or 2) > 2:
                options += ["-ac", "2"]
                log(f"O áudio multicanal será convertido para estéreo para compatibilidade com {fmt.upper()}.")
            log(f"Áudio: primeira faixa → {fmt.upper()} {aac_rate}.")
        if len(audios) > 1:
            log(f"Aviso: a origem possui {len(audios)} faixas de áudio; este formato exporta somente a primeira (faixa {stream['index']}).")
    discarded = [s for s in info["streams"] if s["index"] not in selected]
    if discarded:
        descriptions = ", ".join(f"{s.get('codec_type', 'desconhecida')} #{s['index']} ({s.get('codec_name', '?')})" for s in discarded)
        log(f"Faixas que não entram neste arquivo de saída: {descriptions}. O original permanece intacto.")
    if info.get("chapters") and fmt not in ("mp4", "mkv", "mov", "m4a"):
        log("Os capítulos não serão incluídos neste formato de saída.")
    options += ["-map_metadata", "0", "-map_chapters", "0" if fmt in ("mp4", "mkv", "mov", "m4a") else "-1", "-max_muxing_queue_size", "4096"]
    return options, expected


def _run_ffmpeg(command, duration, cancel_event, on_progress, on_log):
    _check_cancel(cancel_event)
    process = _spawn(command)
    lines = queue.Queue()
    diagnostics = deque(maxlen=50)

    def read_output():
        try:
            for line in process.stdout:
                lines.put(line.rstrip())
        finally:
            lines.put(None)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    last_percent = 0.0
    try:
        while True:
            _check_cancel(cancel_event)
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                break
            key, separator, value = line.partition("=")
            if separator and key in {"out_time_us", "out_time_ms"}:
                if duration > 0:
                    try:
                        percent = max(last_percent, min(99.0, float(value) / 1_000_000 / duration * 100))
                        if percent > last_percent:
                            last_percent = percent
                            on_progress(percent)
                    except ValueError:
                        pass
            elif separator and (key in {"frame", "fps", "stream_0_0_q", "bitrate", "total_size", "out_time", "dup_frames", "drop_frames", "speed", "progress"} or key.startswith("stream_")):
                continue
            elif line:
                diagnostics.append(line)
                on_log(line)
        process.wait()
        _check_cancel(cancel_event)
        if process.returncode:
            detail = "\n".join(diagnostics)[-7000:] or "O FFmpeg terminou sem informar detalhes."
            raise ConversionError(f"A conversão falhou (código {process.returncode}).\n{detail}")
    finally:
        _stop(process)
        reader.join(timeout=5)
        if process.stdout:
            process.stdout.close()


def _publish_no_replace(temporary, output_dir, stem, extension, cancel_event, label="convertido"):
    for index in range(1, 100000):
        _check_cancel(cancel_event)
        suffix = "" if index == 1 else f" ({index})"
        destination = output_dir / f"{stem} - {label}{suffix}.{extension}"
        try:
            if os.name == "nt":
                # Windows rename is atomic and refuses an existing destination.
                os.rename(temporary, destination)
            else:
                # Unlike rename on POSIX, link never replaces an existing file.
                os.link(temporary, destination)
                os.unlink(temporary)
            return destination
        except FileExistsError:
            continue
    raise ConversionError("Não foi possível escolher um nome livre para a saída.")


def convert_file(
    ffmpeg, ffprobe, source, output_dir, settings: ConversionSettings,
    cancel_event=None, on_progress: Callable[[float], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> Path:
    """Convert one local file, validating and publishing a uniquely named output.

    ``quality`` is ``high``, ``balanced``, or ``small``. MP4/MKV include the first
    non-cover video and all audio tracks; audio files include the first audio.
    Progress is 0..100; 100 means the validated file has been published. Errors
    leave no partial output. Conversion settings never delete or modify input.
    """
    progress = on_progress or (lambda value: None)
    log = on_log or (lambda message: None)
    _check_cancel(cancel_event)
    fmt = settings.output_format.lower().lstrip(".")
    if fmt not in SUPPORTED_FORMATS:
        raise ConversionError(f"Formato de saída não suportado: {settings.output_format}")
    if settings.quality not in _QUALITY:
        raise ConversionError(f"Qualidade não suportada: {settings.quality}")
    source = Path(source).expanduser().resolve()
    destination_dir = Path(output_dir).expanduser().resolve()
    progress(0.0)
    log(f"Analisando {source.name}…")
    info = probe_media(ffprobe, source, cancel_event)
    options, expected = _build_output_options(info, settings, log)
    _check_cancel(cancel_event)
    try:
        destination_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".aqualink-convert-", dir=destination_dir) as temporary_dir:
            temporary = Path(temporary_dir) / f"converted.{fmt}"
            command = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "warning", "-nostats", "-n", "-progress", "pipe:1", "-i", str(source)] + options + [str(temporary)]
            log(f"Convertendo para {fmt.upper()}…")
            _run_ffmpeg(command, _duration(info), cancel_event, progress, log)
            _check_cancel(cancel_event)
            if not temporary.is_file() or temporary.stat().st_size == 0:
                raise ConversionError("O FFmpeg não gerou um arquivo válido.")
            log("Verificando o arquivo convertido…")
            verified = probe_media(ffprobe, temporary, cancel_event)
            for kind, count in expected.items():
                actual = len(_streams(verified, kind))
                if actual != count:
                    raise ConversionError(f"A verificação encontrou {actual} faixa(s) de {kind}; eram esperadas {count}.")
            result = _publish_no_replace(temporary, destination_dir, source.stem, fmt, cancel_event)
    except OSError as exc:
        raise ConversionError(f"Não foi possível gravar a conversão em {destination_dir}: {exc}") from exc
    progress(100.0)
    log(f"Concluído: {result.name}")
    return result
