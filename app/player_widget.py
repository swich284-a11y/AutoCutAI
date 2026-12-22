"""Красивый видеоплеер AutoCut AI с кликом, клавишами и предпросмотром фрагментов."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal, QEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QVBoxLayout,
    QComboBox,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget


def format_time(ms):
    ms = max(0, int(ms or 0))
    seconds = ms // 1000
    hours = seconds // 3600
    minutes = (seconds // 60) % 60
    secs = seconds % 60
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class SeekSlider(QSlider):
    """Слайдер, по которому можно кликнуть в любом месте дорожки."""

    seekRequested = Signal(int)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            option = QStyleOptionSlider()
            self.initStyleOption(option)
            style = self.style()
            groove = style.subControlRect(
                QStyle.CC_Slider, option, QStyle.SC_SliderGroove, self
            )
            handle = style.subControlRect(
                QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self
            )
            if groove.width() > handle.width():
                x = event.position().x() - groove.x() - handle.width() / 2
                value = QStyle.sliderValueFromPosition(
                    self.minimum(),
                    self.maximum(),
                    int(x),
                    groove.width() - handle.width(),
                )
                self.setValue(value)
                self.seekRequested.emit(value)
        super().mousePressEvent(event)


class PlayerPanel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("playerCard")
        self._clip_end = None
        self._pending_range = None
        self._current_path = None
        self._last_volume = 70
        self._suppress_click = False
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self.toggle_play)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.7)
        self.player.setAudioOutput(self.audio)

        self._build()

        self.player.setVideoOutput(self.video)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.positionChanged.connect(self._position_changed)
        self.player.playbackStateChanged.connect(self._state_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.video.fullScreenChanged.connect(self._fullscreen_changed)
        self.video.installEventFilter(self)
        self.video.setFocusPolicy(Qt.StrongFocus)

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        eyebrow = QLabel("ПЛЕЕР")
        eyebrow.setObjectName("eyebrow")
        self.video_title = QLabel("Предпросмотр")
        self.video_title.setObjectName("playerTitle")
        self.video_title.setMinimumWidth(160)
        header.addWidget(eyebrow)
        header.addWidget(self.video_title)
        header.addStretch()
        self.quality_label = QLabel("MP4 · AUDIO · PREVIEW")
        self.quality_label.setObjectName("muted")
        header.addWidget(self.quality_label)
        layout.addLayout(header)

        self.video_frame = QFrame()
        self.video_frame.setObjectName("videoFrame")
        video_layout = QGridLayout(self.video_frame)
        video_layout.setContentsMargins(0, 0, 0, 0)

        self.video = QVideoWidget()
        self.video.setObjectName("videoView")
        self.video.setMinimumWidth(380)
        self.video.setMinimumHeight(320)
        video_layout.addWidget(self.video, 0, 0)

        self.placeholder = QLabel(
            "Нажмите «Импорт видео» или перетащите файлы в окно\n"
            "Пробел — пауза · ←/→ — ±5 сек · F — во весь экран"
        )
        self.placeholder.setObjectName("videoPlaceholder")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setAttribute(Qt.WA_TransparentForMouseEvents)
        video_layout.addWidget(self.placeholder, 0, 0)
        self.placeholder.raise_()
        layout.addWidget(self.video_frame, 1)

        self.seek = SeekSlider(Qt.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.setSingleStep(500)
        self.seek.setPageStep(5000)
        self.seek.sliderMoved.connect(self._seek_to)
        self.seek.seekRequested.connect(self._seek_to)
        layout.addWidget(self.seek)

        controls = QHBoxLayout()
        controls.setSpacing(8)

        self.play_button = QPushButton("▶")
        self.play_button.setObjectName("playButton")
        self.play_button.setFixedSize(48, 48)
        self.play_button.setToolTip("Воспроизвести / пауза (Пробел)")
        self.play_button.clicked.connect(self.toggle_play)
        controls.addWidget(self.play_button)

        self.back_button = QPushButton("−5")
        self.back_button.setObjectName("iconButton")
        self.back_button.setFixedSize(40, 38)
        self.back_button.setToolTip("Назад на 5 секунд (←)")
        self.back_button.clicked.connect(lambda: self.jump(-5000))
        controls.addWidget(self.back_button)

        self.forward_button = QPushButton("+5")
        self.forward_button.setObjectName("iconButton")
        self.forward_button.setFixedSize(40, 38)
        self.forward_button.setToolTip("Вперёд на 5 секунд (→)")
        self.forward_button.clicked.connect(lambda: self.jump(5000))
        controls.addWidget(self.forward_button)

        self.time = QLabel("00:00 / 00:00")
        self.time.setObjectName("timeLabel")
        self.time.setMinimumWidth(126)
        controls.addWidget(self.time)

        controls.addStretch()

        self.speed = QComboBox()
        self.speed.setFixedWidth(82)
        self.speed.setToolTip("Скорость воспроизведения")
        for label, value in [
            ("0.5×", 0.5),
            ("0.75×", 0.75),
            ("1×", 1.0),
            ("1.25×", 1.25),
            ("1.5×", 1.5),
            ("2×", 2.0),
        ]:
            self.speed.addItem(label, value)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(
            lambda _: self.player.setPlaybackRate(
                float(self.speed.currentData() or 1.0)
            )
        )
        controls.addWidget(self.speed)

        self.mute_button = QPushButton("🔊")
        self.mute_button.setObjectName("iconButton")
        self.mute_button.setFixedSize(40, 38)
        self.mute_button.setToolTip("Выключить звук (M)")
        self.mute_button.clicked.connect(self.toggle_mute)
        controls.addWidget(self.mute_button)

        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setFixedWidth(105)
        self.volume.setToolTip("Громкость (↑/↓)")
        self.volume.valueChanged.connect(self._volume_changed)
        controls.addWidget(self.volume)

        self.fullscreen_button = QPushButton("⛶")
        self.fullscreen_button.setObjectName("iconButton")
        self.fullscreen_button.setFixedSize(40, 38)
        self.fullscreen_button.setToolTip("Во весь экран (F)")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        controls.addWidget(self.fullscreen_button)

        layout.addLayout(controls)

        hint = QLabel(
            "Клик по видео — пауза · двойной клик — во весь экран · "
            "перетаскивайте ролики прямо в окно"
        )
        hint.setObjectName("muted")
        layout.addWidget(hint)

    # ----------------------------------------
    # Совместимость со старым API QMediaPlayer, который используют панели.
    def setPosition(self, position):
        self.player.setPosition(int(position))

    def play(self):
        self.player.play()

    def pause(self):
        self.player.pause()

    def stop(self):
        self.player.stop()

    def duration(self):
        return self.player.duration()

    def position(self):
        return self.player.position()

    def _set_placeholder(self, visible):
        self.placeholder.setVisible(bool(visible))
        if visible:
            self.placeholder.raise_()

    def _seek_to(self, value):
        self._clip_end = None
        self.player.setPosition(int(value))

    def jump(self, delta):
        if self.player.duration() <= 0:
            return
        position = self.player.position() + delta
        self.player.setPosition(
            max(0, min(int(position), int(self.player.duration())))
        )

    def set_source(self, path):
        path = str(path)
        if self._current_path == path:
            return
        self._current_path = path
        self._clip_end = None
        self._pending_range = None
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(path))
        self.video_title.setText(Path(path).name)
        self.video_title.setToolTip(path)
        self._set_placeholder(False)
        self.seek.blockSignals(True)
        self.seek.setValue(0)
        self.seek.blockSignals(False)
        self.time.setText("00:00 / 00:00")

    def clear(self):
        self._current_path = None
        self._clip_end = None
        self._pending_range = None
        self.player.stop()
        self.player.setSource(QUrl())
        self.video_title.setText("Предпросмотр")
        self.video_title.setToolTip("")
        self._set_placeholder(True)
        self.seek.setRange(0, 0)
        self.seek.setValue(0)
        self.time.setText("00:00 / 00:00")
        self._set_playing(False)

    def play_clip(self, source, start, end):
        source = str(source)
        if self._current_path != source:
            self.set_source(source)
        start_ms = max(0, int(float(start) * 1000))
        end_ms = max(start_ms, int(float(end) * 1000))
        self._pending_range = (start_ms, end_ms)
        self._clip_end = end_ms
        if self.player.mediaStatus() in (
            QMediaPlayer.LoadedMedia,
            QMediaPlayer.BufferedMedia,
        ):
            self._apply_pending_range()
        else:
            self.player.play()
        return True

    def _apply_pending_range(self):
        if not self._pending_range:
            return
        start_ms, end_ms = self._pending_range
        self._pending_range = None
        self._clip_end = end_ms
        self._seek_to(start_ms)
        self.player.play()

    # ----------------------------------------
    def toggle_play(self):
        if not self._current_path:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def toggle_mute(self):
        muted = not self.audio.isMuted()
        self.audio.setMuted(muted)
        if not muted and self.volume.value() == 0:
            self.volume.setValue(self._last_volume)
        self._update_volume_icon()

    def _volume_changed(self, value):
        if value > 0:
            self._last_volume = value
            if self.audio.isMuted():
                self.audio.setMuted(False)
        self.audio.setVolume(value / 100)
        self._update_volume_icon()

    def _update_volume_icon(self):
        if self.audio.isMuted() or self.volume.value() == 0:
            self.mute_button.setText("🔇")
        else:
            self.mute_button.setText("🔊")

    def toggle_fullscreen(self):
        self.video.setFullScreen(not self.video.isFullScreen())

    def _fullscreen_changed(self, fullscreen):
        self.fullscreen_button.setText("⤡" if fullscreen else "⛶")
        self.fullscreen_button.setToolTip(
            "Выйти из полноэкранного режима (Esc)"
            if fullscreen
            else "Во весь экран (F)"
        )

    # ----------------------------------------
    def _duration_changed(self, duration):
        self.seek.blockSignals(True)
        self.seek.setRange(0, max(0, int(duration)))
        self.seek.blockSignals(False)
        self._update_time(self.player.position())

    def _position_changed(self, position):
        if self._clip_end is not None and position >= self._clip_end:
            end = self._clip_end
            self._clip_end = None
            self.player.pause()
            self.player.setPosition(end)
            self._update_time(end)
            return
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        self._update_time(position)

    def _update_time(self, position):
        self.time.setText(
            f"{format_time(position)} / "
            f"{format_time(self.player.duration())}"
        )

    def _set_playing(self, playing):
        self.play_button.setText("❚❚" if playing else "▶")

    def _state_changed(self, state):
        self._set_playing(state == QMediaPlayer.PlayingState)

    def _media_status_changed(self, status):
        if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia):
            self._set_placeholder(False)
            self._apply_pending_range()
        elif status in (QMediaPlayer.NoMedia, QMediaPlayer.InvalidMedia):
            if status == QMediaPlayer.InvalidMedia:
                self.placeholder.setText(
                    "Не удалось открыть видео.\n"
                    "Проверьте кодек или путь к файлу."
                )
                self._set_placeholder(True)
            self._set_playing(False)

    # ----------------------------------------
    def eventFilter(self, obj, event):
        if obj is self.video:
            if event.type() == QEvent.KeyPress:
                if self._handle_key(event.key()):
                    return True
            elif event.type() == QEvent.MouseButtonRelease:
                if event.button() == Qt.LeftButton:
                    if self._suppress_click:
                        self._suppress_click = False
                    else:
                        self._click_timer.start(220)
            elif event.type() == QEvent.MouseButtonDblClick:
                if event.button() == Qt.LeftButton:
                    self._click_timer.stop()
                    self._suppress_click = True
                    self.toggle_fullscreen()
                    return True
        return super().eventFilter(obj, event)

    def _handle_key(self, key):
        if key == Qt.Key_Space:
            self.toggle_play()
            return True
        if key == Qt.Key_Left:
            self.jump(-5000)
            return True
        if key == Qt.Key_Right:
            self.jump(5000)
            return True
        if key == Qt.Key_Up:
            self.volume.setValue(min(100, self.volume.value() + 5))
            return True
        if key == Qt.Key_Down:
            self.volume.setValue(max(0, self.volume.value() - 5))
            return True
        if key == Qt.Key_M:
            self.toggle_mute()
            return True
        if key == Qt.Key_F:
            self.toggle_fullscreen()
            return True
        if key == Qt.Key_Escape and self.video.isFullScreen():
            self.video.setFullScreen(False)
            return True
        return False
