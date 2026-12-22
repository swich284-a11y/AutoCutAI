from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
import uuid
import wave

from paths import ROOT, resource_path

import imageio_ffmpeg
import music as music_engine

from PySide6.QtCore import (
    Qt,
    QThread,
    Signal,
)

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QComboBox,
    QCheckBox,
    QProgressBar,
    QFileDialog,
    QMessageBox,
    QInputDialog,
    QSpinBox,
)

import studio_engine as studio
import multireel_core as core
import edl as edl_engine
from anti_loop import clean_clips

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

EXPORTS = ROOT / "exports" / "videos"
CACHE = ROOT / "cache" / "render"


def timestamp(value):
    return core.stamp(value)


def ranges(text):
    return core.ranges(text)


def parse_plan(text, remove_cuts=True):
    return core.parse_plan(text, remove_cuts)


class RenderCancelled(Exception):
    pass


class RenderWorker(QThread):
    progress = Signal(int)
    status = Signal(str)
    completed = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        source,
        clips,
        output,
        encoder,
        resolution,
        quality,
        sources=None,
        vlog_options=None,
        normalize_audio=False,
    ):
        super().__init__()

        self.source = str(source) if source else None
        self.sources = {
            str(key).upper(): str(value)
            for key, value in (sources or {}).items()
        }
        self.clips = clips
        self.output = Path(output)
        self.encoder = encoder
        self.resolution = resolution
        self.quality = quality
        self.limit_seconds = 0
        self.target_size = None
        self.vlog_options = dict(vlog_options or {})
        self.normalize_audio = bool(normalize_audio)

    def check_cancel(self):
        if self.isInterruptionRequested():
            raise RenderCancelled()

    def execute(self, command, cwd=None):
        self.check_cancel()

        options = {}

        if os.name == "nt":
            options["creationflags"] = (
                subprocess.CREATE_NO_WINDOW
            )
        if cwd:
            options["cwd"] = str(cwd)

        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                **options,
            )

            try:
                while process.poll() is None:
                    self.check_cancel()
                    self.msleep(150)

                if process.returncode != 0:
                    errors.seek(0)

                    message = errors.read(6000).decode(
                        "utf-8",
                        errors="replace",
                    )

                    raise RuntimeError(
                        message or "Ошибка FFmpeg"
                    )

            finally:
                if process.poll() is None:
                    process.terminate()

                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()

    def check_nvenc(self):
        self.status.emit(
            "Проверка NVIDIA NVENC..."
        )

        self.execute([
            FFMPEG,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-f", "lavfi",
            "-i", "color=black:s=640x360:d=0.2",
            "-c:v", "h264_nvenc",
            "-f", "null",
            "-",
        ])

    def video_options(self):
        if self.encoder == "nvenc":
            options = [
                "-c:v", "h264_nvenc",
                "-preset", "p4",
                "-rc", "vbr",
                "-cq", str(self.quality),
                "-b:v", "0",
            ]
        else:
            options = [
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", str(self.quality),
            ]

        if self.target_size:
            width, height = self.target_size
            filters = (
                f"scale={width}:{height}:"
                "force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,"
                "setsar=1,fps=30,format=yuv420p"
            )
        else:
            filters = (
                "scale=trunc(iw/2)*2:"
                "trunc(ih/2)*2,"
                "setsar=1,fps=30,format=yuv420p"
            )

        return [
            "-vf", filters,
            *options,
            "-pix_fmt", "yuv420p",
        ]

    def choose_target_size(self):
        if self.resolution == 720:
            return (1280, 720)
        if self.resolution == 1080:
            return (1920, 1080)
        for clip in self.clips:
            try:
                source = self.clip_source(clip)
                if not source or not Path(source).is_file():
                    continue
                import av
                with av.open(source) as movie:
                    stream = next(
                        (s for s in movie.streams if s.type == "video"),
                        None,
                    )
                    if stream is not None:
                        width = max(2, int(stream.width) // 2 * 2)
                        height = max(2, int(stream.height) // 2 * 2)
                        return (width, height)
            except Exception:
                continue
        return None

    def clip_source(self, clip):
        source_id = str(clip.get("source") or "").upper()
        if source_id and source_id in self.sources:
            return self.sources[source_id]
        if self.source:
            return self.source
        raise ValueError(
            "У фрагмента не указан исходный файл."
        )

    @staticmethod
    def media_info(path):
        import av

        with av.open(str(path)) as movie:
            duration = (
                float(movie.duration) / 1_000_000
                if movie.duration
                else 0.0
            )
            return bool(movie.streams.audio), duration

    def codec_options(self):
        options = self.video_options()
        if "-vf" in options:
            index = options.index("-vf")
            del options[index:index + 2]
        return options

    def font_file(self):
        names = ["DejaVuSans-Bold.ttf", "DejaVuSans.ttf"]
        candidates = [
            resource_path("assets", "fonts", name)
            for name in names
        ]
        candidates.extend([
            Path("C:/Windows/Fonts/segoeuib.ttf"),
            Path("C:/Windows/Fonts/arialbd.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ])
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def caption_text(self, clip):
        text = clip.get("caption")
        if not text:
            text = core.clean_title(
                clip.get("title", "")
            )
        text = " ".join(str(text).split())
        if not text or text == "Сцена":
            return ""
        source = ""
        source_id = str(clip.get("source") or "").upper()
        if source_id and source_id in self.sources:
            source = self.sources[source_id]
        elif self.source:
            source = self.source
        if source:
            name = Path(source).name
            match = re.search(
                r"(?<!\d)(20\d{2})[-_.](\d{2})[-_.](\d{2})(?!\d)",
                name,
            )
            if match:
                date = (
                    f"{match.group(3)}.{match.group(2)}."
                    f"{match.group(1)}"
                )
                if date not in text:
                    text = f"{date} · {text}"
        return "\n".join(
            textwrap.wrap(text, width=34)[:3]
        )

    def caption_filter(self, clip, folder, index, window=None):
        if not self.vlog_options.get("captions"):
            return ""
        text = self.caption_text(clip)
        if not text:
            return ""
        font = self.font_file()
        if not font:
            return ""

        font_dst = folder / "font.ttf"
        if not font_dst.exists():
            shutil.copyfile(font, font_dst)

        name = f"caption_{index:05d}.txt"
        (folder / name).write_text(
            text,
            encoding="utf-8",
        )
        if self.resolution == 1080:
            size = 44
        elif self.resolution == 720:
            size = 34
        else:
            size = 38

        enable = ""
        if window is not None:
            start, end = window
            if end - start < 0.5:
                return ""
            enable = (
                f":enable='between(t,{start:.3f},{end:.3f})'"
            )

        return (
            "drawtext=fontfile=font.ttf:"
            f"textfile={name}:"
            f"fontsize={size}:"
            "fontcolor=white:"
            "borderw=2:"
            "bordercolor=black@0.75:"
            "box=1:"
            "boxcolor=black@0.35:"
            "boxborderw=14:"
            "line_spacing=8:"
            "x=(w-text_w)/2:"
            "y=h-text_h-70"
            + enable
        )

    def clip_video_options(self, clip, folder, index, caption_window=None):
        options = studio.clip_filter(
            self.video_options(),
            clip,
        )
        caption = self.caption_filter(
            clip,
            folder,
            index,
            caption_window,
        )
        if caption:
            index = options.index("-vf") + 1
            options[index] += "," + caption
        return options

    def assemble_xfade(self, files, durations, output):
        if len(files) < 2:
            return False
        transition = min(
            0.45,
            min(durations) / 2.5,
        )
        if transition < 0.12:
            return False

        parts = []
        for index in range(len(files)):
            parts.append(
                f"[{index}:v]setpts=PTS-STARTPTS[v{index}]"
            )
            parts.append(
                f"[{index}:a]asetpts=PTS-STARTPTS[a{index}]"
            )

        video = "v0"
        audio = "a0"
        for index in range(1, len(files)):
            offset = (
                sum(durations[:index])
                - transition * index
            )
            if offset <= 0.05:
                return False
            parts.append(
                f"[{video}][v{index}]xfade="
                f"transition=fade:"
                f"duration={transition:.3f}:"
                f"offset={offset:.3f}"
                f"[vx{index}]"
            )
            parts.append(
                f"[{audio}][a{index}]acrossfade="
                f"d={transition:.3f}:"
                "c1=tri:c2=tri"
                f"[ax{index}]"
            )
            video = f"vx{index}"
            audio = f"ax{index}"

        command = [
            FFMPEG,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-y",
        ]
        for file in files:
            command.extend(["-i", str(file)])
        command.extend([
            "-filter_complex",
            ";".join(parts),
            "-map", f"[{video}]",
            "-map", f"[{audio}]",
            *self.codec_options(),
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output),
        ])
        self.execute(command)
        return True

    def postprocess(self, source, folder, output):
        has_audio, duration = self.media_info(source)
        volume = int(
            self.vlog_options.get("music_volume", 0)
        )
        use_music = (
            bool(self.vlog_options.get("music"))
            and volume > 0
        )
        if not use_music and not self.normalize_audio:
            return False
        if not has_audio and not use_music:
            return False
        if duration <= 0:
            raise RuntimeError(
                "Не удалось определить длительность ролика."
            )

        music_path = None
        if use_music:
            music_path = folder / "ambient.wav"
            music_engine.synthesize(
                music_path,
                duration,
            )

        command = [
            FFMPEG,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-y",
            "-i", str(source),
        ]
        if use_music:
            command.extend(["-i", str(music_path)])

        parts = []
        if use_music:
            gain = max(0.0, min(1.0, volume / 100.0))
            parts.append(
                f"[1:a]volume={gain:.3f}[m]"
            )
            if has_audio:
                parts.append(
                    "[m][0:a]sidechaincompress="
                    "threshold=0.04:ratio=8:"
                    "attack=25:release=420:"
                    "makeup=1[duck]"
                )
                parts.append(
                    "[0:a][duck]amix="
                    "inputs=2:duration=first:"
                    "dropout_transition=0[mix0]"
                )
                audio_label = "mix0"
            else:
                audio_label = "m"
        else:
            audio_label = "0:a"

        if self.normalize_audio:
            parts.append(
                f"[{audio_label}]loudnorm="
                "I=-16:TP=-1.5:LRA=11"
                "[aout]"
            )
            audio_label = "aout"

        if not audio_label:
            return False

        command.extend([
            "-filter_complex",
            ";".join(parts),
            "-map", "0:v:0",
            "-map", f"[{audio_label}]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output),
        ])
        self.execute(command)
        return True

    def run(self):
        partial = None
        post = None

        try:
            CACHE.mkdir(
                parents=True,
                exist_ok=True,
            )

            self.output.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            all_sources = set(self.sources.values())
            if self.source:
                all_sources.add(self.source)
            all_sources = {
                Path(item).resolve()
                for item in all_sources
            }

            if self.output.resolve() in all_sources:
                raise ValueError(
                    "Нельзя заменять исходное видео."
                )

            if self.output.exists():
                raise ValueError(
                    "Файл уже существует. "
                    "Выберите другое имя."
                )

            if self.encoder == "nvenc":
                try:
                    self.check_nvenc()

                except RuntimeError as error:
                    raise RuntimeError(
                        "NVIDIA NVENC недоступен.\n"
                        "Попробуйте выбрать CPU.\n\n"
                        + str(error)
                    )

            partial = self.output.with_name(
                self.output.stem
                + "_"
                + uuid.uuid4().hex[:10]
                + ".partial.mp4"
            )

            self.target_size = self.choose_target_size()

            clip_lengths = [
                float(clip["end"]) - float(clip["start"])
                for clip in self.clips
            ]
            transition = 0.0
            if (
                bool(self.vlog_options.get("transitions"))
                and len(self.clips) > 1
            ):
                transition = min(
                    0.45,
                    min(clip_lengths) / 2.5,
                )
                if transition < 0.12:
                    transition = 0.0

            with tempfile.TemporaryDirectory(
                dir=str(CACHE)
            ) as temporary:
                folder = Path(temporary)

                files = []
                total = len(self.clips)

                for index, clip in enumerate(
                    self.clips
                ):
                    self.check_cancel()

                    source = self.clip_source(clip)
                    if not Path(source).is_file():
                        raise ValueError(
                            "Исходное видео не найдено:\n" + source
                        )

                    start = float(clip["start"])
                    end = float(clip["end"])
                    duration = end - start

                    if start < 0 or duration <= 0:
                        raise ValueError(
                            "Неверные таймкоды."
                        )

                    label = Path(source).name
                    if clip.get("source"):
                        label = (
                            f"[{clip['source']}] {label}"
                        )
                    self.status.emit(
                        f"Монтаж: {index + 1}/{total}\n"
                        f"{label}\n"
                        f"{core.clock(start)} — "
                        f"{core.clock(end)}"
                    )

                    output = folder / (
                        f"clip_{index:05d}.mkv"
                    )

                    command = [
                        FFMPEG,
                        "-hide_banner",
                        "-loglevel", "error",
                        "-nostdin",
                        "-y",
                        "-ss", str(start),
                        "-i", source,
                        "-t", str(duration),
                        "-map", "0:v:0",
                        "-map", "0:a:0?",
                        "-map_metadata", "-1",
                        "-sn",
                        "-dn",
                        *self.clip_video_options(
                            clip,
                            folder,
                            index,
                            caption_window=(
                                (
                                    transition if index > 0 else 0.0
                                ) + 0.15,
                                duration
                                - (
                                    transition
                                    if index < total - 1
                                    else 0.0
                                )
                                - 0.15,
                            )
                            if self.vlog_options.get("captions")
                            else None,
                        ),
                        "-c:a", "pcm_s16le",
                        "-ar", "48000",
                        "-ac", "2",
                        str(output),
                    ]

                    self.execute(command, cwd=folder)

                    if (
                        not output.exists()
                        or output.stat().st_size < 1000
                    ):
                        raise RuntimeError(
                            "Не удалось создать фрагмент "
                            f"№{index + 1}."
                        )

                    files.append(output)

                    self.progress.emit(
                        int(
                            (index + 1)
                            / total
                            * 90
                        )
                    )

                self.check_cancel()

                infos = [
                    self.media_info(file)
                    for file in files
                ]
                durations = []
                for info, clip in zip(infos, self.clips):
                    length = info[1]
                    if length <= 0.05:
                        length = (
                            float(clip["end"])
                            - float(clip["start"])
                        )
                    durations.append(length)

                use_transitions = (
                    bool(
                        self.vlog_options.get("transitions")
                    )
                    and len(files) > 1
                    and all(info[0] for info in infos)
                )
                if use_transitions:
                    self.status.emit(
                        "Добавление плавных переходов..."
                    )
                    self.progress.emit(93)
                    use_transitions = self.assemble_xfade(
                        files,
                        durations,
                        partial,
                    )

                if not use_transitions:
                    self.status.emit(
                        "Склейка фрагментов..."
                    )
                    listing = folder / "clips.txt"
                    listing.write_text(
                        "\n".join(
                            f"file '{file.name}'"
                            for file in files
                        ),
                        encoding="utf-8",
                    )
                    self.execute([
                        FFMPEG,
                        "-hide_banner",
                        "-loglevel", "error",
                        "-nostdin",
                        "-y",
                        "-f", "concat",
                        "-safe", "1",
                        "-i", str(listing),
                        "-map", "0:v:0",
                        "-map", "0:a:0?",
                        "-c:v", "copy",
                        "-c:a", "aac",
                        "-b:a", "192k",
                        "-movflags", "+faststart",
                        str(partial),
                    ])

                self.progress.emit(96)

                self.check_cancel()

                if (
                    not partial.exists()
                    or partial.stat().st_size < 1000
                ):
                    raise RuntimeError(
                        "Ошибка создания итогового MP4."
                    )

                if self.output.exists():
                    raise RuntimeError(
                        "Файл назначения уже существует."
                    )

                needs_post = (
                    self.normalize_audio
                    or (
                        bool(
                            self.vlog_options.get("music")
                        )
                        and int(
                            self.vlog_options.get(
                                "music_volume", 0
                            )
                        ) > 0
                    )
                )
                final = partial
                if needs_post:
                    self.status.emit(
                        "Обработка звука и музыки..."
                    )
                    post = self.output.with_name(
                        self.output.stem
                        + "_"
                        + uuid.uuid4().hex[:10]
                        + ".post.mp4"
                    )
                    if self.postprocess(
                        partial,
                        folder,
                        post,
                    ):
                        final = post

                self.progress.emit(98)
                self.check_cancel()

                self.status.emit("Проверка итогового MP4...")
                studio.check_movie(final, self.limit_seconds)
                self.check_cancel()
                if final == partial:
                    partial.rename(self.output)
                else:
                    partial.unlink()
                    post.rename(self.output)

                self.progress.emit(100)

                self.completed.emit(
                    str(self.output)
                )

        except RenderCancelled:
            self.cancelled.emit()

        except Exception as error:
            self.failed.emit(str(error))

        finally:
            if partial and partial.exists():
                try:
                    partial.unlink()
                except OSError:
                    pass
            if post and post.exists():
                try:
                    post.unlink()
                except OSError:
                    pass


class RenderPanel(QWidget):
    def __init__(self, editor):
        super().__init__()

        self.editor = editor
        self.worker = None
        self.source = None
        self.sources = {}
        self.plan_text = ""
        self.vlog_mode = False

        layout = QVBoxLayout(self)
        layout.setSpacing(7)

        title = QLabel("✦ Монтаж и мини-редактор")
        title.setObjectName("title")

        layout.addWidget(title)

        self.controls = QWidget()
        controls = QVBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(6)

        layout.addWidget(self.controls, 1)

        load_row = QHBoxLayout()

        load = QPushButton("Открыть TXT")
        load.clicked.connect(self.load_plan)

        director = QPushButton("От режиссёра")
        director.clicked.connect(
            self.from_director
        )

        load_row.addWidget(load)
        load_row.addWidget(director)

        edl_button = QPushButton("Экспорт EDL")
        edl_button.setToolTip(
            "CMX 3600 EDL для VideoCraft, DaVinci Resolve и других NLE"
        )
        edl_button.clicked.connect(self.export_edl)
        load_row.addWidget(edl_button)

        controls.addLayout(load_row)

        self.remove_cuts = QCheckBox(
            "Учитывать раздел «Что вырезать»"
        )

        self.remove_cuts.setChecked(True)

        self.remove_cuts.toggled.connect(
            self.reparse
        )

        controls.addWidget(self.remove_cuts)

        self.anti_loop = QCheckBox(
            "Smart Anti-Loop — умные повторы"
        )

        self.anti_loop.setChecked(True)

        self.anti_loop.toggled.connect(
            self.update_info
        )

        controls.addWidget(self.anti_loop)

        limit_row = QHBoxLayout()
        limit_row.addWidget(QLabel('Строгий лимит:'))
        self.limit_box = QSpinBox()
        self.limit_box.setRange(0, 600)
        self.limit_box.setSpecialValueText('Авто')
        self.limit_box.setSuffix(' мин.')
        self.limit_box.setValue(self.editor.director.minutes.value())
        limit_row.addWidget(self.limit_box)
        controls.addLayout(limit_row)

        self.info = QLabel(
            "Загрузите план монтажа."
        )

        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.PlainText)

        self.info.setStyleSheet(
            "background: #151C2B;"
            "padding: 10px;"
            "border-radius: 8px;"
            "color: #C4B5FD;"
        )

        controls.addWidget(self.info)

        self.list = QListWidget()

        self.list.setMinimumHeight(115)

        self.list.itemChanged.connect(
            self.update_info
        )

        self.list.itemDoubleClicked.connect(
            self.preview
        )

        controls.addWidget(self.list, 1)
        self.limit_box.valueChanged.connect(self.update_info)

        edit_row = QHBoxLayout()

        for name, function in [
            ("＋", self.add_clip),
            ("Изм.", self.edit_clip),
            ("−", self.delete_clip),
            ("↑", lambda: self.move(-1)),
            ("↓", lambda: self.move(1)),
        ]:
            button = QPushButton(name)

            button.clicked.connect(function)

            edit_row.addWidget(button)

        controls.addLayout(edit_row)

        selection_row = QHBoxLayout()

        select_all = QPushButton("Выбрать все")

        select_all.clicked.connect(
            lambda: self.select_all(True)
        )

        select_none = QPushButton("Снять все")

        select_none.clicked.connect(
            lambda: self.select_all(False)
        )

        selection_row.addWidget(select_all)
        selection_row.addWidget(select_none)

        controls.addLayout(selection_row)

        self.resolution = QComboBox()

        self.resolution.addItem(
            "Оригинальное разрешение", 0
        )

        self.resolution.addItem(
            "1080p — Full HD", 1080
        )

        self.resolution.addItem(
            "720p — HD", 720
        )

        controls.addWidget(self.resolution)

        self.encoder = QComboBox()

        self.encoder.addItem(
            "CPU — H.264", "cpu"
        )

        self.encoder.addItem(
            "NVIDIA NVENC — H.264", "nvenc"
        )

        controls.addWidget(self.encoder)

        self.quality = QComboBox()

        self.quality.addItem(
            "Высокое качество", 18
        )

        self.quality.addItem(
            "Сбалансированное", 22
        )

        self.quality.addItem(
            "Быстрый черновик", 27
        )

        controls.addWidget(self.quality)

        self.render = QPushButton(
            "✦ СМОНТИРОВАТЬ ВИДЕО"
        )

        self.render.setObjectName("primary")

        self.render.clicked.connect(
            self.start_render
        )

        controls.addWidget(self.render)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

        self.progress.setStyleSheet(
            "QProgressBar {"
            "background: #182035;"
            "border: 1px solid #2B3857;"
            "border-radius: 6px;"
            "min-height: 19px;"
            "text-align: center;"
            "color: white;"
            "}"
            "QProgressBar::chunk {"
            "background: #8B5CF6;"
            "border-radius: 5px;"
            "}"
        )

        layout.addWidget(self.progress)

        self.status = QLabel(
            "Готов к работе"
        )

        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)

        layout.addWidget(self.status)

        self.stop_button = QPushButton(
            "Остановить рендеринг"
        )

        self.stop_button.setEnabled(False)

        self.stop_button.clicked.connect(
            self.stop_render
        )

        layout.addWidget(self.stop_button)

    # ----------------------------------------

    def error(self, text):
        QMessageBox.warning(
            self,
            "AutoCut AI",
            str(text),
        )

    def export_edl(self):
        clips = self.effective_clips()
        if not clips:
            self.error("Нет выбранных фрагментов для EDL.")
            return

        default = (
            Path(self.source).stem + ".edl"
            if self.source
            else "AutoCut.edl"
        )
        folder = ROOT / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Экспорт EDL",
            str(folder / default),
            "CMX 3600 EDL (*.edl);;Все файлы (*)",
        )
        if not path:
            return
        if not path.lower().endswith(".edl"):
            path += ".edl"
        try:
            edl_engine.write_edl(
                path,
                clips,
                sources=self.sources,
                fallback_source=self.source,
                title="AutoCut AI v1.0.0",
            )
        except Exception as error:
            self.error(str(error))
            return
        self.status.setText("EDL сохранён: " + path)

    def selected_source(self):
        row = self.editor.media.currentRow()

        if 0 <= row < len(self.editor.files):
            return self.editor.files[row]

        return None

    def source_path(self, clip):
        source_id = str(clip.get("source") or "").upper()
        if source_id and source_id in self.sources:
            return str(self.sources[source_id])
        if self.source:
            return str(self.source)
        return None

    def load_plan(self):
        source = self.selected_source()
        (ROOT / "exports" / "plans").mkdir(parents=True, exist_ok=True)

        file, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть план монтажа",
            str(ROOT / "exports" / "plans"),
            "План монтажа (*.txt);;Все файлы (*)",
        )

        if not file:
            return

        try:
            text = Path(file).read_text(
                encoding="utf-8-sig"
            )

            self.apply_plan(text, source)
            self.vlog_mode = False
            self.update_info()

        except Exception as error:
            self.error(error)

    def from_director(self):
        director = self.editor.director

        if not director.last_result:
            self.error(
                "Режиссёр ещё не создал план.\n"
                "Можно загрузить сохранённый TXT."
            )
            return False

        try:
            self.apply_plan(
                director.last_result,
                director.last_source or None,
            )
            if (
                self.plan_text != director.last_result
                or not self.list.count()
            ):
                return False
            self.vlog_mode = bool(
                getattr(director, "last_vlog", False)
            )
            self.update_info()
            return True
        except Exception as error:
            self.error(error)
            return False

    def apply_plan(self, text, source):
        clips = parse_plan(
            text,
            self.remove_cuts.isChecked(),
        )

        if not clips:
            self.error(
                "Не удалось распознать план.\n"
                "Ожидаются разделы «Вступление», "
                "«План монтажа» и заголовки эпизодов "
                "с диапазонами ЧЧ:ММ:СС."
            )
            return

        manifest = core.parse_sources(text)
        sources = {}
        if manifest:
            for source_id, info in manifest.items():
                path = Path(info["path"])
                if not path.is_file():
                    self.error(
                        "Не найден исходный файл "
                        f"{source_id}:\n{path}"
                    )
                    return
                sources[source_id] = path
            for clip in clips:
                clip_source = str(
                    clip.get("source") or ""
                ).upper()
                if not clip_source or clip_source not in sources:
                    self.error(
                        "В плане есть фрагмент без "
                        "известного источника."
                    )
                    return
        else:
            if not source:
                self.error(
                    "В плане нет раздела «ИСТОЧНИКИ».\n"
                    "Выберите исходное видео в медиатеке."
                )
                return
            if not Path(source).is_file():
                self.error(
                    "Исходное видео не найдено."
                )
                return

        self.source = str(source) if source else None
        self.sources = sources
        self.plan_text = text
        match = re.search(
            r'(?m)^Лимит в секундах:\s*(\d+)\s*$', text
        )
        if match:
            self.limit_box.setValue(int(match.group(1)) // 60)
        else:
            self.limit_box.setValue(
                self.editor.director.minutes.value()
            )

        self.list.blockSignals(True)

        self.list.clear()

        for clip in clips:
            self.insert_clip(clip)

        self.list.blockSignals(False)

        self.update_info()

        self.status.setText(
            "План загружен. Проверьте фрагменты."
        )

    def reparse(self, *args):
        if self.plan_text:
            self.apply_plan(
                self.plan_text,
                self.source,
            )

    # ----------------------------------------

    def clip_label(self, clip):
        replay = '[REPLAY]' in str(
            clip.get('title', '')
        ).upper()
        prefix = '↻ ' if replay else ''
        title = str(clip.get('title', '')).upper()
        if '[ZOOM]' in title:
            prefix += '🔍 '
        if '[BW]' in title:
            prefix += '◐ '
        if clip.get('source'):
            prefix = f"[{clip['source']}] " + prefix
        start = core.clock(clip["start"])
        end = core.clock(clip["end"])

        length = clip["end"] - clip["start"]

        return (
            f"{prefix}{start} — {end}  "
            f"({length:.1f} сек.)"
        )

    def insert_clip(self, clip):
        item = QListWidgetItem(
            self.clip_label(clip)
        )

        item.setFlags(
            item.flags()
            | Qt.ItemIsUserCheckable
        )

        item.setData(
            Qt.UserRole,
            clip,
        )

        item.setCheckState(
            Qt.Checked
        )

        item.setToolTip(
            clip.get("title", "")
        )

        self.list.addItem(item)

    def selected_clips(self):
        result = []

        for index in range(self.list.count()):
            item = self.list.item(index)

            if item.checkState() == Qt.Checked:
                result.append(
                    item.data(Qt.UserRole)
                )

        return result

    def effective_clips(self):
        clips = self.selected_clips()

        if self.anti_loop.isChecked():
            return clean_clips(clips)

        return clips

    def update_info(self, *args):
        clips = self.effective_clips()

        duration = sum(
            item["end"] - item["start"]
            for item in clips
        )

        if self.sources:
            filename = (
                f"Мульти-ролик: {len(self.sources)} "
                f"источник(ов)"
            )
        elif self.source:
            filename = Path(self.source).name
        else:
            filename = "Не выбрано"

        original = self.selected_clips()
        raw_duration = sum(
            c['end'] - c['start']
            for c in original
        )
        removed = raw_duration - duration
        limit = self.limit_box.value() * 60
        limit_text = timestamp(limit) if limit else 'Авто'
        if limit and duration > limit:
            verdict = '⚠ Превышение: ' + timestamp(duration-limit)
        else:
            verdict = '✓ Лимит не превышен'

        self.info.setText(
            f"Видео: {filename}\n"
            + (
                "Режим: Влог\n"
                if (
                    self.vlog_mode
                    or getattr(
                        self.editor,
                        "vlog_enabled",
                        False,
                    )
                )
                else ""
            )
            +
            f"Фрагментов: {len(clips)}\n"
            f"Длительность: {timestamp(duration)}\n"
            f"Убрано повторов: {timestamp(removed)}\n"
            f"Лимит: {limit_text}\n{verdict}"
        )

    def select_all(self, enabled):
        self.list.blockSignals(True)

        state = (
            Qt.Checked
            if enabled
            else Qt.Unchecked
        )

        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)

        self.list.blockSignals(False)

        self.update_info()

    def move(self, direction):
        row = self.list.currentRow()

        target = row + direction

        if row < 0:
            return

        if not 0 <= target < self.list.count():
            return

        item = self.list.takeItem(row)

        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)

        self.plan_text = ""

        self.update_info()

    def delete_clip(self):
        row = self.list.currentRow()

        if row >= 0:
            self.list.takeItem(row)

            self.plan_text = ""

            self.update_info()

    def ask_range(self, initial):
        value, ok = QInputDialog.getText(
            self,
            "Таймкоды фрагмента",
            "Введите начало и конец:",
            text=initial,
        )

        if not ok:
            return None

        found = ranges(value)

        if len(found) != 1:
            self.error(
                "Пример: 00:01:15 — 00:01:45"
            )
            return None

        return found[0]

    def add_clip(self):
        source = self.selected_source() or self.source

        if not source:
            self.error(
                "Сначала выберите видео."
            )
            return

        result = self.ask_range(
            "00:00:00 — 00:00:10"
        )

        if not result:
            return

        clip = {
            "start": result[0],
            "end": result[1],
            "title": "Ручной фрагмент",
        }
        for source_id, path in self.sources.items():
            if Path(path).resolve() == Path(source).resolve():
                clip["source"] = source_id
                break

        self.insert_clip(clip)

        self.plan_text = ""

        self.update_info()

    def edit_clip(self):
        item = self.list.currentItem()

        if not item:
            return

        clip = item.data(Qt.UserRole)

        initial = (
            core.clock(clip["start"])
            + " — "
            + core.clock(clip["end"])
        )

        result = self.ask_range(initial)

        if not result:
            return

        clip["start"] = result[0]
        clip["end"] = result[1]

        item.setData(Qt.UserRole, clip)

        item.setText(
            self.clip_label(clip)
        )

        self.plan_text = ""

        self.update_info()

    # ----------------------------------------

    def preview(self, item):
        clip = item.data(Qt.UserRole)
        source = self.source_path(clip)

        if not source:
            self.error("У фрагмента нет исходного файла.")
            return

        if source not in self.editor.files:
            self.error(
                "Добавьте исходник в медиатеку."
            )
            return

        row = self.editor.files.index(source)

        self.editor.media.setCurrentRow(row)

        self.editor.player.play_clip(
            source,
            clip.get("start", 0),
            clip.get(
                "end",
                clip.get("start", 0) + clip.get("duration", 0),
            ),
        )

    # ----------------------------------------

    def start_render(self):
        if self.worker is not None:
            return

        clips = self.effective_clips()

        if not clips:
            self.error(
                "Выберите хотя бы один фрагмент."
            )
            return

        vlog_mode = bool(
            self.vlog_mode
            or getattr(
                self.editor,
                "vlog_enabled",
                False,
            )
        )
        resolution = self.resolution.currentData()
        if vlog_mode and not resolution:
            resolution = 720

        for clip in clips:
            source = self.source_path(clip)
            if not source or not Path(source).is_file():
                self.error(
                    "Исходное видео не найдено:\n"
                    + str(source or "не указан")
                )
                return

        duration = sum(
            c["end"] - c["start"]
            for c in clips
        )

        strict_limit = self.limit_box.value() * 60
        if strict_limit and duration > strict_limit:
            self.error(
                'Превышена установленная длительность.\n\n'
                f'Задано: {timestamp(strict_limit)}\n'
                f'Получено: {timestamp(duration)}\n'
                f'Лишнее: {timestamp(duration-strict_limit)}\n\n'
                'Уберите слабые эпизоды или создайте новый план.'
            )
            return

        player_source = (
            self.editor.player
            .source()
            .toLocalFile()
        )
        player_duration = (
            self.editor.player.duration()
            / 1000
        )
        if player_source and player_duration > 0:
            for clip in clips:
                source = self.source_path(clip)
                if (
                    source
                    and Path(player_source).resolve()
                    == Path(source).resolve()
                    and clip["end"] > player_duration + 0.1
                ):
                    self.error(
                        "Один из фрагментов выходит "
                        "за пределы исходного видео:\n"
                        + self.clip_label(clip)
                    )
                    return

        EXPORTS.mkdir(
            parents=True,
            exist_ok=True,
        )

        if vlog_mode:
            name = "AutoCut_Vlog"
        elif self.sources:
            name = "AutoCut_MultiReel"
        else:
            name = Path(self.source).stem

        default = EXPORTS / (
            name + "_AutoCut.mp4"
        )

        auto = bool(getattr(self, "_auto_render", False))

        if auto:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            path = str(EXPORTS / f"AutoCut_Vlog_{stamp}.mp4")
            counter = 1
            while Path(path).exists():
                path = str(
                    EXPORTS
                    / f"AutoCut_Vlog_{stamp}_{counter}.mp4"
                )
                counter += 1
        else:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Экспорт видео",
                str(default),
                "MP4 (*.mp4)",
            )

            if not path:
                return

            if not path.lower().endswith(".mp4"):
                path += ".mp4"

            if Path(path).exists():
                self.error(
                    "Выберите новое имя файла.\n"
                    "Существующие видео не перезаписываются."
                )
                return

        if not auto:
            answer = QMessageBox.question(
                self,
                "Начать монтаж?",
                f"Фрагментов: {len(clips)}\n"
                f"Источников: "
                f"{len(self.sources) if self.sources else 1}\n"
                f"Длительность: {timestamp(duration)}\n"
                f"Кодировщик: {self.encoder.currentText()}\n"
                + (
                    f"Режим: Влог "
                    f"({resolution}p)\n\n"
                    if vlog_mode
                    else "\n"
                )
                +
                "Будет создан отдельный MP4-файл.\n"
                "Оригиналы останутся без изменений.\n\n"
                "Начать рендеринг?",
            )

            if answer != QMessageBox.Yes:
                return

        self.editor.player.pause()

        self.controls.setEnabled(False)

        self.stop_button.setEnabled(True)

        self.progress.setValue(0)

        self.status.setText(
            "Подготовка рендеринга..."
        )

        self.worker = RenderWorker(
            self.source,
            clips,
            path,
            self.encoder.currentData(),
            resolution,
            self.quality.currentData(),
            sources=self.sources,
            vlog_options=(
                {
                    "captions": bool(
                        getattr(
                            self.editor,
                            "vlog_captions",
                            True,
                        )
                    ),
                    "transitions": bool(
                        getattr(
                            self.editor,
                            "vlog_transitions",
                            True,
                        )
                    ),
                    "music": bool(
                        getattr(
                            self.editor,
                            "vlog_music",
                            True,
                        )
                    ),
                    "music_volume": int(
                        getattr(
                            self.editor,
                            "vlog_music_volume",
                            22,
                        )
                    ),
                }
                if vlog_mode
                else {}
            ),
            normalize_audio=bool(
                getattr(
                    self.editor,
                    "normalize_audio",
                    True,
                )
            ),
        )

        self.worker.limit_seconds = strict_limit
        self.worker.progress.connect(
            self.progress.setValue
        )

        self.worker.status.connect(
            self.status.setText
        )

        self.worker.completed.connect(
            self.completed
        )

        self.worker.failed.connect(
            self.failed
        )

        self.worker.cancelled.connect(
            self.cancelled
        )

        self.worker.finished.connect(
            self.finished
        )

        self.worker.start()

    def auto_render(self):
        self._auto_render = True
        try:
            self.start_render()
        finally:
            self._auto_render = False

    def stop_render(self):
        if self.worker:
            self.worker.requestInterruption()

            self.stop_button.setEnabled(False)

            self.status.setText(
                "Остановка рендеринга..."
            )

    def completed(self, path):
        self.status.setText(
            "✓ Видео успешно создано!"
        )

        self.editor.status.setText(
            "Экспорт завершён"
        )

        QMessageBox.information(
            self,
            "AutoCut AI",
            "Монтаж завершён!\n\n"
            + path,
        )

    def failed(self, text):
        self.status.setText(
            "Ошибка рендеринга"
        )

        self.error(text)

    def cancelled(self):
        self.status.setText(
            "Рендеринг остановлен"
        )

    def finished(self):
        if self.worker:
            self.worker.deleteLater()

        self.worker = None

        self.controls.setEnabled(True)

        self.stop_button.setEnabled(False)
