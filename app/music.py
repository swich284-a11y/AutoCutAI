"""Лёгкая фоновая музыка для режима влогов.

Трек синтезируется локально: мягкие септаккорды и редкие колокольчики,
без внешних файлов, лицензий и интернета. Звук намеренно тихий, чтобы
он оставался фоном под речью.
"""

import math
import wave
from pathlib import Path

import numpy as np


SAMPLE_RATE = 48000
CHUNK_SECONDS = 5.0


CHORDS = [
    (130.81, 196.00, 261.63, 329.63, 392.00),   # Cmaj9
    (110.00, 164.81, 220.00, 329.63, 392.00),   # Am9
    (87.31, 130.81, 174.61, 261.63, 329.63),    # Fmaj7
    (98.00, 146.83, 196.00, 246.94, 293.66),    # G6/9
]


def _ramp(t, start, end, width=1.1):
    """Мягкое окно без щелчков."""
    start_gain = np.clip((t - start) / width, 0.0, 1.0)
    end_gain = np.clip((end - t) / width, 0.0, 1.0)
    return start_gain * end_gain


def _render_events(duration):
    chord_length = 4.8
    overlap = 1.15
    chords = []
    for index, chord in enumerate(CHORDS):
        start = index * chord_length - overlap * 0.5
        end = start + chord_length + overlap
        if start >= duration:
            break
        chords.append((start, min(end, duration), chord))
    notes = (523.25, 659.25, 783.99, 880.00,
             659.25, 783.99, 987.77, 659.25)
    bells = [
        (0.85 + index * 2.35, frequency)
        for index, frequency in enumerate(notes)
        if 0.85 + index * 2.35 < duration
    ]
    return chords, bells


def _chunk(t, duration, chords, bells):
    left = np.zeros(len(t), dtype=np.float64)
    right = np.zeros(len(t), dtype=np.float64)
    start_time, end_time = float(t[0]), float(t[-1])

    for chord_start, chord_end, chord in chords:
        if chord_end <= start_time or chord_start >= end_time:
            continue
        window = _ramp(t, chord_start, chord_end)
        for note_index, frequency in enumerate(chord):
            gain = (0.085, 0.062, 0.052, 0.042, 0.034)[note_index]
            phase = 0.08 * note_index
            vibrato = 0.0018 * np.sin(2.0 * math.pi * 0.13 * t + phase)
            left += window * gain * np.sin(
                2.0 * math.pi * frequency * t + phase + vibrato
            )
            right += window * gain * np.sin(
                2.0 * math.pi * frequency * 1.003 * t
                + phase * 1.7
                + vibrato * 1.3
            ) * 0.94

    for bell_start, frequency in bells:
        if bell_start > end_time or bell_start < start_time - 12.0:
            continue
        age = np.clip(t - bell_start, 0.0, 12.0)
        active = (t >= bell_start).astype(np.float64)
        decay = np.exp(-age * 2.7) * active
        decay *= np.clip(age * 35.0, 0.0, 1.0)
        tone = (
            np.sin(2.0 * math.pi * frequency * age)
            + 0.20 * np.sin(2.0 * math.pi * frequency * 2.0 * age)
        )
        left += decay * tone * 0.030
        right += decay * tone * 0.027

    fade = np.clip(t / 1.6, 0.0, 1.0) * np.clip(
        (duration - t) / 1.8, 0.0, 1.0
    )
    left *= fade
    right *= fade
    return left, right


def synthesize(path, duration):
    """Создать стерео-WAV длиной duration секунд без больших массивов в RAM."""
    duration = max(0.5, float(duration))
    count = int(round(duration * SAMPLE_RATE))
    chords, bells = _render_events(duration)
    chunk_size = int(CHUNK_SECONDS * SAMPLE_RATE)

    # Первый проход определяет пик, не держа всю музыку в памяти.
    peak = 1e-6
    for start in range(0, count, chunk_size):
        size = min(chunk_size, count - start)
        t = np.arange(start, start + size, dtype=np.float64) / SAMPLE_RATE
        left, right = _chunk(t, duration, chords, bells)
        peak = max(
            peak,
            float(np.max(np.abs(left))) if size else 0.0,
            float(np.max(np.abs(right))) if size else 0.0,
        )
    scale = 0.62 / peak

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        for start in range(0, count, chunk_size):
            size = min(chunk_size, count - start)
            t = np.arange(start, start + size, dtype=np.float64) / SAMPLE_RATE
            left, right = _chunk(t, duration, chords, bells)
            data = np.stack(
                (left * scale, right * scale),
                axis=1,
            )
            pcm = np.clip(
                data * 32767.0, -32768, 32767
            ).astype("<i2")
            file.writeframes(pcm.tobytes())
    return path
