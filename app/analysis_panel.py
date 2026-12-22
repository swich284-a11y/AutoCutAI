
from pathlib import Path
import subprocess
import hashlib
import json
import os

from PySide6.QtCore import (
    Qt, QThread, Signal
)

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout,
    QLabel, QPushButton,
    QComboBox, QProgressBar,
    QListWidget, QListWidgetItem,
    QLineEdit, QFileDialog,
    QMessageBox
)

from paths import ROOT

MODEL_DIR = ROOT / "models" / "whisper"
CACHE_DIR = ROOT / "cache" / "transcripts"
_MODEL_CACHE = {}


def timestamp(seconds):
    seconds = max(0, int(seconds))
    return (
        f"{seconds // 3600:02}:"
        f"{(seconds // 60) % 60:02}:"
        f"{seconds % 60:02}"
    )


def detect_gpu():
    try:
        options = {}

        if os.name == "nt":
            options["creationflags"] = (
                subprocess.CREATE_NO_WINDOW
            )

        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            **options,
        )

        if result.returncode == 0:
            return result.stdout.strip()

    except Exception:
        pass

    return "NVIDIA GPU не определена"


def cache_path(path, model, language):
    file = Path(path)
    stat = file.stat()

    value = (
        f"{file.resolve()}|"
        f"{stat.st_size}|"
        f"{stat.st_mtime_ns}|"
        f"{model}|{language}"
    )

    digest = hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()

    return CACHE_DIR / f"{digest}.json"


class TranscriptionWorker(QThread):
    progress = Signal(int)
    status = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, path, model, language, device):
        super().__init__()

        self.path = path
        self.model = model
        self.language = language
        self.device = device

    def run(self):
        try:
            from faster_whisper import WhisperModel

            cache = cache_path(
                self.path,
                self.model,
                self.language,
            )

            if cache.exists():
                try:
                    data = json.loads(
                        cache.read_text(encoding="utf-8")
                    )

                    if isinstance(data.get("segments"), list):
                        self.status.emit(
                            "Загрузка сохранённого анализа..."
                        )
                        self.progress.emit(100)
                        self.completed.emit(data)
                        return

                except (ValueError, OSError, AttributeError):
                    pass

            self.status.emit(
                "Загрузка модели. При первом запуске "
                "она скачивается из интернета..."
            )

            options = {
                "device": self.device,
                "download_root": str(MODEL_DIR),
                "cpu_threads": max(
                    1, min(6, (os.cpu_count() or 4) // 2)
                ),
            }

            if self.device == "cuda":
                options["compute_type"] = "float16"
            else:
                options["compute_type"] = "int8"

            cache_key = (
                self.model,
                self.device,
                options.get("compute_type"),
            )
            model = _MODEL_CACHE.get(cache_key)
            if model is None:
                model = WhisperModel(
                    self.model,
                    **options,
                )
                _MODEL_CACHE[cache_key] = model

            if self.isInterruptionRequested():
                return

            self.status.emit(
                "Анализ звуковой дорожки..."
            )

            segments, info = model.transcribe(
                self.path,
                language=self.language,
                beam_size=3,
                word_timestamps=True,
                vad_filter=True,
            )

            duration = float(info.duration or 1)

            result = {
                "version": "0.2.1",
                "source": self.path,
                "language": info.language,
                "duration": duration,
                "model": self.model,
                "segments": [],
            }

            for segment in segments:
                if self.isInterruptionRequested():
                    return

                words = []

                for word in segment.words or []:
                    words.append({
                        "start": float(word.start),
                        "end": float(word.end),
                        "word": word.word,
                        "probability": float(word.probability),
                    })

                result["segments"].append({
                    "start": float(segment.start),
                    "end": float(segment.end),
                    "text": segment.text.strip(),
                    "words": words,
                })

                percent = min(
                    99,
                    int(segment.end / duration * 100),
                )

                self.progress.emit(percent)

                self.status.emit(
                    f"Распознано: "
                    f"{timestamp(segment.end)} / "
                    f"{timestamp(duration)}"
                )

            if self.isInterruptionRequested():
                return

            self.status.emit("Сохранение результата...")

            CACHE_DIR.mkdir(
                parents=True,
                exist_ok=True,
            )

            temporary = cache.with_suffix(".tmp")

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

        except Exception as error:
            message = str(error)

            if self.device == "cuda":
                message += (
                    "\n\nЕсли отсутствуют библиотеки CUDA "
                    "или cuDNN, выберите режим CPU."
                )

            self.failed.emit(message)


class AnalysisPanel(QWidget):
    def __init__(self, editor):
        super().__init__()

        self.editor = editor
        self.worker = None
        self.result = None
        self.cancelled = False

        layout = QVBoxLayout(self)
        layout.setSpacing(9)

        title = QLabel("✦ Анализ видео")
        title.setObjectName("title")
        layout.addWidget(title)

        self.gpu = QLabel(detect_gpu())
        self.gpu.setWordWrap(True)
        self.gpu.setObjectName("muted")
        layout.addWidget(self.gpu)

        layout.addWidget(QLabel("Модель распознавания"))

        self.model = QComboBox()

        self.model.addItem("Tiny — быстрая", "tiny")
        self.model.addItem("Base — лёгкая", "base")
        self.model.addItem("Small — рекомендуется", "small")
        self.model.addItem("Medium", "medium")
        self.model.addItem("Large-v3-Turbo", "turbo")
        self.model.addItem("Large-v3", "large-v3")

        self.model.setCurrentIndex(2)

        layout.addWidget(self.model)

        self.language = QComboBox()
        self.language.addItem("Русский", "ru")
        self.language.addItem("Английский", "en")
        self.language.addItem("Автоопределение", None)

        layout.addWidget(self.language)

        self.device = QComboBox()

        self.device.addItem(
            "CPU — совместимый режим", "cpu"
        )

        self.device.addItem(
            "GPU — NVIDIA CUDA", "cuda"
        )

        layout.addWidget(self.device)

        self.start_button = QPushButton(
            "✦ Анализировать видео"
        )
        self.start_button.setObjectName("primary")

        self.start_button.clicked.connect(
            self.start_analysis
        )

        layout.addWidget(self.start_button)

        self.stop_button = QPushButton(
            "Остановить анализ"
        )
        self.stop_button.setEnabled(False)

        self.stop_button.clicked.connect(
            self.cancel_analysis
        )

        layout.addWidget(self.stop_button)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

        self.progress.setStyleSheet("""
            QProgressBar {
                background: #182035;
                border: 1px solid #2B3857;
                border-radius: 6px;
                min-height: 18px;
                text-align: center;
                color: white;
            }
            QProgressBar::chunk {
                background: #8B5CF6;
                border-radius: 5px;
            }
        """)

        layout.addWidget(self.progress)

        self.status = QLabel(
            "Выберите видео в медиатеке."
        )
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")

        layout.addWidget(self.status)

        self.search = QLineEdit()
        self.search.setPlaceholderText(
            "Поиск по репликам..."
        )

        self.search.textChanged.connect(
            self.filter_results
        )

        layout.addWidget(self.search)

        self.sentences = QListWidget()
        self.sentences.setWordWrap(True)

        self.sentences.itemDoubleClicked.connect(
            self.jump_to_sentence
        )

        layout.addWidget(self.sentences, 1)

        self.export_button = QPushButton(
            "Сохранить расшифровку"
        )
        self.export_button.setEnabled(False)

        self.export_button.clicked.connect(
            self.export_text
        )

        layout.addWidget(self.export_button)

    def start_analysis(self):
        if self.worker is not None:
            return

        row = self.editor.media.currentRow()

        if row < 0 or row >= len(self.editor.files):
            QMessageBox.information(
                self,
                "AutoCut AI",
                "Сначала выберите видео в медиатеке.",
            )
            return

        path = self.editor.files[row]

        if not Path(path).is_file():
            QMessageBox.warning(
                self,
                "Ошибка",
                "Видеофайл не найден.",
            )
            return

        self.cancelled = False
        self.result = None
        self.sentences.clear()
        self.search.clear()
        self.progress.setValue(0)
        self.export_button.setEnabled(False)

        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)

        self.status.setText(
            "Подготовка к анализу..."
        )

        self.worker = TranscriptionWorker(
            path,
            self.model.currentData(),
            self.language.currentData(),
            self.device.currentData(),
        )

        self.worker.progress.connect(
            self.progress.setValue
        )

        self.worker.status.connect(
            self.status.setText
        )

        self.worker.completed.connect(
            self.analysis_completed
        )

        self.worker.failed.connect(
            self.analysis_error
        )

        self.worker.finished.connect(
            self.analysis_finished
        )

        self.worker.start()

    def cancel_analysis(self):
        if self.worker:
            self.cancelled = True
            self.worker.requestInterruption()

            self.status.setText(
                "Остановка после текущей операции..."
            )

            self.stop_button.setEnabled(False)

    def analysis_completed(self, data):
        if self.cancelled:
            return

        self.result = data
        self.sentences.clear()

        for segment in data["segments"]:
            line = (
                f'{timestamp(segment["start"])}  '
                f'{segment["text"]}'
            )

            item = QListWidgetItem(line)

            item.setData(
                Qt.UserRole,
                segment["start"],
            )

            self.sentences.addItem(item)

        count = len(data["segments"])
        name = Path(data["source"]).name

        self.status.setText(
            f"✓ {name}\n"
            f"Распознано реплик: {count}\n"
            f"Язык: {data['language']}"
        )

        self.export_button.setEnabled(count > 0)

        self.editor.status.setText(
            "Анализ речи завершён"
        )

        self.filter_results(self.search.text())

    def analysis_finished(self):
        if self.cancelled:
            self.status.setText("Анализ остановлен")

        if self.worker:
            self.worker.deleteLater()

        self.worker = None

        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)

    def analysis_error(self, message):
        self.status.setText("Ошибка анализа")

        QMessageBox.warning(
            self,
            "Ошибка распознавания",
            message,
        )

    def filter_results(self, text):
        query = text.casefold()

        for i in range(self.sentences.count()):
            item = self.sentences.item(i)

            item.setHidden(
                query not in item.text().casefold()
            )

    def jump_to_sentence(self, item):
        if not self.result:
            return

        path = self.result["source"]

        if path not in self.editor.files:
            QMessageBox.information(
                self,
                "AutoCut AI",
                "Исходное видео отсутствует в проекте.",
            )
            return

        row = self.editor.files.index(path)
        self.editor.media.setCurrentRow(row)

        position = int(item.data(Qt.UserRole) * 1000)

        self.editor.player.setPosition(position)
        self.editor.player.play()

    def export_text(self):
        if not self.result:
            return

        source = Path(self.result["source"]).stem
        (ROOT / "exports").mkdir(parents=True, exist_ok=True)

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить расшифровку",
            str(ROOT / "exports" / f"{source}.txt"),
            "Текстовый файл (*.txt)",
        )

        if not path:
            return

        lines = []

        for segment in self.result["segments"]:
            lines.append(
                f'[{timestamp(segment["start"])}'
                f' — {timestamp(segment["end"])}] '
                f'{segment["text"]}'
            )

        try:
            Path(path).write_text(
                "\n".join(lines),
                encoding="utf-8",
            )

            self.status.setText(
                "✓ Расшифровка сохранена"
            )

        except OSError as error:
            self.analysis_error(str(error))
