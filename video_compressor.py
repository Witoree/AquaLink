"""Encode complete local videos to MP4 within a per-file size limit."""

from fractions import Fraction
from pathlib import Path
import tempfile

from media_converter import (
    ConversionError, _check_cancel, _duration, _publish_no_replace, _run_ffmpeg,
    _streams, probe_media,
)

MB = 1_000_000
VIDEO_EXTENSIONS = {
    ".3gp", ".asf", ".avi", ".flv", ".gif", ".m2t", ".m2ts", ".m4v", ".mkv",
    ".mov", ".mp4", ".mpeg", ".mpg", ".mts", ".mxf", ".ogv", ".ts", ".vob",
    ".webm", ".wmv",
}


def _video_stream(info):
    return next((stream for stream in _streams(info, "video")
                 if not stream.get("disposition", {}).get("attached_pic")), None)


def _video_duration(info, video):
    return _duration({"streams": [video]}) or _duration(info)


def _frame_rate(video):
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            rate = float(Fraction(video.get(key, "0")))
            if rate > 0:
                return rate
        except (ValueError, ZeroDivisionError, TypeError):
            pass
    return None


def _profile(bits_per_second):
    # Resolution and frame rate both fall as the available bitrate shrinks.
    for minimum, edge, fps, audio in (
        (6_000_000, 3840, 60, 128_000),
        (2_000_000, 1920, 60, 96_000),
        (800_000, 1280, 30, 64_000),
        (350_000, 854, 30, 48_000),
        (150_000, 640, 24, 32_000),
        (70_000, 426, 18, 24_000),
        (30_000, 320, 12, 16_000),
        (12_000, 192, 8, 12_000),
        (5_000, 128, 4, 0),
        (2_000, 80, 2, 0),
        (0, 48, 1, 0),
    ):
        if bits_per_second >= minimum:
            return edge, fps, audio


def compress_video(ffmpeg, ffprobe, source, output_dir, limit_bytes,
                   cancel_event=None, on_progress=None):
    """Publish an MP4 only after checking its size and playback duration."""
    progress = on_progress or (lambda value: None)
    source = Path(source).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve()
    if limit_bytes < MB:
        raise ConversionError("Escolha um limite de pelo menos 1 MB.")

    info = probe_media(ffprobe, source, cancel_event)
    video = _video_stream(info)
    if video is None:
        raise ConversionError("O arquivo não contém vídeo.")
    duration = _video_duration(info, video)
    if duration <= 0:
        raise ConversionError("Não foi possível calcular a duração do vídeo.")
    audio_streams = _streams(info, "audio")
    audio = audio_streams[0] if audio_streams else None
    if audio:
        # Leave room for the full soundtrack when it outlasts the video.
        audio_duration = _duration({"streams": [audio]}) or _duration(info) or duration
    rate = _frame_rate(video)
    budget = min(limit_bytes, max(MB, source.stat().st_size))
    bits_per_second = budget * 8 / duration
    best_size = None

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".aqualink-compress-", dir=output_dir) as stage:
        temporary = Path(stage) / "video.mp4"
        for attempt in range(6):
            _check_cancel(cancel_event)
            edge, fps, preferred_audio = _profile(bits_per_second)
            audio_rate = min(preferred_audio, int(bits_per_second * 0.30)) if audio else 0
            if audio_rate < 12_000:
                audio_rate = 0
            frame_rate = min(rate or fps, fps)
            # Reserve bytes for MP4 sample tables, audio padding, and encoder variation.
            overhead = 16_384 + duration * frame_rate * 13
            if audio_rate:
                audio_channels, sample_rate = (1, 24_000) if audio_rate < 48_000 else (2, 48_000)
                overhead += audio_duration * (audio_rate / 8 + sample_rate / 1024 * 8)
                audio_options = ["-map", f"0:{audio['index']}", "-c:a", "aac",
                                 "-b:a", str(audio_rate), "-ar", str(sample_rate),
                                 "-ac", str(audio_channels)]
            else:
                audio_options = ["-an"]

            video_rate = max(1000, min(int(bits_per_second * 0.96),
                                      int((budget * 0.97 - overhead) * 8 / duration)))
            scale = (f"scale='max(2,min(iw,{edge}))':'max(2,min(ih,{edge}))':"
                     "force_original_aspect_ratio=decrease:force_divisible_by=2")
            filters = scale if rate and rate <= fps else f"fps={fps},{scale}"
            command = [
                ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-nostats",
                "-y", "-progress", "pipe:1", "-i", str(source), "-map", f"0:{video['index']}",
                "-map_metadata", "-1", "-map_chapters", "-1", "-vf", filters, "-c:v", "libx264",
                "-preset", "veryfast", "-pix_fmt", "yuv420p", "-fps_mode", "vfr",
                "-b:v", str(video_rate),
                "-passlogfile", str(Path(stage) / "pass"),
            ]
            start = 0 if attempt == 0 else 86 + (attempt - 1) * 2
            span = 86 if attempt == 0 else 2
            _run_ffmpeg(command + ["-pass", "1", "-an", "-f", "null", "-"], duration,
                        cancel_event, lambda value: progress(start + span * value / 200),
                        lambda message: None)
            _run_ffmpeg(command + ["-pass", "2"] + audio_options +
                        ["-movflags", "+faststart", str(temporary)], duration,
                        cancel_event, lambda value: progress(start + span * (0.5 + value / 200)),
                        lambda message: None)
            _check_cancel(cancel_event)
            size = temporary.stat().st_size
            if 0 < size <= limit_bytes:
                verified = probe_media(ffprobe, temporary, cancel_event)
                result_video = _video_stream(verified)
                tolerance = max(0.25, 1.1 / frame_rate)
                if result_video is None or _video_duration(verified, result_video) < duration - tolerance:
                    raise ConversionError("A duração do vídeo comprimido ficou incompleta.")
                if audio_rate and not _streams(verified, "audio"):
                    raise ConversionError("A faixa de áudio não saiu corretamente.")
                destination = _publish_no_replace(temporary, output_dir, source.stem, "mp4",
                                                  cancel_event, label="comprimido")
                progress(100)
                return destination, size, bool(audio and not audio_rate)

            best_size = size if best_size is None else min(best_size, size)
            reduction = min(0.72, 0.90 * limit_bytes / max(1, size))
            bits_per_second *= reduction
            budget *= reduction

    raise ConversionError(f"O menor resultado teve {best_size / MB:.2f} MB. Aumente o limite.")
