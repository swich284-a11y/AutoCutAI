"""Экспорт плана AutoCut в CMX 3600 EDL (для VideoCraft, DaVinci и др.)."""

import re
from pathlib import Path


FPS = 30
_FPS_CACHE = {}


def probe_fps(path):
    """Определить кадровую частоту исходника; при ошибке вернуть None."""
    if not path:
        return None
    key = str(path)
    if key in _FPS_CACHE:
        return _FPS_CACHE[key]
    value = None
    try:
        import av
        with av.open(key) as movie:
            stream = next(
                (item for item in movie.streams if item.type == "video"),
                None,
            )
            if stream is not None and stream.average_rate:
                rate = float(stream.average_rate)
                if rate > 0:
                    value = max(1, int(round(rate)))
    except Exception:
        value = None
    _FPS_CACHE[key] = value
    return value


def _frames(seconds, fps=FPS):
    return max(0, int(round(float(seconds) * fps)))


def _timecode(frames, fps=FPS):
    frames = max(0, int(frames))
    seconds, frame = divmod(frames, fps)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours:02d}:{minute:02d}:{second:02d}:{frame:02d}"


def _reel(value):
    text = re.sub(r"[^A-Za-z0-9_]", "", str(value or "")).upper()
    return text[:8] or "AX"


def _clip_source(clip, sources, fallback_source):
    source_id = str(clip.get("source") or "").upper()
    if source_id and source_id in (sources or {}):
        return source_id, str(sources[source_id])
    if source_id:
        return source_id, str(sources.get(source_id, "")) if sources else ""
    if fallback_source:
        return "AX", str(fallback_source)
    return "AX", ""


def build_edl(
    clips,
    sources=None,
    fallback_source=None,
    fps=FPS,
    source_fps=None,
    title="AutoCut AI",
):
    """Собрать текст EDL.

    Sourse timecodes в каждом событии — абсолютное время внутри исходного
    файла, record timecodes — время в итоговом ролике. Это стандартная
    схема CMX 3600: монтажка сама подставляет нужный файл по reel/comment.
    """
    sources = {
        str(key).upper(): str(value)
        for key, value in (sources or {}).items()
    }
    fps_lookup = {
        str(key).upper(): int(value)
        for key, value in (source_fps or {}).items()
        if value
    }
    lines = [
        f"TITLE: {title}",
        "FCM: NON-DROP FRAME",
        "",
    ]
    record_cursor = 0
    number = 0

    for clip in clips or []:
        start = max(0.0, float(clip.get("start", 0)))
        end = float(clip.get("end", 0))
        if end <= start:
            continue

        source_id, source_path = _clip_source(
            clip,
            sources,
            fallback_source,
        )

        native_fps = None
        if source_id:
            native_fps = fps_lookup.get(source_id.upper())
        if not native_fps and source_path:
            native_fps = fps_lookup.get(source_path.upper())
        if not native_fps:
            native_fps = probe_fps(source_path) or fps

        source_in = _frames(start, native_fps)
        source_out = _frames(end, native_fps)
        if source_out <= source_in:
            source_out = source_in + 1
        # Длительность на монтажной линейке считаем в кадрах проекта.
        # Исходный файл может быть 25 fps, а проект — 30 fps.
        length = max(1, _frames(end - start, fps))
        record_in = record_cursor
        record_out = record_in + length
        record_cursor = record_out
        number += 1

        reel = _reel(source_id)
        lines.append(
            f"{number:03d}  {reel:<8} V     C        "
            f"{_timecode(source_in, native_fps)} "
            f"{_timecode(source_out, native_fps)} "
            f"{_timecode(record_in, fps)} "
            f"{_timecode(record_out, fps)}"
        )

        title_text = " ".join(
            str(clip.get("title") or "").split()
        )
        if title_text:
            lines.append(f"* FROM CLIP NAME: {title_text}")
        if source_path:
            lines.append(f"* SOURCE FILE: {source_path}")
        if native_fps != fps:
            lines.append(
                f"* SOURCE FPS: {native_fps} (project {fps})"
            )
        lines.append("")

    if number == 0:
        raise ValueError("Нет фрагментов для экспорта EDL.")
    lines.append("* EDL создан AutoCut AI. Переходы и эффекты настройте в NLE.")
    lines.append("")
    return "\n".join(lines)


def write_edl(
    path,
    clips,
    sources=None,
    fallback_source=None,
    title="AutoCut AI",
    source_fps=None,
):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        build_edl(
            clips,
            sources=sources,
            fallback_source=fallback_source,
            title=title,
            source_fps=source_fps,
        ),
        encoding="utf-8",
    )
    return path
