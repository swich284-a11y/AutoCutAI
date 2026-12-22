from pathlib import Path
import os
import sys
import subprocess
import shutil
import json
import hashlib
import ast
import tempfile

ROOT = Path(__file__).resolve().parent


# =====================================================
# AutoCut AI v0.2.2
# Автоматический установщик
# =====================================================

def install():
    print("=" * 55)
    print("       AutoCut AI — Update v0.2.2")
    print("=" * 55)

    main = ROOT / "app" / "main.py"
    module = ROOT / "app" / "events_panel.py"

    if os.name == "nt":
        python = ROOT / ".venv" / "Scripts" / "python.exe"
    else:
        python = ROOT / ".venv" / "bin" / "python"

    if not main.exists():
        raise SystemExit("Не найден app/main.py")

    if not python.exists():
        raise SystemExit("Не найдено окружение Python.")

    source = main.read_text(encoding="utf-8")

    if "from analysis_panel import AnalysisPanel" not in source:
        raise SystemExit(
            "Сначала необходимо установить v0.2.1"
        )

    installed = (
        "from events_panel import EventsPanel" in source
    )

    if not installed:
        required = [
            'tabs.addTab(settings, "⚙ API")',
            "    def closeEvent(self, event):",
        ]

        for text in required:
            if text not in source:
                raise SystemExit(
                    "Неизвестная версия приложения: " + text
                )

    print("[1/6] Резервное копирование...")

    backup = ROOT / "backups" / "v0.2.1"

    backup.mkdir(parents=True, exist_ok=True)

    if not installed and not (backup / "main.py").exists():
        shutil.copy2(main, backup / "main.py")

    if module.exists():
        shutil.copy2(
            module,
            backup / "events_panel_previous.py",
        )

    folders = [
        "cache/events",
        "cache/frames",
        "cache/audio",
        "exports/events",
        "engine",
    ]

    for folder in folders:
        (ROOT / folder).mkdir(
            parents=True,
            exist_ok=True,
        )

    print("[2/6] Установка FFmpeg и NumPy...")

    subprocess.check_call([
        str(python),
        "-m",
        "pip",
        "install",
        "imageio-ffmpeg>=0.5,<1",
        "numpy>=1.26,<3",
    ])

    print("[3/6] Проверка библиотек...")

    check = (
        "import numpy, imageio_ffmpeg, subprocess;"
        "subprocess.check_call("
        "[imageio_ffmpeg.get_ffmpeg_exe(), '-version'],"
        "stdout=subprocess.DEVNULL)"
    )

    subprocess.check_call([
        str(python),
        "-c",
        check,
    ])

    print("[4/6] Установка модуля анализа...")

    new_module = module.with_suffix(".new")

    shutil.copy2(
        Path(__file__).resolve(),
        new_module,
    )

    ast.parse(
        new_module.read_text(encoding="utf-8")
    )

    print("[5/6] Обновление интерфейса...")

    if not installed:
        source = source.replace(
            "from analysis_panel import AnalysisPanel",
            "from analysis_panel import AnalysisPanel\n"
            "from events_panel import EventsPanel",
            1,
        )

        source = source.replace(
            'tabs.addTab(settings, "⚙ API")',
            'self.events_panel = EventsPanel(self)\n'
            '        tabs.addTab('
            'self.events_panel, "События")\n'
            '        tabs.addTab(settings, "⚙ API")\n'
            '        tabs.tabBar().setUsesScrollButtons(True)',
            1,
        )

        source = source.replace(
            'tabs.addTab(chat_widget, "ИИ-ассистент")',
            'tabs.addTab(chat_widget, "ИИ-чат")',
        )

        source = source.replace(
            "    def closeEvent(self, event):",
            "    def closeEvent(self, event):\n"
            "        if self.events_panel.worker is not None:\n"
            "            self.show_error("
            '"Сначала остановите анализ событий.")\n'
            "            event.ignore()\n"
            "            return\n",
            1,
        )

        source = source.replace(
            "v0.2.1",
            "v0.2.2",
        )

    ast.parse(source)

    new_module.replace(module)

    subprocess.check_call(
        [
            str(python),
            "-c",
            "from events_panel import EventsPanel; "
            "print('EventsPanel OK')",
        ],
        cwd=str(ROOT / "app"),
    )

    temp_main = main.with_suffix(".tmp")

    temp_main.write_text(
        source,
        encoding="utf-8",
    )

    temp_main.replace(main)

    requirements = ROOT / "requirements.txt"

    if requirements.exists():
        text = requirements.read_text(
            encoding="utf-8"
        )

        for package in [
            "imageio-ffmpeg>=0.5,<1",
            "numpy>=1.26,<3",
        ]:
            name = package.split(">")[0]

            if name not in text:
                text = (
                    text.rstrip()
                    + "\n"
                    + package
                    + "\n"
                )

        requirements.write_text(
            text,
            encoding="utf-8",
        )

    print("[6/6] Установка завершена!")
    print()
    print("AutoCut AI v0.2.2")
    print("Добавлен анализ событий.")
    print("Запуск приложения...")
    print()

    subprocess.run([
        str(python),
        str(main),
    ])


if __name__ == "__main__":
    install()
    sys.exit(0)


# =====================================================
# Модуль анализа событий
# =====================================================

import numpy as np
import imageio_ffmpeg

from PySide6.QtCore import (
    Qt,
    QThread,
    Signal,
)

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QProgressBar,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QFileDialog,
)


from paths import ROOT

CACHE = ROOT / "cache" / "events"

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

WIDTH = 160
HEIGHT = 90


def timestamp(seconds):
    seconds = max(0, int(seconds))

    hours = seconds // 3600
    minutes = (seconds // 60) % 60
    seconds = seconds % 60

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{seconds:02}"
    )


def cache_file(path, fps, use_laughter=True, laughter_sensitivity=55):
    file = Path(path)
    stat = file.stat()

    value = (
        f"events-v4|{file.resolve()}|"
        f"{stat.st_size}|"
        f"{stat.st_mtime_ns}|"
        f"{fps}|laugher:"
        f"{int(bool(use_laughter))}:"
        f"{int(laughter_sensitivity)}"
    )

    key = hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()

    return CACHE / f"{key}.json"


class Cancelled(Exception):
    pass


# =====================================================
# Фоновая обработка видео
# =====================================================

class EventWorker(QThread):
    progress = Signal(int)
    status = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        path,
        fps,
        duration,
        use_laughter=True,
        laughter_sensitivity=55,
    ):
        super().__init__()

        self.path = path
        self.fps = fps
        self.duration = duration
        self.use_laughter = use_laughter
        self.laughter_sensitivity = int(laughter_sensitivity)
        self.laughter_warning = ""

    def check_cancel(self):
        if self.isInterruptionRequested():
            raise Cancelled()

    def stream(self, arguments, block_size):
        command = [
            FFMPEG,
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            self.path,
            *arguments,
            "pipe:1",
        ]

        options = {}

        if os.name == "nt":
            options["creationflags"] = (
                subprocess.CREATE_NO_WINDOW
            )

        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=errors,
                **options,
            )

            try:
                while True:
                    self.check_cancel()

                    data = process.stdout.read(
                        block_size
                    )

                    if not data:
                        break

                    yield data

                code = process.wait()

                if code != 0:
                    errors.seek(0)

                    message = errors.read(3000).decode(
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

                if process.stdout:
                    process.stdout.close()

    # -------------------------------------------------
    # Анализ изображения
    # -------------------------------------------------

    def analyze_video(self):
        self.status.emit(
            "Анализ изображения..."
        )

        args = [
            "-map", "0:v:0",
            "-an",
            "-vf",
            f"fps={self.fps},"
            f"scale={WIDTH}:{HEIGHT},"
            "format=gray",
            "-pix_fmt", "gray",
            "-f", "rawvideo",
        ]

        frame_size = WIDTH * HEIGHT

        previous = None
        previous_hist = None

        events = []

        frame_number = 0

        last_motion = -10
        last_scene = -10

        for raw in self.stream(args, frame_size):
            self.check_cancel()

            if len(raw) != frame_size:
                break

            frame = np.frombuffer(
                raw,
                dtype=np.uint8,
            ).astype(np.int16)

            time = frame_number / self.fps

            histogram = np.bincount(
                frame // 16,
                minlength=16,
            ).astype(np.float32)

            histogram /= frame_size

            if previous is not None:
                movement = float(
                    np.mean(
                        np.abs(frame - previous)
                    )
                )

                scene_change = float(
                    np.sum(
                        np.abs(
                            histogram - previous_hist
                        )
                    ) / 2
                )

                if (
                    scene_change > 0.40
                    and movement > 27
                    and time - last_scene >= 1
                ):
                    events.append({
                        "type": "scene",
                        "time": round(time, 2),
                        "score": round(scene_change, 3),
                    })

                    last_scene = time

                elif (
                    movement > 20
                    and time - last_motion >= 3
                ):
                    events.append({
                        "type": "motion",
                        "time": round(time, 2),
                        "score": round(movement, 2),
                    })

                    last_motion = time

            previous = frame
            previous_hist = histogram

            frame_number += 1

            if frame_number % (self.fps * 3) == 0:
                if self.duration > 0:
                    percent = int(
                        time / self.duration * 60
                    )

                    self.progress.emit(
                        min(59, percent)
                    )

                self.status.emit(
                    "Анализ кадров: "
                    + timestamp(time)
                )

        if frame_number == 0:
            raise RuntimeError(
                "Не удалось прочитать видео."
            )

        return events, frame_number / self.fps

    # -------------------------------------------------
    # Анализ аудиодорожки
    # -------------------------------------------------

    def analyze_audio(self, duration):
        self.status.emit(
            "Анализ звуковой дорожки..."
        )

        self.progress.emit(60)

        args = [
            "-map", "0:a:0",
            "-vn",
            "-ac", "1",
            "-ar", "16000",
            "-f", "s16le",
        ]

        levels = []
        audio_samples = []

        position = 0.0

        for raw in self.stream(args, 16000):
            self.check_cancel()

            if len(raw) < 2:
                break

            samples = np.frombuffer(
                raw[:len(raw) // 2 * 2],
                dtype="<i2",
            ).astype(np.float32)

            samples /= 32768.0
            audio_samples.append(samples)

            rms = float(
                np.sqrt(
                    np.mean(samples * samples)
                )
            )

            db = float(
                20 * np.log10(
                    max(rms, 0.000001)
                )
            )

            levels.append({
                "time": position,
                "db": db,
            })

            position += len(samples) / 16000

            if len(levels) % 10 == 0:
                percent = (
                    60
                    + int(
                        position
                        / max(duration, 1)
                        * 35
                    )
                )

                self.progress.emit(
                    min(94, percent)
                )

                self.status.emit(
                    "Анализ звука: "
                    + timestamp(position)
                )

        events = []

        if not levels:
            return events

        if self.use_laughter and audio_samples:
            try:
                import laughter

                if not laughter.available():
                    raise RuntimeError(
                        "onnxruntime или модель YAMNet не найдены."
                    )

                self.status.emit("Поиск смеха (YAMNet)...")
                self.progress.emit(96)

                audio = np.concatenate(audio_samples)
                events.extend(
                    laughter.detect_laughter(
                        audio,
                        sensitivity=self.laughter_sensitivity,
                    )
                )
            except Exception as error:
                self.laughter_warning = str(error)

        active_levels = [
            item["db"]
            for item in levels
            if item["db"] > -50
        ]

        if active_levels:
            baseline = float(
                np.median(active_levels)
            )
        else:
            baseline = -40

        loud_threshold = max(
            -23,
            min(-8, baseline + 9),
        )

        silence_threshold = -42

        silence_start = None
        last_loud = -10

        for item in levels:
            self.check_cancel()

            time = item["time"]
            db = item["db"]

            if db < silence_threshold:
                if silence_start is None:
                    silence_start = time

            elif silence_start is not None:
                length = time - silence_start

                if length >= 3:
                    events.append({
                        "type": "silence",
                        "time": round(
                            silence_start, 2
                        ),
                        "duration": round(length, 2),
                    })

                silence_start = None

            if (
                db >= loud_threshold
                and time - last_loud >= 3
            ):
                events.append({
                    "type": "loud",
                    "time": round(time, 2),
                    "db": round(db, 2),
                })

                last_loud = time

        if silence_start is not None:
            length = position - silence_start

            if length >= 3:
                events.append({
                    "type": "silence",
                    "time": round(silence_start, 2),
                    "duration": round(length, 2),
                })

        return events

    # -------------------------------------------------
    # Поиск потенциально интересных моментов
    # -------------------------------------------------

    def find_highlights(self, events, duration):
        movement = [
            item["time"]
            for item in events
            if item["type"] in ("motion", "scene")
        ]

        loud = [
            item["time"]
            for item in events
            if item["type"] == "loud"
        ]

        result = []

        index = 0
        last = -20

        for time in loud:
            self.check_cancel()

            while (
                index < len(movement)
                and movement[index] < time - 3
            ):
                index += 1

            if (
                index < len(movement)
                and movement[index] <= time + 3
                and time - last >= 8
                and time < duration
            ):
                result.append({
                    "type": "highlight",
                    "time": round(time, 2),
                    "start": round(
                        max(0, time - 7), 2
                    ),
                    "end": round(
                        min(duration, time + 5), 2
                    ),
                    "reason": "motion_and_loud_sound",
                })

                last = time

        return result

    # -------------------------------------------------
    # Основной процесс
    # -------------------------------------------------

    def run(self):
        try:
            CACHE.mkdir(
                parents=True,
                exist_ok=True,
            )

            cache = cache_file(
                self.path,
                self.fps,
                self.use_laughter,
                self.laughter_sensitivity,
            )

            if cache.exists():
                try:
                    data = json.loads(
                        cache.read_text(
                            encoding="utf-8"
                        )
                    )

                    if (
                        isinstance(data, dict)
                        and isinstance(
                            data.get("events"),
                            list,
                        )
                    ):
                        self.status.emit(
                            "Загрузка из кэша..."
                        )

                        self.progress.emit(100)
                        self.completed.emit(data)
                        return

                except (ValueError, OSError):
                    pass

            events, duration = self.analyze_video()

            self.check_cancel()

            audio_warning = ""

            try:
                audio = self.analyze_audio(
                    duration
                )

                events.extend(audio)

            except RuntimeError as error:
                audio_warning = str(error)

            self.check_cancel()

            self.progress.emit(95)

            self.status.emit(
                "Поиск интересных моментов..."
            )

            events.sort(
                key=lambda item: item["time"]
            )

            highlights = self.find_highlights(
                events,
                duration,
            )

            events.extend(highlights)

            events.sort(
                key=lambda item: item["time"]
            )

            result = {
                "version": "0.3.0",
                "source": self.path,
                "duration": duration,
                "analysis_fps": self.fps,
                "audio_warning": audio_warning,
                "laughter_warning": self.laughter_warning,
                "use_laughter": bool(self.use_laughter),
                "laughter_sensitivity": self.laughter_sensitivity,
                "events": events,
            }

            self.check_cancel()

            if not audio_warning and not self.laughter_warning:
                temporary = cache.with_suffix(
                    ".tmp"
                )

                temporary.write_text(
                    json.dumps(
                        result,
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

                temporary.replace(cache)

            self.progress.emit(100)
            self.completed.emit(result)

        except Cancelled:
            return

        except Exception as error:
            self.failed.emit(str(error))


# =====================================================
# Интерфейс анализа событий
# =====================================================

class EventsPanel(QWidget):
    def __init__(self, editor):
        super().__init__()

        self.editor = editor
        self.worker = None
        self.result = None
        self.cancelled = False

        layout = QVBoxLayout(self)
        layout.setSpacing(9)

        title = QLabel("✦ Анализ событий")
        title.setObjectName("title")

        layout.addWidget(title)

        description = QLabel(
            "Локальный анализ видео и звука"
        )

        description.setObjectName("muted")
        description.setWordWrap(True)

        layout.addWidget(description)

        # Режим анализа

        self.mode = QComboBox()

        self.mode.addItem(
            "Быстрый — 1 кадр/сек", 1
        )

        self.mode.addItem(
            "Стандартный — 3 кадра/сек", 3
        )

        self.mode.addItem(
            "Подробный — 6 кадров/сек", 6
        )

        self.mode.addItem(
            "Максимальный — 10 кадров/сек", 10
        )

        self.mode.setCurrentIndex(1)

        layout.addWidget(self.mode)

        # Кнопки

        self.start_button = QPushButton(
            "✦ Найти события"
        )

        self.start_button.setObjectName(
            "primary"
        )

        self.start_button.clicked.connect(
            self.start
        )

        layout.addWidget(self.start_button)

        self.stop_button = QPushButton(
            "Остановить"
        )

        self.stop_button.setEnabled(False)

        self.stop_button.clicked.connect(
            self.stop
        )

        layout.addWidget(self.stop_button)

        # Прогресс

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

        self.progress.setStyleSheet(
            "QProgressBar {"
            "background: #182035;"
            "border: 1px solid #2B3857;"
            "border-radius: 6px;"
            "min-height: 18px;"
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
            "Выберите видео в медиатеке."
        )

        self.status.setWordWrap(True)
        self.status.setObjectName("muted")

        layout.addWidget(self.status)

        self.statistics = QLabel(
            "События пока не найдены"
        )

        self.statistics.setWordWrap(True)

        self.statistics.setStyleSheet(
            "background: #151C2B;"
            "border-radius: 8px;"
            "padding: 10px;"
            "color: #C4B5FD;"
        )

        layout.addWidget(self.statistics)

        # Фильтры

        self.filter = QComboBox()

        self.filter.addItem(
            "Все события", "all"
        )

        self.filter.addItem(
            "⚡ Интересные моменты", "highlight"
        )

        self.filter.addItem(
            "🎬 Смены сцен", "scene"
        )

        self.filter.addItem(
            "🏃 Движение", "motion"
        )

        self.filter.addItem(
            "🔊 Громкие звуки", "loud"
        )

        self.filter.addItem(
            "😂 Смех (YAMNet)", "laughter"
        )

        self.filter.addItem(
            "🔇 Тишина", "silence"
        )

        self.filter.currentIndexChanged.connect(
            self.show_results
        )

        layout.addWidget(self.filter)

        # Список событий

        self.list = QListWidget()
        self.list.setWordWrap(True)

        self.list.itemDoubleClicked.connect(
            self.jump
        )

        layout.addWidget(self.list, 1)

        self.export_button = QPushButton(
            "Сохранить результаты"
        )

        self.export_button.setEnabled(False)

        self.export_button.clicked.connect(
            self.export
        )

        layout.addWidget(self.export_button)

    # -------------------------------------------------

    def start(self):
        if self.worker is not None:
            return

        row = self.editor.media.currentRow()

        if not 0 <= row < len(self.editor.files):
            QMessageBox.information(
                self,
                "AutoCut AI",
                "Сначала выберите видео.",
            )
            return

        path = self.editor.files[row]

        if not Path(path).is_file():
            QMessageBox.warning(
                self,
                "Ошибка",
                "Исходное видео не найдено.",
            )
            return

        self.cancelled = False
        self.result = None

        self.list.clear()
        self.statistics.clear()
        self.progress.setValue(0)

        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.mode.setEnabled(False)
        self.export_button.setEnabled(False)

        self.status.setText(
            "Подготовка FFmpeg..."
        )

        duration = (
            self.editor.player.duration() / 1000
        )

        self.worker = EventWorker(
            path,
            self.mode.currentData(),
            duration,
            use_laughter=getattr(
                self.editor, "laughter_enabled", True
            ),
            laughter_sensitivity=getattr(
                self.editor, "laughter_sensitivity", 55
            ),
        )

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
            self.error
        )

        self.worker.finished.connect(
            self.finished
        )

        self.worker.start()

    # -------------------------------------------------

    def stop(self):
        if self.worker:
            self.cancelled = True

            self.worker.requestInterruption()

            self.stop_button.setEnabled(False)

            self.status.setText(
                "Остановка анализа..."
            )

    # -------------------------------------------------

    def completed(self, data):
        if self.cancelled:
            return

        self.result = data

        events = data["events"]

        def count(kind):
            return sum(
                1
                for item in events
                if item["type"] == kind
            )

        self.statistics.setText(
            f"⚡ Интересных: {count('highlight')}\n"
            f"🎬 Смен сцен: {count('scene')}\n"
            f"🏃 Движений: {count('motion')}\n"
            f"🔊 Громких звуков: {count('loud')}\n"
            f"😂 Смеха: {count('laughter')}\n"
            f"🔇 Длинных пауз: {count('silence')}"
        )

        self.status.setText(
            "✓ " + Path(data["source"]).name
        )

        self.export_button.setEnabled(True)

        self.show_results()

        self.editor.status.setText(
            "Анализ событий завершён"
        )

        if data.get("audio_warning"):
            QMessageBox.warning(
                self,
                "Анализ звука",
                "Видео обработано, но аудиодорожку "
                "прочитать не удалось.\n\n"
                + data["audio_warning"],
            )

        if data.get("laughter_warning"):
            QMessageBox.warning(
                self,
                "Поиск смеха",
                "Видео обработано, но детектор смеха "
                "не сработал.\n\n"
                + data["laughter_warning"],
            )

    # -------------------------------------------------

    def show_results(self, *args):
        self.list.clear()

        if not self.result:
            return

        selected = self.filter.currentData()

        names = {
            "scene": "🎬 Смена сцены",
            "motion": "🏃 Движение",
            "loud": "🔊 Громкий звук",
            "silence": "🔇 Тишина",
            "highlight": "⚡ Активное событие",
            "laughter": "😂 Смех",
        }

        for event in self.result["events"]:
            kind = event["type"]

            if selected != "all" and kind != selected:
                continue

            text = (
                timestamp(event["time"])
                + "  "
                + names.get(kind, kind)
            )

            if kind == "silence":
                text += (
                    f' — {event["duration"]:.1f} сек.'
                )

            if kind == "loud":
                text += (
                    f' ({event["db"]:.1f} дБ)'
                )

            if kind == "laughter":
                score = float(event.get("score", 0))
                text += (
                    f' — {event["duration"]:.1f} сек.'
                    f' (уверенность {score:.2f})'
                )

            item = QListWidgetItem(text)

            item.setData(
                Qt.UserRole,
                event["time"],
            )

            self.list.addItem(item)

    # -------------------------------------------------

    def jump(self, item):
        if not self.result:
            return

        path = self.result["source"]

        if path not in self.editor.files:
            QMessageBox.information(
                self,
                "AutoCut AI",
                "Добавьте исходное видео в проект.",
            )
            return

        row = self.editor.files.index(path)

        self.editor.media.setCurrentRow(row)

        seconds = item.data(Qt.UserRole)

        position = int(
            max(0, seconds - 2) * 1000
        )

        self.editor.player.setPosition(
            position
        )

        self.editor.player.play()

    # -------------------------------------------------

    def error(self, message):
        self.status.setText(
            "Ошибка анализа"
        )

        QMessageBox.warning(
            self,
            "AutoCut AI",
            message,
        )

    # -------------------------------------------------

    def finished(self):
        if self.cancelled:
            self.status.setText(
                "Анализ остановлен"
            )

        if self.worker:
            self.worker.deleteLater()

        self.worker = None

        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.mode.setEnabled(True)

    # -------------------------------------------------

    def export(self):
        if not self.result:
            return

        name = Path(
            self.result["source"]
        ).stem
        (ROOT / "exports" / "events").mkdir(parents=True, exist_ok=True)

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить результаты",
            str(
                ROOT
                / "exports"
                / "events"
                / f"{name}_events.json"
            ),
            "JSON (*.json)",
        )

        if not path:
            return

        try:
            Path(path).write_text(
                json.dumps(
                    self.result,
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            self.status.setText(
                "✓ Результаты сохранены"
            )

        except OSError as error:
            self.error(str(error))


# Конец AutoCut AI v0.2.2
