from pathlib import Path
import os
import re
import subprocess
import tempfile
import uuid

from paths import ROOT

import imageio_ffmpeg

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

    def check_cancel(self):
        if self.isInterruptionRequested():
            raise RenderCancelled()

    def execute(self, command):
        self.check_cancel()

        options = {}

        if os.name == "nt":
            options["creationflags"] = (
                subprocess.CREATE_NO_WINDOW
            )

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

        if self.resolution == 720:
            filters = (
                "scale=-2:720,"
                "setsar=1,fps=30,format=yuv420p"
            )

        elif self.resolution == 1080:
            filters = (
                "scale=-2:1080,"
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

    def clip_source(self, clip):
        source_id = str(clip.get("source") or "").upper()
        if source_id and source_id in self.sources:
            return self.sources[source_id]
        if self.source:
            return self.source
        raise ValueError(
            "У фрагмента не указан исходный файл."
        )

    def run(self):
        partial = None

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
                        *studio.clip_filter(
                            self.video_options(),
                            clip,
                        ),
                        "-c:a", "pcm_s16le",
                        "-ar", "48000",
                        "-ac", "2",
                        str(output),
                    ]

                    self.execute(command)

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

                self.progress.emit(98)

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

                self.status.emit("Проверка итогового MP4...")
                studio.check_movie(partial, self.limit_seconds)
                self.check_cancel()
                partial.rename(self.output)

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


class RenderPanel(QWidget):
    def __init__(self, editor):
        super().__init__()

        self.editor = editor
        self.worker = None
        self.source = None
        self.sources = {}
        self.plan_text = ""

        layout = QVBoxLayout(self)
        layout.setSpacing(7)

        title = QLabel("✦ Автоматический монтаж")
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

        except Exception as error:
            self.error(error)

    def from_director(self):
        director = self.editor.director

        if not director.last_result:
            self.error(
                "Режиссёр ещё не создал план.\n"
                "Можно загрузить сохранённый TXT."
            )
            return

        try:
            self.apply_plan(
                director.last_result,
                director.last_source or None,
            )
        except Exception as error:
            self.error(error)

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

        if self.sources:
            name = "AutoCut_MultiReel"
        else:
            name = Path(self.source).stem

        default = EXPORTS / (
            name + "_AutoCut.mp4"
        )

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

        answer = QMessageBox.question(
            self,
            "Начать монтаж?",
            f"Фрагментов: {len(clips)}\n"
            f"Источников: "
            f"{len(self.sources) if self.sources else 1}\n"
            f"Длительность: {timestamp(duration)}\n"
            f"Кодировщик: {self.encoder.currentText()}\n\n"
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
            self.resolution.currentData(),
            self.quality.currentData(),
            sources=self.sources,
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
