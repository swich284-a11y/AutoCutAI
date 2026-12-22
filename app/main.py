"""AutoCut AI — окно приложения и главная логика."""

import json
import locale
import sys
import traceback
from pathlib import Path
from urllib.parse import urlsplit

import keyring
import requests
from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from analysis_panel import AnalysisPanel
from director_panel import DirectorPanel
from events_panel import EventsPanel
from net_client import RequestCancelled, chat_completion, list_models
from paths import ROOT, resource_path
from player_widget import PlayerPanel
from render_panel import RenderPanel
from theme import STYLE

APP_VERSION = "1.0.0"
CONFIG = ROOT / "config" / "settings.json"
VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts",
    ".mpg", ".mpeg", ".wmv", ".flv", ".ts",
}
ASSISTANT_FALLBACK = (
    "Ты — встроенный помощник видеоредактора AutoCut AI. "
    "Отвечай по-русски, коротко и по делу. Помогай придумывать идеи, "
    "сценарии, шутки и планы монтажа. Ты не видишь содержимое видео и не "
    "можешь выполнять монтаж сам: не выдумывай детали роликов и не "
    "утверждай, что уже что-то смонтировал."
)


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


def load_prompt(name, fallback=""):
    try:
        return resource_path("prompts", name).read_text(encoding="utf-8")
    except OSError:
        return fallback


class APIWorker(QThread):
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, base, key, task, payload=None):
        super().__init__()
        self.base = base
        self.key = key
        self.task = task
        self.payload = payload

    def run(self):
        try:
            if self.task == "models":
                result = list_models(
                    self.base,
                    self.key,
                    cancel=self.isInterruptionRequested,
                )
                self.done.emit(result)

            elif self.task == "chat":
                text = chat_completion(
                    self.base,
                    self.key,
                    self.payload,
                    cancel=self.isInterruptionRequested,
                )
                self.done.emit(text)
            else:
                raise ValueError("Неизвестная задача API.")

        except RequestCancelled:
            self.cancelled.emit()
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

        self.setWindowTitle(f"AutoCut AI — v{APP_VERSION} Studio")
        self.resize(1480, 900)
        self.setMinimumSize(1120, 700)
        self.setAcceptDrops(True)
        icon_path = resource_path("assets", "icon.png")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.files = []
        self.history = []
        self.worker = None
        self.resolved_base = None
        self.pending_message = ""
        self.pending_is_chat = False
        self.key_base = None
        self.laughter_enabled = True
        self.laughter_sensitivity = 55
        self.strict_laughter = True
        self.vlog_enabled = False
        self.vlog_captions = True
        self.vlog_transitions = True
        self.vlog_music = True
        self.vlog_music_volume = 22
        self.normalize_audio = True

        content = QFrame()
        content.setObjectName("root")
        self.setCentralWidget(content)

        root = QVBoxLayout(content)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(14)

        self._build_header(root)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        splitter.addWidget(self._build_media_panel())

        self.player = PlayerPanel()
        self.player_panel = self.player
        self.video_title = self.player.video_title
        self.video = self.player.video
        self.audio = self.player.audio
        self.seek = self.player.seek
        self.time = self.player.time
        self.player.player.errorOccurred.connect(self.playback_error)
        splitter.addWidget(self.player)

        splitter.addWidget(self._build_side_panel())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([245, 760, 470])

        footer = QHBoxLayout()
        self.status = QLabel("● Готово")
        self.status.setObjectName("statusPill")
        footer.addWidget(self.status)
        hint = QLabel(
            "Перетащите видео в окно · Пробел — пауза · "
            "←/→ — ±5 секунд · F — весь экран"
        )
        hint.setObjectName("muted")
        footer.addWidget(hint)
        footer.addStretch()
        version_hint = QLabel(f"v{APP_VERSION} · Studio edition")
        version_hint.setObjectName("muted")
        footer.addWidget(version_hint)
        root.addLayout(footer)

        self.load_config()
        self.api_url.textChanged.connect(self.url_changed)

    # ----------------------------------------
    def _build_header(self, root):
        header = QFrame()
        header.setObjectName("headerCard")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(14)

        mark = QLabel("✦")
        mark.setObjectName("logoBadge")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(46, 46)
        layout.addWidget(mark)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        logo = QLabel("AutoCut AI")
        logo.setObjectName("logo")
        titles.addWidget(logo)
        tagline = QLabel("УМНАЯ НАРЕЗКА И МОНТАЖ ВИДЕО · STUDIO")
        tagline.setObjectName("tagline")
        titles.addWidget(tagline)
        layout.addLayout(titles)

        version = QLabel(f"v{APP_VERSION}")
        version.setObjectName("versionPill")
        layout.addWidget(version)
        layout.addStretch()

        quick = QPushButton("⚡ Быстрый влог")
        quick.setObjectName("primary")
        quick.setToolTip(
            "Автоматически проанализировать все видео, собрать "
            "план и смонтировать готовый влог с титрами, "
            "музыкой и переходами."
        )
        quick.clicked.connect(self.quick_vlog)
        layout.addWidget(quick)

        for name, action in [
            ("＋ Новый проект", self.new_project),
            ("Открыть", self.open_project),
            ("Сохранить", self.save_project),
        ]:
            button = QPushButton(name)
            button.setObjectName("ghost")
            button.clicked.connect(action)
            layout.addWidget(button)
        root.addWidget(header)

    def _build_media_panel(self):
        left = QFrame()
        left.setObjectName("mediaPanel")
        left.setMinimumWidth(220)
        left.setMaximumWidth(320)
        layout = QVBoxLayout(left)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        heading = QHBoxLayout()
        title = QLabel("МЕДИАТЕКА")
        title.setObjectName("eyebrow")
        heading.addWidget(title)
        heading.addStretch()
        self.counter = QLabel("0")
        self.counter.setObjectName("counterPill")
        heading.addWidget(self.counter)
        layout.addLayout(heading)

        add = QPushButton("＋ Импорт видео")
        add.setObjectName("primary")
        add.clicked.connect(self.import_video)
        layout.addWidget(add)

        drop_hint = QLabel("или перетащите файлы сюда")
        drop_hint.setObjectName("muted")
        drop_hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(drop_hint)

        self.media = QListWidget()
        self.media.setObjectName("mediaList")
        self.media.setSpacing(2)
        self.media.currentRowChanged.connect(self.select_video)
        layout.addWidget(self.media, 1)

        remove = QPushButton("Удалить из проекта")
        remove.setObjectName("ghost")
        remove.clicked.connect(self.remove_video)
        layout.addWidget(remove)
        return left

    def _build_side_panel(self):
        side = QFrame()
        side.setObjectName("sidePanel")
        side.setMinimumWidth(390)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(10, 10, 10, 10)
        side_layout.setSpacing(8)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setUsesScrollButtons(True)
        side_layout.addWidget(self.tabs)

        # ------------------------------- чат
        chat_widget = QWidget()
        chat_layout = QVBoxLayout(chat_widget)
        chat_layout.setContentsMargins(10, 8, 10, 10)
        chat_layout.setSpacing(10)

        eyebrow = QLabel("АССИСТЕНТ")
        eyebrow.setObjectName("eyebrow")
        chat_layout.addWidget(eyebrow)
        chat_title = QLabel("AI-помощник")
        chat_title.setObjectName("title")
        chat_layout.addWidget(chat_title)
        chat_hint = QLabel(
            "Идеи, сценарии, шутки и разбор плана монтажа. "
            "Помощник не видит ваши файлы и не меняет проект."
        )
        chat_hint.setObjectName("muted")
        chat_hint.setWordWrap(True)
        chat_layout.addWidget(chat_hint)

        self.chat = QTextEdit()
        self.chat.setObjectName("chatView")
        self.chat.setReadOnly(True)
        self.chat.setPlainText(
            "Привет! Я помощник AutoCut AI.\n\n"
            "Могу помочь придумать Concept, шутки, подписи и порядок "
            "фрагментов. Подключите API во вкладке «Настройки», выберите "
            "модель и напишите, что хотите сделать с проектом."
        )
        chat_layout.addWidget(self.chat, 1)

        self.prompt = QTextEdit()
        self.prompt.setObjectName("promptEdit")
        self.prompt.setPlaceholderText(
            "Например: придумай 5 коротких шуток для нарезки забавных роликов..."
        )
        self.prompt.setMaximumHeight(112)
        chat_layout.addWidget(self.prompt)

        chat_buttons = QHBoxLayout()
        self.send_btn = QPushButton("✦ Отправить")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self.send_chat)
        chat_buttons.addWidget(self.send_btn, 1)
        self.stop_btn = QPushButton("■ Остановить")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.clicked.connect(self.cancel_job)
        self.stop_btn.hide()
        chat_buttons.addWidget(self.stop_btn)
        clear = QPushButton("Очистить")
        clear.setObjectName("ghost")
        clear.clicked.connect(self.clear_chat)
        chat_buttons.addWidget(clear)
        chat_layout.addLayout(chat_buttons)
        self.tabs.addTab(chat_widget, "Чат")

        # ------------------------------- анализ и события
        self.analysis = AnalysisPanel(self)
        self.tabs.addTab(self.analysis, "Анализ")
        self.events_panel = EventsPanel(self)
        self.tabs.addTab(self.events_panel, "События")
        self.director = DirectorPanel(self, APIWorker, normalize_url)
        self.tabs.addTab(self.director, "Режиссёр")
        self.render_panel = RenderPanel(self)
        self.tabs.addTab(self.render_panel, "Монтаж")

        # ------------------------------- настройки
        settings = QWidget()
        form = QVBoxLayout(settings)
        form.setContentsMargins(10, 8, 10, 10)
        form.setSpacing(9)

        eyebrow = QLabel("ПОДКЛЮЧЕНИЕ")
        eyebrow.setObjectName("eyebrow")
        form.addWidget(eyebrow)
        title = QLabel("API и модель")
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
            "Протокол OpenAI Compatible. Запросы к моделям могут быть "
            "платными. Режиссёр отправляет текст и выбранные изображения "
            "только после подтверждения."
        )
        info.setObjectName("infoCard")
        info.setWordWrap(True)
        form.addWidget(info)

        form.addWidget(self._section_label("МОНТАЖ"))
        self.normalize_box = QCheckBox(
            "Нормализовать громкость при экспорте"
        )
        self.normalize_box.setToolTip(
            "Выравнивает громкость итогового ролика до комфортного "
            "уровня (loudnorm, около −16 LUFS)."
        )
        self.normalize_box.setChecked(self.normalize_audio)
        form.addWidget(self.normalize_box)

        form.addWidget(self._section_label("СМЕХ"))
        self.laughter_box = QCheckBox(
            "Определять смех локально (YAMNet)"
        )
        self.laughter_box.setToolTip(
            "Локальный анализ звука: ищет смех, хихиканье и "
            "реакцию компании. Не отправляет аудио в API."
        )
        self.laughter_box.setChecked(self.laughter_enabled)
        form.addWidget(self.laughter_box)

        self.laughter_sens = QSpinBox()
        self.laughter_sens.setRange(0, 100)
        self.laughter_sens.setValue(self.laughter_sensitivity)
        self.laughter_sens.setSuffix(" / 100")
        self.laughter_sens.setToolTip(
            "Чем выше значение, тем больше тихих смешков будет "
            "засчитано. Слишком высокое значение ловит речь и музыку."
        )
        form.addWidget(QLabel("Чувствительность к смеху"))
        form.addWidget(self.laughter_sens)

        self.strict_box = QCheckBox(
            "Только сцены, где слышен смех (строгий отбор)"
        )
        self.strict_box.setToolTip(
            "Сцена попадёт в ролик, только если рядом с ней "
            "детектор услышал реальный смех. Тишина после шутки "
            "такие сцены отсекает."
        )
        self.strict_box.setChecked(self.strict_laughter)
        form.addWidget(self.strict_box)

        form.addWidget(self._section_label("ВЛОГ-РЕЖИМ"))
        self.vlog_box = QCheckBox(
            "Режим для влогов и поездок"
        )
        self.vlog_box.setToolTip(
            "Лёгкий тёплый монтаж: подписи, плавные переходы, "
            "фоновая музыка с приглушением под голос. Строгий "
            "отбор по смеху в этом режиме отключается."
        )
        self.vlog_box.setChecked(self.vlog_enabled)
        form.addWidget(self.vlog_box)

        self.vlog_captions_box = QCheckBox(
            "Добавлять подписи и даты"
        )
        self.vlog_captions_box.setChecked(self.vlog_captions)
        form.addWidget(self.vlog_captions_box)

        self.vlog_transitions_box = QCheckBox(
            "Плавные переходы между сценами"
        )
        self.vlog_transitions_box.setChecked(self.vlog_transitions)
        form.addWidget(self.vlog_transitions_box)

        self.vlog_music_box = QCheckBox(
            "Добавлять фоновую музыку"
        )
        self.vlog_music_box.setChecked(self.vlog_music)
        form.addWidget(self.vlog_music_box)

        self.vlog_volume = QSpinBox()
        self.vlog_volume.setRange(0, 100)
        self.vlog_volume.setValue(self.vlog_music_volume)
        self.vlog_volume.setSuffix(" %")
        self.vlog_volume.setToolTip(
            "Громкость фоновой музыки относительно голоса. "
            "Во время речи музыка автоматически приглушается."
        )
        form.addWidget(QLabel("Громкость фоновой музыки"))
        form.addWidget(self.vlog_volume)

        for widget in (
            self.normalize_box,
            self.laughter_box,
            self.strict_box,
            self.vlog_box,
            self.vlog_captions_box,
            self.vlog_transitions_box,
            self.vlog_music_box,
        ):
            widget.toggled.connect(self._settings_changed)
        self.laughter_sens.valueChanged.connect(
            self._settings_changed
        )
        self.vlog_volume.valueChanged.connect(
            self._settings_changed
        )

        form.addStretch()
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.NoFrame)
        settings_scroll.setWidget(settings)
        self.tabs.addTab(settings_scroll, "Настройки")
        return side

    @staticmethod
    def _section_label(text):
        label = QLabel(text)
        label.setObjectName("eyebrow")
        return label

    def _settings_changed(self, *_):
        self.normalize_audio = self.normalize_box.isChecked()
        self.laughter_enabled = self.laughter_box.isChecked()
        self.laughter_sensitivity = self.laughter_sens.value()
        self.strict_laughter = self.strict_box.isChecked()
        self.vlog_enabled = self.vlog_box.isChecked()
        self.vlog_captions = self.vlog_captions_box.isChecked()
        self.vlog_transitions = self.vlog_transitions_box.isChecked()
        self.vlog_music = self.vlog_music_box.isChecked()
        self.vlog_music_volume = self.vlog_volume.value()

    # ----------------------------------------
    def url_changed(self):
        self.api_key.clear()
        self.resolved_base = None
        self.model.clear()
        self.history.clear()
        self.api_status.setText(
            "Адрес изменён. Введите ключ для этого провайдера."
        )

    def add_files(self, paths):
        added = 0
        for path in paths:
            if not path:
                continue
            item_path = Path(path)
            if not item_path.is_file():
                continue
            resolved = str(item_path)
            if resolved in self.files:
                continue
            self.files.append(resolved)
            item = QListWidgetItem(item_path.name)
            item.setToolTip(resolved)
            self.media.addItem(item)
            added += 1

        if added:
            self.update_counter()
            self.status.setText(f"Добавлено видео: {added}")
            if self.files and self.media.currentRow() < 0:
                self.media.setCurrentRow(0)

    def import_video(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Импорт видео",
            "",
            "Видео (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.mts *.mpg "
            "*.mpeg *.wmv *.flv *.ts);;Все файлы (*)",
        )
        self.add_files(paths)

    def update_counter(self):
        self.counter.setText(str(len(self.files)))

    def select_video(self, row):
        if 0 <= row < len(self.files):
            path = self.files[row]

            if not Path(path).is_file():
                self.status.setText("Файл не найден: " + path)
                return

            self.player.set_source(path)
            self.status.setText("Открыт: " + Path(path).name)

    def remove_video(self):
        row = self.media.currentRow()

        if 0 <= row < len(self.files):
            self.files.pop(row)
            self.media.takeItem(row)
            self.update_counter()

            if self.files:
                row = min(row, len(self.files) - 1)
                self.media.setCurrentRow(row)
                self.select_video(row)
            else:
                self.player.clear()
                self.status.setText("Медиатека пуста")

    def jump(self, delta):
        self.player.jump(delta)

    def update_time(self, value):
        self.player._update_time(value)

    def playback_error(self, error, message):
        if error == QMediaPlayer.NoError:
            return
        self.status.setText("Ошибка воспроизведения: " + message)

    def quick_vlog(self):
        if (
            self.director.worker is not None
            or self.render_panel.worker is not None
        ):
            self.show_error(
                "Дождитесь завершения текущей операции "
                "или остановите её."
            )
            return
        if not self.files:
            self.show_error(
                "Сначала добавьте видео в медиатеку."
            )
            return
        model = self.model.currentText().strip()
        if not model:
            self.tabs.setCurrentIndex(5)
            self.show_error(
                "Сначала выберите модель API во вкладке "
                "«Настройки»."
            )
            return
        try:
            normalize_url(self.api_url.text())
        except ValueError as error:
            self.tabs.setCurrentIndex(5)
            self.show_error(error)
            return
        answer = QMessageBox.question(
            self,
            "Быстрый влог",
            f"Файлов в медиатеке: {len(self.files)}\n\n"
            "Будет выполнен локальный анализ всех видео "
            "(расшифровка и события, включая смех), затем "
            "два прохода API и автоматический монтаж с "
            "титрами, музыкой и плавными переходами.\n\n"
            "Запросы к API могут быть платными. Продолжить?",
        )
        if answer != QMessageBox.Yes:
            return

        self.vlog_box.setChecked(True)
        self.vlog_captions_box.setChecked(True)
        self.vlog_transitions_box.setChecked(True)
        self.vlog_music_box.setChecked(True)
        self.normalize_box.setChecked(True)
        self._settings_changed()

        self.tabs.setCurrentWidget(self.director)
        self.director.style.setCurrentText("🎒 Влоги и поездки")
        self.director.use_multi.setChecked(True)
        self.director.use_transcript.setChecked(True)
        self.director.use_events.setChecked(True)
        self.director.minutes.setValue(3)
        self.director.auto_render = True
        self.director.start()
        if self.director.worker is None:
            self.director.auto_render = False

    def auto_render_vlog(self):
        if not self.render_panel.from_director():
            return
        self.tabs.setCurrentWidget(self.render_panel)
        self.render_panel.auto_render()
        if self.render_panel.worker is None:
            self.show_error(
                "Не удалось запустить автоматический монтаж. "
                "Проверьте план во вкладке «Монтаж»."
            )

    # ----------------------------------------
    def new_project(self):
        self.player.clear()
        self.files.clear()
        self.media.clear()
        self.update_counter()
        self.clear_chat()
        self.status.setText("Создан новый проект")

    def save_project(self):
        (ROOT / "projects").mkdir(parents=True, exist_ok=True)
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
                "version": "0.2",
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
        (ROOT / "projects").mkdir(parents=True, exist_ok=True)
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
            self.add_files(files)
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

            self.normalize_box.setChecked(
                bool(data.get("normalize_audio", True))
            )
            self.laughter_box.setChecked(
                bool(data.get("laughter_enabled", True))
            )
            self.laughter_sens.setValue(
                int(data.get("laughter_sensitivity", 55))
            )
            self.strict_box.setChecked(
                bool(data.get("strict_laughter", True))
            )
            self.vlog_box.setChecked(
                bool(data.get("vlog_enabled", False))
            )
            self.vlog_captions_box.setChecked(
                bool(data.get("vlog_captions", True))
            )
            self.vlog_transitions_box.setChecked(
                bool(data.get("vlog_transitions", True))
            )
            self.vlog_music_box.setChecked(
                bool(data.get("vlog_music", True))
            )
            self.vlog_volume.setValue(
                int(data.get("vlog_music_volume", 22))
            )
            self._settings_changed()

        except Exception:
            self.api_status.setText(
                "Настройки или сохранённый ключ недоступны."
            )

    def save_config(self):
        try:
            self._settings_changed()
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
                "normalize_audio": self.normalize_audio,
                "laughter_enabled": self.laughter_enabled,
                "laughter_sensitivity": self.laughter_sensitivity,
                "strict_laughter": self.strict_laughter,
                "vlog_enabled": self.vlog_enabled,
                "vlog_captions": self.vlog_captions,
                "vlog_transitions": self.vlog_transitions,
                "vlog_music": self.vlog_music,
                "vlog_music_volume": self.vlog_music_volume,
            }

            CONFIG.parent.mkdir(parents=True, exist_ok=True)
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
        self.stop_btn.setVisible(state)
        self.stop_btn.setEnabled(state)

    def run_job(self, worker, callback):
        if self.worker is not None:
            return

        self.worker = worker
        self.set_busy(True)
        self.worker.done.connect(callback)
        self.worker.failed.connect(self.api_error)
        self.worker.cancelled.connect(self.job_cancelled)
        self.worker.finished.connect(self.finish_job)
        self.worker.start()

    def finish_job(self):
        if self.worker:
            self.worker.deleteLater()

        self.worker = None
        self.set_busy(False)

    def cancel_job(self):
        if self.worker is None:
            return
        self.stop_btn.setEnabled(False)
        self.status.setText("Останавливаю запрос к API...")
        self.worker.requestInterruption()

    def job_cancelled(self):
        self.status.setText("Запрос к API остановлен")
        if self.pending_is_chat and self.pending_message:
            if not self.prompt.toPlainText().strip():
                self.prompt.setPlainText(self.pending_message)
            self.pending_message = ""
            self.pending_is_chat = False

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

    def _chat_system_prompt(self):
        system = load_prompt("assistant.txt", ASSISTANT_FALLBACK).strip()
        if self.files:
            names = "\n".join(
                f"— {Path(item).name}" for item in self.files[:20]
            )
            system += (
                f"\n\nСейчас в медиатеке проекта файлов: {len(self.files)}.\n"
                f"{names}\n"
                "Ты не видишь их содержимое и не можешь запускать монтаж. "
                "Твои советы — это идеи и план, а не выполненная работа."
            )
        else:
            system += "\n\nМедиатека проекта сейчас пуста."
        return system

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
                    "content": self._chat_system_prompt(),
                },
                *self.history[-12:],
                {"role": "user", "content": message},
            ],
        }

        self.pending_message = message
        self.pending_is_chat = True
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
        self.pending_message = ""
        self.pending_is_chat = False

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
        if self.pending_is_chat and self.pending_message:
            if not self.prompt.toPlainText().strip():
                self.prompt.setPlainText(self.pending_message)
            self.pending_message = ""
            self.pending_is_chat = False
        self.show_error(message)

    def show_error(self, message):
        QMessageBox.warning(self, "AutoCut AI", message)

    # ----------------------------------------
    def _video_paths_from_mime(self, mime):
        if not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if Path(path).suffix.lower() in VIDEO_EXTENSIONS:
                paths.append(path)
        return paths

    def dragEnterEvent(self, event):
        if self._video_paths_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = self._video_paths_from_mime(event.mimeData())
        if paths:
            self.add_files(paths)
            event.acceptProposedAction()

    def closeEvent(self, event):
        if self.render_panel.worker is not None:
            self.show_error("Сначала завершите или остановите рендеринг.")
            event.ignore()
            return

        if self.director.worker is not None:
            self.show_error(
                "Режиссёр ещё работает. Нажмите «Остановить» "
                "во вкладке «Режиссёр» и закройте окно."
            )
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
                "Идёт запрос к API. Нажмите «Остановить» в чате "
                "и закройте окно."
            )
            event.ignore()
            return

        self.player.player.stop()
        event.accept()


def _set_windows_app_id():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "AutoCut.AI.Studio.1.0.0"
        )
    except Exception:
        pass


def _install_exception_hook():
    """Показывает ошибку, даже если exe запущен без консоли."""
    def report(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        try:
            logs = ROOT / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            (logs / "crash.log").write_text(
                text,
                encoding="utf-8",
            )
        except Exception:
            pass
        try:
            QMessageBox.critical(
                None,
                "AutoCut AI — ошибка",
                "Приложение столкнулось с ошибкой:\n\n"
                + text[-3500:]
                + "\n\nПодробности сохранены в logs/crash.log",
            )
        except Exception:
            pass
        try:
            sys.__excepthook__(kind, value, tb)
        except Exception:
            pass

    sys.excepthook = report


def _schedule_smoke_test(app, window):
    from PySide6.QtCore import QTimer

    def finish():
        logs = ROOT / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        try:
            import av  # noqa: F401
            import ctranslate2  # noqa: F401
            import faster_whisper  # noqa: F401
            import imageio_ffmpeg
            import onnxruntime  # noqa: F401

            ffmpeg = Path(imageio_ffmpeg.get_ffmpeg_exe())
            if not ffmpeg.is_file():
                raise RuntimeError(f"ffmpeg не найден: {ffmpeg}")
            if not hasattr(window.player, "play_clip"):
                raise RuntimeError("PlayerPanel.play_clip отсутствует")
            if not hasattr(window.director, "cancel_button"):
                raise RuntimeError("Кнопка отмены режиссёра отсутствует")
            if not hasattr(window, "vlog_box"):
                raise RuntimeError("Настройки влог-режима отсутствуют")
            if not hasattr(window, "stop_btn"):
                raise RuntimeError("Кнопка остановки API отсутствует")
            if window.tabs.count() != 6:
                raise RuntimeError(
                    f"Ожидалось 6 вкладок, получено {window.tabs.count()}"
                )
            if "__CHECK_ICON__" in STYLE:
                raise RuntimeError("Путь к галочке чекбокса не подставлен")
            for name in (
                "director.txt",
                "humor_hybrid.txt",
                "multireel.txt",
                "vlog.txt",
                "assistant.txt",
            ):
                if len(load_prompt(name)) < 1000:
                    raise RuntimeError(f"Промпт не загружен: {name}")
            icon = resource_path("assets", "icon.png")
            if not icon.is_file():
                raise RuntimeError("Иконка не найдена в сборке")
            check = resource_path("assets", "check.png")
            if not check.is_file():
                raise RuntimeError("Галочка чекбокса не найдена в сборке")
            laughter_model = resource_path(
                "assets", "laughter", "yamnet.onnx"
            )
            if not laughter_model.is_file():
                raise RuntimeError("Модель смеха не найдена в сборке")
            font = resource_path(
                "assets", "fonts", "DejaVuSans-Bold.ttf"
            )
            if not font.is_file():
                raise RuntimeError("Шрифт титров не найден в сборке")
            import numpy as np
            from laughter import detect_laughter

            if not isinstance(
                detect_laughter(
                    np.zeros(15600, dtype=np.float32),
                    sensitivity=0,
                ),
                list,
            ):
                raise RuntimeError("Детектор смеха не запустился")
            (logs / "smoke-ok.txt").write_text(
                f"AutoCut AI {APP_VERSION} smoke OK\n"
                f"ffmpeg: {ffmpeg}\n"
                f"tabs: {window.tabs.count()}\n",
                encoding="utf-8",
            )
            app.exit(0)
        except Exception:
            (logs / "smoke-error.txt").write_text(
                traceback.format_exc(),
                encoding="utf-8",
            )
            app.exit(1)

    QTimer.singleShot(200, finish)


if __name__ == "__main__":
    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("AutoCut AI")
    app.setOrganizationName("AutoCut AI")
    # PyAV декодирует системные сообщения libav как ASCII. В русской
    # локали LC_MESSAGES это может дать UnicodeDecodeError при ресемплинге
    # аудио Whisper. Сами сообщения об ошибках нам нужны только на английском.
    try:
        locale.setlocale(locale.LC_MESSAGES, "C")
    except (AttributeError, locale.Error):
        pass
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    _install_exception_hook()
    smoke_test = "--smoke-test" in sys.argv

    try:
        window = AutoCut()
    except Exception:
        if smoke_test:
            logs = ROOT / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            (logs / "smoke-error.txt").write_text(
                traceback.format_exc(),
                encoding="utf-8",
            )
            sys.exit(1)
        raise
    window.show()
    if smoke_test:
        _schedule_smoke_test(app, window)

    sys.exit(app.exec())
