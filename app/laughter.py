"""Локальный детектор смеха на YAMNet (ONNX), без обращения к API.

Модель Google YAMNet (AudioSet, Apache-2.0) обучена на 521 классе
звуков; для нас важны Laughter, Baby laughter, Giggle, Snicker,
Belly laugh и Chuckle. Мы считаем уверенность смеха по максимуму
этих классов в окне ~1 секунда и склеиваем соседние кадры.
"""

from functools import lru_cache
import threading

import numpy as np

from paths import resource_path


MODEL_RELATIVE = ("assets", "laughter", "yamnet.onnx")
SAMPLE_RATE = 16000
WINDOW_SAMPLES = 15600
HOP_SAMPLES = 8000
FRAME_HOP_SECONDS = 0.48
LAUGH_CLASS_IDS = (13, 14, 15, 16, 17, 18)
DEFAULT_SENSITIVITY = 55
# Один короткий смешок может дать всего одно окно YAMNet: не теряем его.
MIN_HITS = 1

_LOCK = threading.Lock()


def threshold_for(sensitivity):
    """Чем выше чувствительность, тем ниже порог (0..1)."""
    value = max(0.0, min(100.0, float(sensitivity)))
    return round(0.78 - 0.006 * value, 3)


def model_path():
    return resource_path(*MODEL_RELATIVE)


def available():
    try:
        import onnxruntime  # noqa: F401
        return model_path().is_file()
    except Exception:
        return False


@lru_cache(maxsize=1)
def _session():
    try:
        import onnxruntime as ort
    except Exception as error:
        raise RuntimeError(
            "Для поиска смеха нужен onnxruntime. "
            "Установите зависимости из requirements.txt."
        ) from error

    path = model_path()
    if not path.is_file():
        raise RuntimeError(
            "Не найдена модель распознавания смеха: " + str(path)
        )

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    return ort.InferenceSession(
        str(path),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )


def _laugh_scores(samples, input_name):
    session = _session()
    result = session.run(
        [session.get_outputs()[0].name],
        {input_name: samples.reshape(-1).astype(np.float32)},
    )
    scores = result[0]
    if scores.ndim == 1:
        scores = scores.reshape(1, -1)
    if scores.shape[1] <= max(LAUGH_CLASS_IDS):
        raise RuntimeError("Модель смеха вернула неожиданный формат.")
    return np.max(scores[:, LAUGH_CLASS_IDS], axis=1)


def detect_laughter(
    samples,
    sensitivity=DEFAULT_SENSITIVITY,
    min_hits=MIN_HITS,
):
    """Вернуть события смеха по float32-моно 16 кГц.

    samples: numpy float32 в диапазоне примерно [-1, 1] или int16.
    Возвращает список словарей вида
    {"type": "laughter", "time": 12.3, "duration": 1.4, "score": 0.62}.
    """
    data = np.asarray(samples)
    if data.ndim > 1:
        data = data.reshape(-1)
    if data.size == 0:
        return []
    if np.issubdtype(data.dtype, np.integer):
        data = data.astype(np.float32) / 32768.0
    else:
        data = data.astype(np.float32, copy=False)

    input_name = _session().get_inputs()[0].name

    if data.size < WINDOW_SAMPLES:
        data = np.pad(data, (0, WINDOW_SAMPLES - data.size))
    duration = data.size / SAMPLE_RATE
    threshold = threshold_for(sensitivity)
    hits = []
    with _LOCK:
        for start in range(0, data.size - WINDOW_SAMPLES + 1, 4000):
            chunk = data[start:start + WINDOW_SAMPLES]
            frame_scores = _laugh_scores(chunk, input_name)
            score = float(np.max(frame_scores))
            if score < threshold:
                continue
            hits.append({
                "time": round(
                    start / SAMPLE_RATE
                    + WINDOW_SAMPLES / 2 / SAMPLE_RATE,
                    2,
                ),
                "score": score,
            })
    hits.sort(key=lambda item: item["time"])

    events = []
    group = []
    for hit in hits:
        if group and hit["time"] - group[-1]["time"] > 0.8:
            events.extend(_close_group(group, duration, threshold, min_hits))
            group = []
        group.append(hit)
    if group:
        events.extend(_close_group(group, duration, threshold, min_hits))
    return events


def _close_group(group, duration, threshold, min_hits):
    if len(group) < max(1, int(min_hits)):
        return []
    first = max(0.0, group[0]["time"] - 0.35)
    last = min(duration, group[-1]["time"] + 0.35)
    if last - first < 0.5:
        return []
    peak = max(item["score"] for item in group)
    mean = sum(item["score"] for item in group) / len(group)
    return [{
        "type": "laughter",
        "time": round(first, 2),
        "duration": round(last - first, 2),
        "score": round(peak, 3),
        "mean": round(mean, 3),
        "detector": "yamnet",
    }]


def summary_text(events_data, limit=8):
    """Человекочитаемая строка для логов/отладки."""
    if not isinstance(events_data, dict):
        return ""
    events = [
        item for item in events_data.get("events", [])
        if item.get("type") == "laughter"
    ]
    events = events[:limit]
    return "; ".join(
        f'{item.get("time", 0):.2f}+{item.get("duration", 0):.2f}'
        f' ({item.get("score", 0):.2f})'
        for item in events
    )
