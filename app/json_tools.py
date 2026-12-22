"""Извлечение JSON из ответов моделей, которые любят обёртки и прозу."""

import json
import re


def strip_fences(text):
    value = str(text or "").strip().lstrip("\ufeff").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", value, count=1)
        value = re.sub(r"\s*```\s*$", "", value, count=1)
    return value.strip()


def extract_json(text):
    """Вернуть первый разбираемый JSON-объект/массив из текста.

    Сначала пробуем ответ целиком, затем убираем Markdown-ограждения,
    затем ищем сбалансированный JSON, даже если модель добавила прозу
    до или после него. Если JSON не найден — ValueError.
    """
    raw = str(text or "").strip().lstrip("\ufeff").strip()
    if not raw:
        raise ValueError("Модель вернула пустой ответ.")

    candidates = []
    stripped = strip_fences(raw)
    if stripped and stripped != raw:
        candidates.append(stripped)
    candidates.append(raw)

    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, (dict, list)):
            return value

    decoder = json.JSONDecoder()
    for candidate in candidates:
        for opening in ("{", "["):
            position = 0
            while True:
                start = candidate.find(opening, position)
                if start < 0:
                    break
                try:
                    value, _ = decoder.raw_decode(candidate[start:])
                except json.JSONDecodeError:
                    position = start + 1
                    continue
                if isinstance(value, (dict, list)):
                    return value
                position = start + 1

    raise ValueError(
        "Модель вернула некорректный JSON.\n"
        "Попробуйте повторить запрос или выбрать другую модель."
    )


def extract_json_object(text):
    data = extract_json(text)
    if not isinstance(data, dict):
        raise ValueError("Ожидался объект JSON.")
    return data
