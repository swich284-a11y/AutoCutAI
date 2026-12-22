
import sys
import json
import requests
import keyring
from analysis_panel import AnalysisPanel
from events_panel import EventsPanel
from director_panel import DirectorPanel
from render_panel import RenderPanel

from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import (
    Qt, QUrl, QThread, Signal
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QListWidget, QFileDialog,
    QTextEdit, QLineEdit, QComboBox,
    QSlider, QMessageBox, QSplitter,
    QTabWidget, QCheckBox
)
from PySide6.QtMultimedia import (
    QMediaPlayer, QAudioOutput
)
from PySide6.QtMultimediaWidgets import QVideoWidget


ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "settings.json"

STYLE = """
QWidget {
    background-color: #101014;
    color: #ECECF3;
    font-family: "Segoe UI";
    font-size: 13px;
}
QPushButton {
    background-color: #282833;
    border: 1px solid #363643;
    border-radius: 8px;
    padding: 10px;
}
QPushButton:hover {
    background-color: #383847;
    border-color: #8965FF;
}
QPushButton:pressed {
    background-color: #6744DF;
}
QPushButton:disabled {
    color: #777780;
}
QPushButton#primary {
    background-color: #7953ED;
    color: white;
    font-weight: 600;
    border: none;
}
QPushButton#primary:hover {
    background-color: #926FFF;
}
QLineEdit, QTextEdit, QListWidget, QComboBox {
    background-color: #1B1B24;
    border: 1px solid #30303D;
    border-radius: 8px;
    padding: 9px;
    selection-background-color: #7953ED;
}
QListWidget::item {
    padding: 9px;
    border-radius: 5px;
}
QListWidget::item:selected {
    background-color: #5535A0;
}
QListWidget::item:hover {
    background-color: #31313E;
}
QLabel#logo {
    color: #AB91FF;
    font-size: 24px;
    font-weight: 700;
}
QLabel#title {
    font-size: 16px;
    font-weight: 600;
}
QLabel#muted {
    color: #9999AA;
}
QTabWidget::pane {
    border: 0px;
}
QTabBar::tab {
    padding: 11px 15px;
    background: #1B1B24;
    color: #AAAAAC;
    border-radius: 6px;
}
QTabBar::tab:selected {
    background: #7953ED;
    color: white;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #343442;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #A486FF;
    width: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QSplitter::handle {
    background: #252531;
}
"""

def normalize_url(value):
    value = value.strip().rstrip("/")
    parsed = urlsplit(value)

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Некорректный адрес API.")

    if parsed.scheme == "http" and parsed.hostname not in (
        "localhost", "127.0.0.1", "::1"
    ):
        raise ValueError(
            "Для удалённого API необходимо использовать HTTPS."
        )

    return value


class APIWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, base, key, task, payload=None):
        super().__init__()
        self.base = base
        self.key = key
        self.task = task
        self.payload = payload

    def run(self):
        try:
            headers = {"Accept": "application/json"}

            if self.key:
                headers["Authorization"] = "Bearer " + self.key

            if self.task == "models":
                candidates = [self.base]

                if not self.base.endswith("/v1"):
                    candidates.insert(0, self.base + "/v1")

                for i, base in enumerate(candidates):
                    response = requests.get(
                        base + "/models",
                        headers=headers,
                        timeout=(10, 30),
                        allow_redirects=False,
                    )

                    if (
                        response.status_code == 404
                        and i + 1 < len(candidates)
                    ):
                        continue

                    self.validate(response)
                    result = response.json()

                    if not isinstance(result, dict):
                        raise ValueError(
                            "Неизвестный формат списка моделей."
                        )

                    models = sorted({
                        item["id"]
                        for item in result.get("data", [])
                        if isinstance(item, dict)
                        and isinstance(item.get("id"), str)
                    })

                    if not models:
                        raise ValueError(
                            "API не вернул список моделей. "
                            "Попробуйте указать модель вручную."
                        )

                    self.done.emit({
                        "base": base,
                        "models": models,
                    })
                    return

            elif self.task == "chat":
                response = requests.post(
                    self.base + "/chat/completions",
                    headers=headers,
                    json=self.payload,
                    timeout=(15, 300),
                    allow_redirects=False,
                )

                self.validate(response)
                data = response.json()

                try:
                    text = data["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError):
                    raise ValueError(
                        "Неизвестный формат ответа модели."
                    )

                if not isinstance(text, str):
                    raise ValueError(
                        "Модель не вернула текстовое сообщение."
                    )

                self.done.emit(text)

        except requests.exceptions.Timeout:
            self.failed.emit("Превышено время ожидания API.")
        except requests.exceptions.ConnectionError:
            self.failed.emit("Не удалось подключиться к серверу.")
        except Exception as error:
            self.failed.emit(str(error))

    @staticmethod
    def validate(response):
        code = response.status_code

        messages = {
            401: "Неверный API-ключ или отсутствует авторизация.",
            402: "Недостаточно средств на балансе API.",
            403: "Провайдер запретил доступ.",
            404: "Метод API не найден. Проверьте Base URL.",
            429: "Превышен лимит запросов к API.",
        }

        if code not in range(200, 300):
            raise ValueError(
                messages.get(code, f"Ошибка API: HTTP {code}")
            )


class AutoCut(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("AutoCut AI — v0.6.0")
        self.resize(1440, 850)
        self.setMinimumSize(1050, 650)

        self.files = []
        self.history = []
        self.worker = None
        self.resolved_base = None
        self.pending_message = ""
        self.key_base = None

        content = QWidget()
        self.setCentralWidget(content)

        root = QVBoxLayout(content)
        root.setContentsMargins(18, 15, 18, 15)
        root.setSpacing(15)

        header = QHBoxLayout()

        logo = QLabel("◆ AutoCut AI")
        logo.setObjectName("logo")
        header.addWidget(logo)

        version = QLabel("v0.6.0  •  Studio")
        version.setObjectName("muted")
        header.addWidget(version)

        header.addStretch()

        for name, action in [
            ("Новый проект", self.new_project),
            ("Открыть", self.open_project),
            ("Сохранить", self.save_project),
        ]:
            button = QPushButton(name)
            button.clicked.connect(action)
            header.addWidget(button)

        root.addLayout(header)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(3)
        root.addWidget(splitter, 1)

        # Медиатека
        left = QWidget()
        left_layout = QVBoxLayout(left)

        media_title = QLabel("Медиатека")
        media_title.setObjectName("title")
        left_layout.addWidget(media_title)

        add = QPushButton("＋ Импорт видео")
        add.setObjectName("primary")
        add.clicked.connect(self.import_video)
        left_layout.addWidget(add)

        self.media = QListWidget()
        self.media.currentRowChanged.connect(self.select_video)
        left_layout.addWidget(self.media)

        remove = QPushButton("Удалить из проекта")
        remove.clicked.connect(self.remove_video)
        left_layout.addWidget(remove)

        self.counter = QLabel("Видео: 0")
        self.counter.setObjectName("muted")
        left_layout.addWidget(self.counter)

        splitter.addWidget(left)

        # Видеоплеер
        center = QWidget()
        center_layout = QVBoxLayout(center)

        self.video_title = QLabel("Предпросмотр")
        self.video_title.setObjectName("title")
        center_layout.addWidget(self.video_title)

        self.video = QVideoWidget()
        self.video.setMinimumWidth(350)
        center_layout.addWidget(self.video, 1)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.7)

        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)

        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.sliderMoved.connect(self.player.setPosition)
        center_layout.addWidget(self.seek)

        controls = QHBoxLayout()

        for label, action in [
            ("−5 сек", lambda: self.jump(-5000)),
            ("▶", self.player.play),
            ("Ⅱ", self.player.pause),
            ("■", self.player.stop),
            ("+5 сек", lambda: self.jump(5000)),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(action)
            controls.addWidget(btn)

        self.time = QLabel("00:00 / 00:00")
        controls.addWidget(self.time)

        center_layout.addLayout(controls)

        volume_layout = QHBoxLayout()
        volume_layout.addWidget(QLabel("Громкость"))

        volume = QSlider(Qt.Horizontal)
        volume.setRange(0, 100)
        volume.setValue(70)
        volume.valueChanged.connect(
            lambda value: self.audio.setVolume(value / 100)
        )

        volume_layout.addWidget(volume)
        center_layout.addLayout(volume_layout)

        self.player.durationChanged.connect(
            lambda duration: self.seek.setRange(0, duration)
        )
        self.player.positionChanged.connect(self.update_time)
        self.player.errorOccurred.connect(self.playback_error)

        splitter.addWidget(center)

        # Правая панель
        tabs = QTabWidget()

        chat_widget = QWidget()
        chat_layout = QVBoxLayout(chat_widget)

        chat_title = QLabel("✦ AI Assistant")
        chat_title.setObjectName("title")
        chat_layout.addWidget(chat_title)

        self.chat = QTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setPlainText(
            "Добро пожаловать в AutoCut AI!\n\n"
            "Подключите API в настройках.\n\n"
            "Доступны локальное распознавание речи и Smart Director. "
            "Vision AI работает через вкладку Режиссёр. Отправка кадров требует подтверждения."
        )
        chat_layout.addWidget(self.chat)

        self.prompt = QTextEdit()
        self.prompt.setPlaceholderText(
            "Напиши сообщение нейросети..."
        )
        self.prompt.setMaximumHeight(120)
        chat_layout.addWidget(self.prompt)

        self.send_btn = QPushButton("✦ Отправить")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self.send_chat)
        chat_layout.addWidget(self.send_btn)

        clear = QPushButton("Очистить чат")
        clear.clicked.connect(self.clear_chat)
        chat_layout.addWidget(clear)

        tabs.addTab(chat_widget, "ИИ-чат")

        settings = QWidget()
        form = QVBoxLayout(settings)

        title = QLabel("Настройки API")
        title.setObjectName("title")
        form.addWidget(title)

        form.addWidget(QLabel("Base URL"))

        self.api_url = QLineEdit("https://api.anywai.ru")
        form.addWidget(self.api_url)

        form.addWidget(QLabel("API-ключ"))

        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("Введите API-ключ")
        form.addWidget(self.api_key)

        self.remember = QCheckBox(
            "Хранить ключ в системном хранилище"
        )
        form.addWidget(self.remember)

        self.refresh = QPushButton("↻ Получить модели")
        self.refresh.setObjectName("primary")
        self.refresh.clicked.connect(self.get_models)
        form.addWidget(self.refresh)

        form.addWidget(QLabel("Модель"))

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        form.addWidget(self.model)

        self.api_status = QLabel("Не подключено")
        self.api_status.setWordWrap(True)
        self.api_status.setObjectName("muted")
        form.addWidget(self.api_status)

        save = QPushButton("Сохранить настройки")
        save.clicked.connect(self.save_config)
        form.addWidget(save)

        info = QLabel(
            "Протокол: OpenAI Compatible\n\n"
            "Запросы к моделям могут быть платными.\n"
            "Режиссёр может отправлять текст и выбранные изображения после подтверждения."
        )
        info.setObjectName("muted")
        info.setWordWrap(True)
        form.addWidget(info)

        form.addStretch()

        self.analysis = AnalysisPanel(self)
        tabs.addTab(self.analysis, "Анализ")
        self.events_panel = EventsPanel(self)
        tabs.addTab(self.events_panel, "События")
        self.director = DirectorPanel(self, APIWorker, normalize_url)
        tabs.addTab(self.director, "Режиссёр")
        self.render_panel = RenderPanel(self)
        tabs.addTab(self.render_panel, "Монтаж")
        tabs.addTab(settings, "⚙ API")
        tabs.tabBar().setUsesScrollButtons(True)

        splitter.addWidget(tabs)
        splitter.setSizes([220, 700, 460])

        self.status = QLabel("● Готово")
        self.status.setObjectName("muted")
        root.addWidget(self.status)

        self.load_config()
        self.api_url.textChanged.connect(self.url_changed)

    def url_changed(self):
        self.api_key.clear()
        self.resolved_base = None
        self.model.clear()
        self.history.clear()
        self.api_status.setText(
            "Адрес изменён. Введите ключ для этого провайдера."
        )

    def import_video(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Импорт видео",
            "",
            "Видео (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.mts);;"
            "Все файлы (*)",
        )

        for path in paths:
            if path not in self.files:
                self.files.append(path)
                self.media.addItem(Path(path).name)

        self.update_counter()

        if self.files and self.media.currentRow() < 0:
            self.media.setCurrentRow(0)

    def update_counter(self):
        self.counter.setText(f"Видео: {len(self.files)}")

    def select_video(self, row):
        if 0 <= row < len(self.files):
            path = self.files[row]

            if not Path(path).is_file():
                self.status.setText("Файл не найден: " + path)
                return

            self.player.setSource(QUrl.fromLocalFile(path))
            self.video_title.setText(Path(path).name)

    def remove_video(self):
        row = self.media.currentRow()

        if 0 <= row < len(self.files):
            self.player.stop()
            self.files.pop(row)
            self.media.takeItem(row)
            self.update_counter()

            if self.files:
                row = min(row, len(self.files) - 1)
                self.media.setCurrentRow(row)
                self.select_video(row)
            else:
                self.player.setSource(QUrl())
                self.video_title.setText("Предпросмотр")

    def jump(self, delta):
        position = self.player.position() + delta
        self.player.setPosition(
            max(0, min(position, self.player.duration()))
        )

    def update_time(self, value):
        if not self.seek.isSliderDown():
            self.seek.setValue(value)

        def fmt(ms):
            seconds = ms // 1000
            return (
                f"{seconds // 3600:02}:"
                f"{(seconds // 60) % 60:02}:"
                f"{seconds % 60:02}"
            )

        self.time.setText(
            f"{fmt(value)} / {fmt(self.player.duration())}"
        )

    def playback_error(self, error, message):
        self.status.setText(
            "Ошибка воспроизведения: " + message
        )

    def new_project(self):
        self.player.stop()
        self.player.setSource(QUrl())
        self.files.clear()
        self.media.clear()
        self.video_title.setText("Предпросмотр")
        self.update_counter()
        self.clear_chat()
        self.status.setText("Создан новый проект")

    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить проект",
            str(ROOT / "projects" / "project.acai"),
            "AutoCut AI (*.acai)",
        )

        if not path:
            return

        try:
            data = {
                "version": "0.1",
                "files": self.files,
            }

            Path(path).write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            self.status.setText("Проект сохранён")

        except OSError as error:
            self.show_error(str(error))

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть проект",
            str(ROOT / "projects"),
            "AutoCut AI (*.acai)",
        )

        if not path:
            return

        try:
            data = json.loads(
                Path(path).read_text(encoding="utf-8")
            )

            files = data.get("files", [])

            if not isinstance(files, list) or not all(
                isinstance(item, str) for item in files
            ):
                raise ValueError("Некорректный файл проекта.")

            self.new_project()
            self.files = list(files)

            for item in self.files:
                self.media.addItem(Path(item).name)

            self.update_counter()

            if self.files:
                self.media.setCurrentRow(0)

            self.status.setText("Проект загружен")

        except Exception as error:
            self.show_error(str(error))

    def load_config(self):
        if not CONFIG.exists():
            return

        try:
            data = json.loads(
                CONFIG.read_text(encoding="utf-8")
            )

            base = normalize_url(
                data.get("url", "https://api.anywai.ru")
            )

            self.api_url.setText(base)
            self.model.setEditText(data.get("model", ""))

            if data.get("remember", False):
                saved = keyring.get_password("AutoCutAI", base)

                if saved:
                    self.api_key.setText(saved)
                    self.remember.setChecked(True)

        except Exception:
            self.api_status.setText(
                "Настройки или сохранённый ключ недоступны."
            )

    def save_config(self):
        try:
            base = normalize_url(self.api_url.text())
            remember = self.remember.isChecked()

            if remember and self.api_key.text().strip():
                keyring.set_password(
                    "AutoCutAI",
                    base,
                    self.api_key.text().strip(),
                )
            else:
                try:
                    keyring.delete_password("AutoCutAI", base)
                except keyring.errors.PasswordDeleteError:
                    pass

            config = {
                "url": base,
                "model": self.model.currentText().strip(),
                "remember": remember,
            }

            CONFIG.write_text(
                json.dumps(config, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            self.status.setText("Настройки сохранены")

        except Exception as error:
            self.show_error(str(error))

    def set_busy(self, state):
        self.send_btn.setEnabled(not state)
        self.refresh.setEnabled(not state)
        self.api_url.setEnabled(not state)
        self.api_key.setEnabled(not state)
        self.model.setEnabled(not state)

    def run_job(self, worker, callback):
        if self.worker is not None:
            return

        self.worker = worker
        self.set_busy(True)
        self.worker.done.connect(callback)
        self.worker.failed.connect(self.api_error)
        self.worker.finished.connect(self.finish_job)
        self.worker.start()

    def finish_job(self):
        if self.worker:
            self.worker.deleteLater()

        self.worker = None
        self.set_busy(False)

    def get_models(self):
        try:
            base = normalize_url(self.api_url.text())
        except ValueError as error:
            self.show_error(str(error))
            return

        self.api_status.setText("Получение моделей...")

        self.run_job(
            APIWorker(
                base,
                self.api_key.text().strip(),
                "models",
            ),
            self.models_loaded,
        )

    def models_loaded(self, result):
        previous = self.model.currentText()
        models = result["models"]

        self.resolved_base = result["base"]
        self.model.clear()
        self.model.addItems(models)

        if previous in models:
            self.model.setCurrentText(previous)

        self.api_status.setText(
            f"● Подключено. Найдено моделей: {len(models)}\n"
            f"{self.resolved_base}"
        )

        self.status.setText("Список моделей обновлён")

    def send_chat(self):
        message = self.prompt.toPlainText().strip()
        model = self.model.currentText().strip()

        if not message:
            return

        if not model:
            self.show_error("Сначала выберите модель в настройках.")
            return

        try:
            base = normalize_url(self.api_url.text())
        except ValueError as error:
            self.show_error(str(error))
            return

        if self.resolved_base:
            base = self.resolved_base
        elif not base.endswith("/v1"):
            base += "/v1"

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Ты помощник видеоредактора AutoCut AI. "
                        "Отвечай на русском языке. "
                        "Помогай составлять сценарии и планы монтажа. "
                        "Сейчас у тебя нет доступа к видеофайлам "
                        "и ты не можешь выполнять монтаж. "
                        "Не утверждай обратного."
                    ),
                },
                *self.history[-12:],
                {"role": "user", "content": message},
            ],
        }

        self.pending_message = message
        self.append_chat("Вы", message)
        self.prompt.clear()
        self.status.setText("Нейросеть формирует ответ...")

        self.run_job(
            APIWorker(
                base,
                self.api_key.text().strip(),
                "chat",
                payload,
            ),
            self.chat_received,
        )

    def chat_received(self, answer):
        self.history.append({
            "role": "user",
            "content": self.pending_message,
        })

        self.history.append({
            "role": "assistant",
            "content": answer,
        })

        self.append_chat("AutoCut AI", answer)
        self.status.setText("Ответ получен")

    def append_chat(self, author, text):
        cursor = self.chat.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(f"\n\n{author}:\n{text}")
        self.chat.setTextCursor(cursor)
        self.chat.ensureCursorVisible()

    def clear_chat(self):
        self.history.clear()
        self.chat.clear()

    def api_error(self, message):
        self.api_status.setText(message)
        self.status.setText("Ошибка API")
        self.show_error(message)

    def show_error(self, message):
        QMessageBox.warning(self, "AutoCut AI", message)

    def closeEvent(self, event):
        if self.render_panel.worker is not None:
            self.show_error("Сначала завершите или остановите рендеринг.")
            event.ignore()
            return

        if self.director.worker is not None:
            self.show_error("Дождитесь завершения работы режиссёра.")
            event.ignore()
            return

        if self.events_panel.worker is not None:
            self.show_error("Сначала остановите анализ событий.")
            event.ignore()
            return

        if self.analysis.worker is not None:
            self.show_error(
                "Сначала завершите или остановите анализ видео."
            )
            event.ignore()
            return

        if self.worker is not None:
            self.show_error(
                "Дождитесь завершения текущего запроса к API."
            )
            event.ignore()
            return

        self.player.stop()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

    window = AutoCut()
    window.show()

    sys.exit(app.exec())
