from pathlib import Path
import os
import sys
import ast
import shutil
import subprocess
import json

ROOT = Path(__file__).resolve().parent


# ============================================
# AutoCut AI v0.3.0 Installer
# ============================================

def install():
    print("=" * 55)
    print("      AutoCut AI v0.3.0 — AI Director")
    print("=" * 55)

    main = ROOT / "app" / "main.py"
    module = ROOT / "app" / "director_panel.py"

    if os.name == "nt":
        python = ROOT / ".venv" / "Scripts" / "python.exe"
    else:
        python = ROOT / ".venv" / "bin" / "python"

    if not main.exists() or not python.exists():
        raise SystemExit("AutoCut AI не найден.")

    installer = Path(__file__).read_text(
        encoding="utf-8"
    )

    if not installer.rstrip().endswith(
        "# END AUTOCUT DIRECTOR 030"
    ):
        raise SystemExit(
            "Код скопирован не полностью."
        )

    source = main.read_text(encoding="utf-8")

    if "from events_panel import EventsPanel" not in source:
        raise SystemExit(
            "Сначала установите v0.2.2"
        )

    installed = (
        "from director_panel import DirectorPanel"
        in source
    )

    if not installed:
        if 'tabs.addTab(settings, "⚙ API")' not in source:
            raise SystemExit(
                "Не найдена вкладка API."
            )

        if "class APIWorker(QThread):" not in source:
            raise SystemExit(
                "Не найден модуль подключения API."
            )

    print("[1/5] Резервное копирование...")

    backup = ROOT / "backups" / "v0.2.2"
    backup.mkdir(parents=True, exist_ok=True)

    if not installed and not (backup / "main.py").exists():
        shutil.copy2(
            main,
            backup / "main.py",
        )

    if module.exists():
        shutil.copy2(
            module,
            backup / "director_panel_previous.py",
        )

    for folder in [
        "exports/plans",
        "cache/director",
        "presets",
    ]:
        (ROOT / folder).mkdir(
            parents=True,
            exist_ok=True,
        )

    print("[2/5] Создание AI Director...")

    ast.parse(installer)

    print("[3/5] Обновление интерфейса...")

    if not installed:
        source = source.replace(
            "from events_panel import EventsPanel",
            "from events_panel import EventsPanel\n"
            "from director_panel import DirectorPanel",
            1,
        )

        source = source.replace(
            'tabs.addTab(settings, "⚙ API")',
            "self.director = DirectorPanel("
            "self, APIWorker, normalize_url)\n"
            '        tabs.addTab(self.director, "Режиссёр")\n'
            '        tabs.addTab(settings, "⚙ API")\n'
            "        tabs.tabBar().setUsesScrollButtons(True)",
            1,
        )

        source = source.replace(
            "v0.2.2",
            "v0.3.0",
        )

        source = source.replace(
            'self.setMinimumSize(1050, 650)',
            'self.setMinimumSize(1050, 650)',
        )

        source = source.replace(
            "splitter.setSizes([230, 750, 390])",
            "splitter.setSizes([220, 700, 460])",
        )

        source = source.replace(
            "    def closeEvent(self, event):",
            "    def closeEvent(self, event):\n"
            "        if self.director.worker is not None:\n"
            "            self.show_error("
            '"Дождитесь завершения работы режиссёра.")\n'
            "            event.ignore()\n"
            "            return\n",
            1,
        )

    ast.parse(source)

    print("[4/5] Проверка нового модуля...")

    temporary_module = module.with_suffix(".tmp")

    temporary_module.write_text(
        installer,
        encoding="utf-8",
    )

    temporary_module.replace(module)

    subprocess.check_call(
        [
            str(python),
            "-c",
            "from director_panel import DirectorPanel; "
            "print('AI Director OK')",
        ],
        cwd=str(ROOT / "app"),
    )

    temporary_main = main.with_suffix(".tmp")

    temporary_main.write_text(
        source,
        encoding="utf-8",
    )

    temporary_main.replace(main)

    print("[5/5] Обновление завершено!")
    print()
    print("AutoCut AI v0.3.0")
    print("AI Director установлен.")
    print()

    subprocess.run([
        str(python),
        str(main),
    ])


if __name__ == "__main__":
    install()
    sys.exit(0)


# ============================================
# Модуль AI Director
# ============================================

from PySide6.QtCore import Qt

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QTextEdit,
    QSpinBox,
    QCheckBox,
    QMessageBox,
    QFileDialog,
    QDialog,
    QDialogButtonBox,
    QProgressBar,
)

from paths import ROOT, resource_path


def timestamp(seconds):
    seconds = max(0, int(seconds))

    return (
        f"{seconds // 3600:02}:"
        f"{(seconds // 60) % 60:02}:"
        f"{seconds % 60:02}"
    )


# ============================================
# Стили монтажа
# ============================================

STYLES = {
    "🔥 HYBRID — компания и абсурд": (
        "Естественный юмор, абсурд, "
        "ирония и комедийный тайминг."
    ),

    "😂 Юмористический YouTube": (
        "Создай динамичный развлекательный монтаж "
        "видео с друзьями. Ищи естественные шутки, "
        "иронию, неожиданные ответы, смешные реакции, "
        "противоречия между обещаниями и результатом. "
        "Предлагай комедийные приближения, повторы, "
        "звуковые акценты и мемы только по контексту. "
        "Сохраняй подготовку шутки и её развязку. "
        "Не добавляй эффекты без необходимости."
    ),

    "🎮 Игровой монтаж": (
        "Создай развлекательный игровой монтаж. "
        "Ищи эмоциональные реакции, фейлы, "
        "смешные разговоры, неожиданные события, "
        "напряжённые и динамичные эпизоды. "
        "Не принимай обычную стрельбу или громкие "
        "звуки за доказательство интересного события."
    ),

    "🎒 Влоги и поездки": (
        "Тёплый красивый ролик-влог из путешествия или семейных "
        "поездок. Отбирай спокойные, живые и добрые сцены, "
        "сохраняй начало и завершение моментов, не выдумывай "
        "события и не делай резких комедийных склеек. "
        "К каждой сцене придумай короткий заголовок-подпись "
        "по смыслу: место, событие или настроение. "
        "Избегай повторяющихся и пустых кадров."
    ),

    "❤️ Семейный": (
        "Создай добрый семейный видеоролик. "
        "Сохраняй естественное течение событий, "
        "важные разговоры, положительные эмоции. "
        "Избегай агрессивных эффектов, мемов "
        "и резких переходов. "
        "Отмечай фрагменты с ненормативной лексикой "
        "для удаления или цензуры."
    ),

    "🎥 Кинематографичный": (
        "Создай атмосферный монтаж с плавным "
        "развитием истории, эмоциональными акцентами, "
        "спокойными переходами и музыкальными паузами. "
        "Не придумывай визуальные детали."
    ),

    "📱 Shorts / TikTok": (
        "Создай динамичный короткий ролик. "
        "Выбери сильное начало, понятную завязку "
        "и интересную развязку. "
        "Предложи вертикальное кадрирование, "
        "акцентные субтитры и короткие переходы."
    ),

    "🎙 Разговорный": (
        "Сохраняй смысл диалога. "
        "Предлагай удалять длинные паузы, "
        "повторы и ненужные отступления. "
        "Не нарушай последовательность аргументов."
    ),

    "🧠 Свободный режим": (
        "Выбери подходящий стиль монтажа "
        "исходя из пожеланий пользователя "
        "и доступного содержания."
    ),
}


# ============================================
# Подготовка расшифровки
# ============================================

def prepare_transcript(data):
    rows = []

    for segment in data.get("segments", []):
        text = str(
            segment.get("text", "")
        ).strip()

        if not text:
            continue

        start = float(
            segment.get("start", 0)
        )

        end = float(
            segment.get("end", start)
        )

        rows.append(
            f"[{timestamp(start)}-"
            f"{timestamp(end)}] {text}"
        )

    return "\n".join(rows)


# ============================================
# Сжатая карта событий
# ============================================

def prepare_events(data):
    windows = {}

    for event in data.get("events", []):
        time = float(
            event.get("time", 0)
        )

        kind = event.get("type", "")

        window = int(time // 15) * 15

        if window not in windows:
            windows[window] = {
                "motion": 0,
                "scene": 0,
                "loud": [],
                "highlight": [],
                "laughter": [],
                "silence": [],
            }

        bucket = windows[window]

        if kind == "motion":
            bucket["motion"] += 1

        elif kind == "scene":
            bucket["scene"] += 1

        elif kind == "loud":
            bucket["loud"].append(
                timestamp(time)
            )

        elif kind == "highlight":
            bucket["highlight"].append(
                timestamp(time)
            )

        elif kind == "laughter":
            bucket["laughter"].append(
                f"{timestamp(time)} "
                f"({float(event.get('score', 0)):.2f})"
            )

        elif kind == "silence":
            length = float(
                event.get("duration", 0)
            )

            if length >= 4:
                bucket["silence"].append(
                    f"{timestamp(time)} "
                    f"({length:.1f} сек.)"
                )

    result = []

    for window, bucket in sorted(windows.items()):
        parts = []

        if bucket["motion"]:
            parts.append(
                f"движений: {bucket['motion']}"
            )

        if bucket["scene"]:
            parts.append(
                f"смен сцен: {bucket['scene']}"
            )

        if bucket["loud"]:
            parts.append(
                "громко: "
                + ", ".join(bucket["loud"])
            )

        if bucket["highlight"]:
            parts.append(
                "движение со звуком: "
                + ", ".join(bucket["highlight"])
            )

        if bucket["laughter"]:
            parts.append(
                "смех: "
                + ", ".join(bucket["laughter"])
            )

        if bucket["silence"]:
            parts.append(
                "паузы: "
                + ", ".join(bucket["silence"])
            )

        if parts:
            result.append(
                f"[{timestamp(window)}] "
                + "; ".join(parts)
            )

    return "\n".join(result)


# ============================================
# Диалог подтверждения API
# ============================================

class PreviewDialog(QDialog):
    def __init__(
        self,
        parent,
        base,
        model,
        system_text,
        content,
    ):
        super().__init__(parent)

        self.setWindowTitle(
            "Подтверждение отправки в API"
        )

        self.resize(760, 600)

        layout = QVBoxLayout(self)

        title = QLabel(
            "✦ Предпросмотр запроса"
        )

        title.setObjectName("title")

        layout.addWidget(title)

        size = len(system_text) + len(content)

        info = QLabel(
            f"Провайдер: {base}\n"
            f"Модель: {model}\n"
            f"Количество символов: {size:,}\n\n"
            "Будет отправлен текст анализа. "
            "При включенном Vision AI также отправляются "
            "подтвержденные изображения. "
            "Полный видеофайл и аудио не отправляются.\n"
            "Провайдер может списать средства за запрос.\n"
            "Если ответ не пройдёт проверку JSON, приложение может "
            "автоматически отправить один запрос на исправление — "
            "это ещё один оплачиваемый запрос."
        )

        info.setTextFormat(Qt.PlainText)
        info.setWordWrap(True)

        layout.addWidget(info)

        preview = QTextEdit()
        preview.setReadOnly(True)

        preview.setPlainText(
            "СИСТЕМНАЯ ИНСТРУКЦИЯ:\n\n"
            + system_text
            + "\n\nМАТЕРИАЛЫ:\n\n"
            + content
        )

        layout.addWidget(preview, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok
            | QDialogButtonBox.Cancel
        )

        buttons.button(
            QDialogButtonBox.Ok
        ).setText("Отправить в API")

        buttons.button(
            QDialogButtonBox.Cancel
        ).setText("Отмена")

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout.addWidget(buttons)


# ============================================
# Вкладка AI Director
# ============================================

import studio_engine as studio
from director_worker import DirectorWorker
from multireel import MultiReelWorker

class DirectorPanel(QWidget):
    def __init__(
        self,
        editor,
        worker_class,
        normalize_url,
    ):
        super().__init__()

        self.editor = editor
        self.worker_class = worker_class
        self.normalize_url = normalize_url

        self.worker = None
        self.last_result = ""
        self.last_source = ""
        self.last_sources = []
        self.last_model = ""
        self.last_vlog = False
        self.auto_render = False

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        title = QLabel("✦ AI Director")
        title.setObjectName("title")

        layout.addWidget(title)

        description = QLabel(
            "Интеллектуальное планирование монтажа"
        )

        description.setObjectName("muted")
        description.setWordWrap(True)

        layout.addWidget(description)

        # Выбор стиля

        self.style = QComboBox()

        for name in STYLES:
            self.style.addItem(name)

        self.style.setCurrentText("🔥 HYBRID — компания и абсурд")

        layout.addWidget(self.style)

        # Продолжительность

        duration_layout = QHBoxLayout()

        duration_layout.addWidget(
            QLabel("Длительность:")
        )

        self.minutes = QSpinBox()

        self.minutes.setRange(0, 600)
        self.minutes.setValue(15)
        self.minutes.setSpecialValueText("Авто")
        self.minutes.setSuffix(" мин.")

        self.minutes.setStyleSheet(
            "background: #151C2B;"
            "border: 1px solid #2A3652;"
            "border-radius: 7px;"
            "padding: 6px;"
        )

        duration_layout.addWidget(
            self.minutes
        )

        layout.addLayout(duration_layout)

        # Источники информации

        self.use_transcript = QCheckBox(
            "Использовать расшифровку"
        )

        self.use_transcript.setChecked(True)

        layout.addWidget(
            self.use_transcript
        )

        self.use_events = QCheckBox(
            "Использовать события"
        )

        self.use_events.setChecked(True)

        layout.addWidget(
            self.use_events
        )
        self.use_vision = QCheckBox(
            'Vision AI — отправить выбранные кадры'
        )
        self.use_vision.setChecked(False)
        layout.addWidget(self.use_vision)
        self.use_multi = QCheckBox(
            "Мульти-ролик: все видео медиатеки"
        )
        self.use_multi.setChecked(True)
        self.use_multi.setToolTip(
            "Все файлы из медиатеки анализируются по частям, "
            "а лучшие моменты собираются в один ролик. "
            "Модель и API берутся из вкладки API."
        )
        layout.addWidget(self.use_multi)
        self.last_limit = 0
        self.last_duration = 0
        self.last_humor = False

        # Пользовательские пожелания

        self.instructions = QTextEdit()

        self.instructions.setPlaceholderText(
            "Опиши желаемый монтаж...\n"
            "Например: оставь самые смешные "
            "разговоры и придумай вступление."
        )

        self.instructions.setMaximumHeight(95)

        layout.addWidget(
            self.instructions
        )

        # Кнопка запуска

        self.generate = QPushButton(
            "✦ Создать план монтажа"
        )

        self.generate.setObjectName("primary")

        self.generate.clicked.connect(
            self.start
        )

        layout.addWidget(self.generate)
        self.cancel_button = QPushButton("■ Остановить")
        self.cancel_button.setObjectName("danger")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_work)
        self.cancel_button.hide()
        layout.addWidget(self.cancel_button)

        # Прогресс

        self.progress = QProgressBar()

        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(7)

        self.progress.setStyleSheet(
            "QProgressBar {"
            "background: #182035;"
            "border: none;"
            "border-radius: 3px;"
            "}"
            "QProgressBar::chunk {"
            "background: #8B5CF6;"
            "border-radius: 3px;"
            "}"
        )

        self.progress.hide()

        layout.addWidget(self.progress)

        self.status = QLabel(
            "Подготовьте анализ видео."
        )

        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)

        layout.addWidget(self.status)

        # Результаты

        self.output = QTextEdit()
        self.output.setReadOnly(True)

        self.output.setPlaceholderText(
            "Здесь появится план монтажа..."
        )

        layout.addWidget(self.output, 1)

        self.save_button = QPushButton(
            "Сохранить план монтажа"
        )

        self.save_button.setEnabled(False)

        self.save_button.clicked.connect(
            self.save_plan
        )

        layout.addWidget(self.save_button)

    # ----------------------------------------

    def error(self, text):
        QMessageBox.warning(
            self,
            "AI Director",
            str(text),
        )

    # ----------------------------------------

    def selected_video(self):
        row = self.editor.media.currentRow()

        if not 0 <= row < len(self.editor.files):
            return None

        return self.editor.files[row]

    # ----------------------------------------

    def same_source(self, data, path):
        if not isinstance(data, dict):
            return False

        source = data.get("source")

        if not source:
            return False

        try:
            return (
                Path(source).resolve()
                == Path(path).resolve()
            )

        except OSError:
            return False

    def vlog_requested(self):
        try:
            name = self.style.currentText()
        except Exception:
            name = ""
        return bool(
            getattr(self.editor, "vlog_enabled", False)
            or name.startswith("🎒")
        )

    # ----------------------------------------

    def start(self):
        if self.worker is not None:
            return

        if self.use_multi.isChecked():
            self.start_multi()
            return

        path = self.selected_video()

        if not path:
            self.error(
                "Выберите видео в медиатеке."
            )
            return

        if not Path(path).is_file():
            self.error(
                "Исходный файл не найден."
            )
            return

        if (
            not self.use_transcript.isChecked()
            and not self.use_events.isChecked()
        ):
            self.error(
                "Выберите хотя бы один источник анализа."
            )
            return

        model = (
            self.editor.model.currentText().strip()
        )

        if not model:
            self.error(
                "Выберите модель во вкладке API."
            )
            return

        try:
            base = self.normalize_url(
                self.editor.api_url.text()
            )

        except ValueError as error:
            self.error(error)
            return

        if self.editor.resolved_base:
            base = self.editor.resolved_base
        elif not base.endswith("/v1"):
            base += "/v1"

        key = self.editor.api_key.text().strip()

        transcript_text = ""
        events_text = ""
        event_data = None

        duration = 0.0

        # Чтение результатов Whisper

        if self.use_transcript.isChecked():
            data = self.editor.analysis.result

            if not self.same_source(data, path):
                self.error(
                    "Для выбранного видео не загружена "
                    "расшифровка.\n\n"
                    "Откройте вкладку «Анализ», "
                    "выберите ранее использованную модель "
                    "и нажмите «Анализировать видео».\n\n"
                    "Если есть кэш, он загрузится автоматически."
                )
                return

            transcript_text = studio.prepare_speech(
                data
            )

            duration = float(
                data.get("duration", 0)
            )

        # Чтение карты событий

        if self.use_events.isChecked():
            event_data = (
                self.editor.events_panel.result
            )

            if not self.same_source(
                event_data,
                path,
            ):
                self.error(
                    "Для выбранного видео не загружены "
                    "результаты анализа событий.\n\n"
                    "Откройте вкладку «События» и "
                    "нажмите «Найти события» или "
                    "отключите использование событий."
                )
                return

            events_text = prepare_events(
                event_data
            )

            duration = max(
                duration,
                float(
                    event_data.get("duration", 0)
                ),
            )

        if not transcript_text and not events_text:
            self.error(
                "В результатах анализа нет данных."
            )
            return

        # Настройки монтажа

        style_name = self.style.currentText()

        style_description = STYLES.get(
            style_name,
            "",
        )
        vlog_mode = self.vlog_requested()
        if vlog_mode:
            style_name = "🎒 Влоги и поездки"
            style_description = STYLES[style_name]
        strict_laughter = (
            bool(getattr(self.editor, "strict_laughter", True))
            and not vlog_mode
        )
        if strict_laughter:
            if not self.use_events.isChecked():
                self.error(
                    "Для строгого отбора «только со смехом» "
                    "включите использование событий."
                )
                return
            if not bool(getattr(self.editor, "laughter_enabled", True)):
                self.error(
                    "Для строгого отбора включите детектор смеха "
                    "в настройках."
                )
                return
        use_humor = (
            not vlog_mode
            and (
                "Юмористический" in style_name
                or "Игровой" in style_name
                or "HYBRID" in style_name
            )
        )

        minutes = self.minutes.value()

        if minutes == 0:
            target = (
                "Определи оптимальную продолжительность "
                "самостоятельно."
            )
        else:
            target = (
                f"СТРОГИЙ ЛИМИТ: {minutes * 60} секунд. "
                "НЕ ПРЕВЫШАТЬ."
            )

        instructions = (
            self.instructions
            .toPlainText()
            .strip()
        )

        # Системная инструкция

        # SMART_DIRECTOR_042
        prompt_dir = resource_path("prompts")

        try:
            if vlog_mode:
                system_text = (
                    prompt_dir / 'vlog.txt'
                ).read_text(encoding='utf-8-sig')
            else:
                system_text = (
                    prompt_dir / 'director.txt'
                ).read_text(encoding='utf-8-sig')

            if use_humor and not vlog_mode:
                humor = (
                    prompt_dir / 'humor_hybrid.txt'
                ).read_text(encoding='utf-8-sig')

                system_text += '\n\n' + humor

                if 'Игровой' in style_name:
                    style_description = (
                        'Игровой развлекательный монтаж. '
                        'Ищи реальные фейлы, реакции '
                        'и взаимодействия друзей. '
                        'Не выдумывай игровые события.'
                    )
                else:
                    style_description = (
                        'Живой юмористический монтаж '
                        'компании друзей в профиле HYBRID.'
                    )

            if not system_text.strip():
                raise ValueError(
                    'Системный промпт пуст.'
                )

        except (OSError, ValueError) as error:
            self.error(str(error))
            return

        content = (
            "ПАРАМЕТРЫ ПРОЕКТА\n\n"
            f"Исходная длительность: "
            f"{timestamp(duration)}\n"
            f"Стиль: {style_name}\n"
            f"{style_description}\n"
            f"{target}\n\n"

            "ПОЖЕЛАНИЯ ПОЛЬЗОВАТЕЛЯ:\n"
            f"{instructions or 'Нет дополнительных пожеланий.'}"
            "\n\n"

            "НАЧАЛО РАСШИФРОВКИ ВИДЕО\n"
            f"{transcript_text or 'Расшифровка отсутствует.'}"
            "\nКОНЕЦ РАСШИФРОВКИ\n\n"

            "ТЕХНИЧЕСКАЯ КАРТА СОБЫТИЙ\n"
            "События сгруппированы по интервалам "
            "длительностью 15 секунд.\n"
            f"{events_text or 'Карта событий отсутствует.'}"
            "\nКОНЕЦ КАРТЫ СОБЫТИЙ"
        )

        # Защита от слишком больших запросов

        total_size = len(system_text) + len(content)

        if total_size > 240000:
            self.error(
                "Запрос слишком большой для текущей "
                "версии режиссёра.\n\n"
                f"Символов: {total_size:,}\n\n"
                "Попробуйте отключить карту событий "
                "или использовать более короткое видео.\n"
                "Автоматическое разделение длинных "
                "видео будет добавлено отдельно."
            )
            return

        request_content = content
        if self.use_vision.isChecked():
            try:
                request_content = studio.make_vision_content(
                    self, path, duration, content
                )
            except Exception as error:
                self.error(str(error))
                return
            if request_content is None:
                return
            count = sum(
                1 for item in request_content
                if item.get('type') == 'image_url'
            )
            content += (
                f'\n\nVISION AI: будет отправлено кадров: {count}'
            )
        # Подтверждение пользователя

        preview = PreviewDialog(
            self,
            base,
            model,
            system_text,
            content,
        )

        if preview.exec() != QDialog.Accepted:
            return

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": system_text,
                },
                {
                    "role": "user",
                    "content": request_content,
                },
            ],
        }

        self.last_limit = minutes * 60
        self.last_duration = duration
        self.last_humor = use_humor
        self.last_vlog = vlog_mode
        self.last_source = path
        self.last_model = model
        self.last_result = ""

        self.output.clear()

        self.generate.setEnabled(False)
        self.save_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()

        self.progress.show()

        self.status.setText(
            f"Режиссёр анализирует материал...\n"
            f"Модель: {model}"
        )

        self.editor.status.setText(
            "AI Director составляет план монтажа..."
        )

        self.worker = DirectorWorker(
            base,
            key,
            model,
            system_text,
            request_content,
            duration,
            self.last_limit,
            self.last_humor,
            source=path,
            events_data=event_data,
            strict_laughter=strict_laughter,
            vlog_mode=vlog_mode,
        )

        self.worker.status.connect(
            self.status.setText
        )

        self.worker.completed.connect(
            self.director_completed
        )

        self.worker.failed.connect(
            self.failed
        )

        self.worker.cancelled.connect(
            self.single_cancelled
        )

        self.worker.finished.connect(
            self.finished
        )

        self.worker.start()

    # ----------------------------------------

    def start_multi(self):
        paths = [
            path for path in self.editor.files
            if Path(path).is_file()
        ]
        if not paths:
            self.error(
                "Добавьте видео в медиатеку."
            )
            return
        if len(paths) != len(self.editor.files):
            missing = [
                path for path in self.editor.files
                if not Path(path).is_file()
            ]
            self.error(
                "Не найдены файлы:\n"
                + "\n".join(str(path) for path in missing[:5])
            )
            return
        if (
            not self.use_transcript.isChecked()
            and not self.use_events.isChecked()
        ):
            self.error(
                "Выберите хотя бы один источник анализа."
            )
            return

        model = self.editor.model.currentText().strip()
        if not model:
            self.error(
                "Выберите модель во вкладке API."
            )
            return
        try:
            base = self.normalize_url(
                self.editor.api_url.text()
            )
        except ValueError as error:
            self.error(error)
            return
        if self.editor.resolved_base:
            base = self.editor.resolved_base
        elif not base.endswith("/v1"):
            base += "/v1"
        key = self.editor.api_key.text().strip()

        style_name = self.style.currentText()
        style_description = STYLES.get(style_name, "")
        vlog_mode = self.vlog_requested()
        if vlog_mode:
            style_name = "🎒 Влоги и поездки"
            style_description = STYLES[style_name]
        laughter_enabled = bool(
            getattr(self.editor, "laughter_enabled", True)
        )
        laughter_sensitivity = int(
            getattr(self.editor, "laughter_sensitivity", 55)
        )
        strict_laughter = bool(
            getattr(self.editor, "strict_laughter", True)
        ) and not vlog_mode
        if strict_laughter and not self.use_events.isChecked():
            self.error(
                "Для строгого отбора по смеху включите "
                "«Использовать события»."
            )
            return
        if strict_laughter and not laughter_enabled:
            self.error(
                "Для строгого отбора включите «Определять смех "
                "локально (YAMNet)» в настройках."
            )
            return
        minutes = self.minutes.value()
        instructions = (
            self.instructions.toPlainText().strip()
        )
        use_humor = (
            not vlog_mode
            and (
                "Юмористический" in style_name
                or "Игровой" in style_name
                or "HYBRID" in style_name
            )
        )
        if use_humor:
            if "Игровой" in style_name:
                style_description = (
                    "Игровой развлекательный монтаж. "
                    "Ищи реальные фейлы, реакции "
                    "и взаимодействия друзей. "
                    "Не выдумывай игровые события."
                )
            else:
                style_description = (
                    "Живой юмористический монтаж "
                    "компании друзей в профиле HYBRID."
                )

        source_lines = [
            f"VIDEO_{index + 1:02d} — {Path(path).name}"
            for index, path in enumerate(paths)
        ]
        summary = (
            "МУЛЬТИ-РОЛИК AutoCut AI v1.0\n\n"
            f"Файлов: {len(paths)}\n"
            f"Стиль: {style_name}\n"
            f"Режим: "
            + ("Влог" if vlog_mode else "Смешные моменты")
            + "\n"
            + (
                f"Лимит: {minutes} мин.\n"
                if minutes
                else "Лимит: авто\n"
            )
            + f"Расшифровка: "
            + ("да" if self.use_transcript.isChecked() else "нет")
            + "\nСобытия: "
            + ("да" if self.use_events.isChecked() else "нет")
            + "\nVision AI: не используется в мульти-режиме\n\n"
            "Смех: "
            + (
                "строгий отбор (нужен реальный смех)"
                if strict_laughter
                else (
                    "выключен"
                    if not laughter_enabled
                    else "как подсказка"
                )
            )
            + f", чувствительность {laughter_sensitivity}/100\n\n"
            "ИСТОЧНИКИ:\n"
            + "\n".join(source_lines)
            + "\n\nПОЖЕЛАНИЯ:\n"
            + (instructions or "Нет дополнительных пожеланий.")
            + "\n\nБудет выполнено два прохода API: "
            "поиск кандидатов по частям и финальный отбор "
            "с порядком показа. Провайдер может списать "
            "средства за каждый запрос."
        )
        preview = PreviewDialog(
            self,
            base,
            model,
            "Мульти-ролик: анализ всех файлов по частям "
            "и сборка одного ролика.",
            summary,
        )
        if not self.auto_render and preview.exec() != QDialog.Accepted:
            return

        self.last_limit = minutes * 60
        self.last_duration = 0
        self.last_humor = use_humor
        self.last_source = paths[0]
        self.last_sources = list(paths)
        self.last_model = model
        self.last_vlog = vlog_mode
        self.last_result = ""
        self.output.clear()
        self.generate.setEnabled(False)
        self.save_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText(
            f"Мульти-ролик: {len(paths)} файл(ов)..."
        )
        self.editor.status.setText(
            "AI Director готовит мульти-ролик..."
        )

        self.worker = MultiReelWorker(
            paths,
            base,
            key,
            model,
            style_name,
            style_description,
            instructions,
            minutes,
            self.use_transcript.isChecked(),
            self.use_events.isChecked(),
            self.editor.analysis.model.currentData(),
            self.editor.analysis.language.currentData(),
            self.editor.analysis.device.currentData(),
            self.editor.events_panel.mode.currentData(),
            use_humor,
            use_laughter=laughter_enabled,
            laughter_sensitivity=laughter_sensitivity,
            strict_laughter=strict_laughter,
            vlog_mode=vlog_mode,
        )
        self.worker.progress.connect(self.progress.setValue)
        self.worker.status.connect(self.status.setText)
        self.worker.completed.connect(self.multi_completed)
        self.worker.failed.connect(self.failed)
        self.worker.cancelled.connect(self.multi_cancelled)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def multi_completed(self, result):
        should_render = self.auto_render
        self.auto_render = False
        if not isinstance(result, dict):
            self.error("Получен неизвестный формат результата.")
            return
        plan = result.get("plan", "")
        if not plan.strip():
            self.error("Режиссёр вернул пустой план.")
            return
        self.last_result = plan
        self.last_sources = list(
            result.get("paths", self.last_sources)
        )
        self.last_source = (
            self.last_sources[0] if self.last_sources else ""
        )
        self.output.setPlainText(plan)
        self.save_button.setEnabled(True)
        status = (
            f"✓ Кандидатов: {result.get('candidate_count', 0)}; "
            f"выбрано: {result.get('selected', 0)}; "
            f"длительность: {studio.stamp(result.get('total', 0))}"
        )
        warnings = result.get("warnings") or []
        if warnings:
            status += f"\nПредупреждений: {len(warnings)}"
        self.status.setText(status)
        self.editor.status.setText(
            "Smart Director: мульти-ролик готов"
        )
        if should_render:
            callback = getattr(
                self.editor,
                "auto_render_vlog",
                None,
            )
            if callback is not None:
                callback()

    def multi_cancelled(self):
        self.auto_render = False
        self.status.setText("Мульти-ролик остановлен")

    def single_cancelled(self):
        self.status.setText("Создание плана остановлено")

    def cancel_work(self):
        if self.worker is None:
            return
        self.cancel_button.setEnabled(False)
        self.status.setText("Останавливаю...")
        self.worker.requestInterruption()

    def director_completed(self, result):
        if not isinstance(result, dict):
            self.error("Получен неизвестный формат результата.")
            return
        plan = str(result.get("plan", "")).strip()
        if not plan:
            self.error("Режиссёр вернул пустой план.")
            return
        self.last_result = plan
        self.output.setPlainText(plan)
        self.save_button.setEnabled(True)
        self.status.setText(
            f"✓ Выбрано групп: {result.get('selected', 0)} "
            f"из {result.get('found', 0)}\n"
            f"Длительность: {studio.stamp(result.get('total', 0))}"
        )
        self.editor.status.setText(
            "Smart Director: монтажный план готов"
        )

    # ----------------------------------------

    def completed(self, result):
        if not isinstance(result, str):
            self.error(
                "Получен неизвестный формат ответа."
            )
            return

        if not result.strip():
            self.error(
                "Нейросеть вернула пустой ответ."
            )
            return

        try:
            limit = self.last_limit
            budget = max(1, limit - 1) if limit else 0
            plan, total, found, selected = studio.process_result(
                result,
                self.last_duration,
                budget,
                self.last_humor,
            )
            if limit:
                plan = plan.replace(
                    f'Лимит в секундах: {budget}',
                    f'Лимит в секундах: {limit}',
                    1,
                )
            self.last_result = plan
            self.output.setPlainText(plan)
            self.save_button.setEnabled(True)
            self.status.setText(
                f'✓ Выбрано групп: {selected} из {found}\n'
                f'Длительность: {studio.stamp(total)}'
            )
            self.editor.status.setText(
                'Smart Director: монтажный план готов'
            )
        except Exception as error:
            self.last_result = ''
            self.output.setPlainText(result)
            self.save_button.setEnabled(False)
            self.status.setText('План не прошёл проверку')
            self.error(str(error))

    def failed(self, message):
        self.auto_render = False
        self.status.setText(
            "Ошибка подключения к нейросети"
        )

        self.editor.status.setText(
            "Ошибка AI Director"
        )

        self.error(
            str(message)
            + "\n\n"
            "Если запрос слишком большой, "
            "попробуйте модель с большим "
            "контекстным окном или отключите "
            "использование событий."
        )

    # ----------------------------------------

    def finished(self):
        self.progress.hide()
        self.cancel_button.hide()
        self.cancel_button.setEnabled(False)

        self.generate.setEnabled(True)

        if self.worker:
            self.worker.deleteLater()

        self.worker = None

    # ----------------------------------------

    def save_plan(self):
        if not self.last_result:
            return

        name = Path(
            self.last_source
        ).stem

        default_path = (
            ROOT
            / "exports"
            / "plans"
            / f"{name}_plan.txt"
        )
        (ROOT / "exports" / "plans").mkdir(parents=True, exist_ok=True)

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить план монтажа",
            str(default_path),
            "Текстовый документ (*.txt)",
        )

        if not path:
            return

        try:
            content = (
                "AutoCut AI — AI Director\n"
                "Версия: 1.0.0\n"
                f"Модель: {self.last_model}\n"
                f"Исходников: {len(self.last_sources) or 1}\n"
                f"Первый исходник: {Path(self.last_source).name}\n"
                + "=" * 50
                + "\n\n"
                + self.last_result
            )

            Path(path).write_text(
                content,
                encoding="utf-8",
            )

            self.status.setText(
                "✓ План сохранён"
            )

        except OSError as error:
            self.error(error)


# END AUTOCUT DIRECTOR 030
