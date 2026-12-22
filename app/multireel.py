from pathlib import Path
import json
import re
import time

from PySide6.QtCore import (
    Qt,
    QThread,
    Signal,
)
import requests

import multireel_core as core


class Interrupted(Exception):
    pass


def strip_fences(text):
    text = str(text).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def decode_order(text, count):
    data = json.loads(strip_fences(text))
    if not isinstance(data, dict):
        raise ValueError("Ожидался объект JSON.")
    raw = data.get("order")
    if not isinstance(raw, list):
        raise ValueError("В ответе нет списка order.")
    indices = []
    for item in raw:
        value = str(item).strip()
        if re.fullmatch(r"\[?\d+\]?", value):
            index = int(value.strip("[]")) - 1
            if 0 <= index < count and index not in indices:
                indices.append(index)
    if not indices:
        raise ValueError("Модель не выбрала ни одного кандидата.")
    return indices


class MultiReelWorker(QThread):
    progress = Signal(int)
    status = Signal(str)
    completed = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        paths,
        base,
        key,
        model,
        style_name,
        style_description,
        instructions,
        minutes,
        use_transcript,
        use_events,
        whisper_model,
        language,
        device,
        events_fps,
        humor,
    ):
        super().__init__()
        self.paths = [str(Path(p).resolve()) for p in paths]
        self.base = base
        self.key = key
        self.model = model
        self.style_name = style_name
        self.style_description = style_description
        self.instructions = instructions
        self.minutes = minutes
        self.use_transcript = use_transcript
        self.use_events = use_events
        self.whisper_model = whisper_model
        self.language = language
        self.device = device
        self.events_fps = events_fps
        self.humor = humor
        self.prompt_path = (
            Path(__file__).resolve().parent.parent
            / "prompts"
            / "multireel.txt"
        )

    def check_cancel(self):
        if self.isInterruptionRequested():
            raise Interrupted()

    def run_child(self, worker, label):
        holder = {}
        worker.completed.connect(
            lambda data: holder.__setitem__("result", data),
            Qt.DirectConnection,
        )
        worker.failed.connect(
            lambda message: holder.__setitem__("error", message),
            Qt.DirectConnection,
        )
        worker.status.connect(
            lambda message: self.status.emit(f"{label}: {message}"),
            Qt.DirectConnection,
        )
        worker.run()
        self.check_cancel()
        if holder.get("error"):
            raise RuntimeError(str(holder["error"]))
        if "result" not in holder:
            raise RuntimeError(f"{label}: анализ не вернул результат.")
        return holder["result"]

    def chat(self, messages):
        url = self.base.rstrip("/") + "/chat/completions"
        headers = {
            "Content-Type": "application/json",
        }
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        for attempt in range(2):
            try:
                response = requests.post(
                    url,
                    headers=headers,
                    json={
                        "model": self.model,
                        "messages": messages,
                    },
                    timeout=(15, 300),
                )
                break
            except requests.ConnectionError as error:
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise RuntimeError(
                    "Не удалось подключиться к API.\n" + str(error)
                ) from error
            except requests.Timeout as error:
                raise RuntimeError(
                    "API не ответил вовремя (5 минут).\n"
                    "Попробуйте уменьшить число файлов за раз."
                ) from error
            except requests.RequestException as error:
                raise RuntimeError(str(error)) from error
        status = response.status_code
        if status != 200:
            detail = response.text[:1600]
            if status == 401:
                message = "Неверный API-ключ."
            elif status == 402:
                message = "Недостаточно средств на API-счёте."
            elif status == 403:
                message = "Доступ к API запрещён."
            elif status == 404:
                message = "Модель или адрес API не найдены."
            elif status == 429:
                message = "Слишком много запросов к API."
            elif status >= 500:
                message = "Ошибка на стороне API."
            else:
                message = "API вернул ошибку."
            raise RuntimeError(
                f"{message}\nHTTP {status}\n{detail}"
            )
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise RuntimeError(
                "API вернул неожиданный формат ответа."
            ) from error
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    parts.append(str(part.get("text", "")))
                else:
                    parts.append(str(part))
            content = "".join(parts)
        return str(content)

    def make_sources_user(self, label, body):
        minutes = self.minutes
        if minutes:
            target = (
                f"СТРОГИЙ ЛИМИТ: {minutes * 60} секунд. "
                "НЕ ПРЕВЫШАТЬ."
            )
        else:
            target = (
                "Определи оптимальную продолжительность самостоятельно."
            )
        return (
            "ПАРАМЕТРЫ ПРОЕКТА\n"
            f"Режим: {label}\n"
            f"Стиль: {self.style_name}\n"
            f"{self.style_description}\n"
            f"{target}\n\n"
            "ПОЖЕЛАНИЯ ПОЛЬЗОВАТЕЛЯ:\n"
            f"{self.instructions or 'Нет дополнительных пожеланий.'}\n\n"
            + body
        )

    def run(self):
        try:
            if not self.use_transcript and not self.use_events:
                raise ValueError(
                    "Выберите хотя бы один источник анализа."
                )
            missing = [
                path for path in self.paths
                if not Path(path).is_file()
            ]
            if missing:
                raise ValueError(
                    "Не найдены файлы:\n" + "\n".join(missing[:5])
                )
            if not self.paths:
                raise ValueError("В медиатеке нет видео.")
            prompt_text = self.prompt_path.read_text(
                encoding="utf-8-sig"
            )
            if not prompt_text.strip():
                raise ValueError("Системный промпт пуст.")

            from analysis_panel import TranscriptionWorker
            from events_panel import EventWorker
            import studio_engine as studio

            entries = []
            durations = []
            warnings = []
            total = len(self.paths)

            for index, path in enumerate(self.paths):
                self.check_cancel()
                name = Path(path).name
                self.status.emit(
                    f"Подготовка {index + 1}/{total}: {name}"
                )
                transcript_data = None
                events_data = None
                duration = 0.0
                if self.use_transcript:
                    worker = TranscriptionWorker(
                        path,
                        self.whisper_model,
                        self.language,
                        self.device,
                    )
                    transcript_data = self.run_child(
                        worker,
                        f"Расшифровка {name}",
                    )
                    duration = max(
                        duration,
                        float(transcript_data.get("duration", 0)),
                    )
                if self.use_events:
                    try:
                        worker = EventWorker(
                            path,
                            self.events_fps,
                            0,
                        )
                        events_data = self.run_child(
                            worker,
                            f"События {name}",
                        )
                        duration = max(
                            duration,
                            float(events_data.get("duration", 0)),
                        )
                    except Interrupted:
                        raise
                    except Exception as error:
                        warnings.append(
                            f"{name}: события пропущены ({error})"
                        )
                if duration <= 0:
                    raise ValueError(
                        f"Не удалось определить длительность: {name}"
                    )
                transcript_text = (
                    studio.prepare_speech(transcript_data)
                    if transcript_data
                    else ""
                )
                events_text = (
                    core.prepare_events(events_data)
                    if events_data
                    else ""
                )
                if not transcript_text and not events_text:
                    raise ValueError(
                        f"Нет данных анализа для {name}."
                    )
                entries.append({
                    "id": f"VIDEO_{index + 1:02d}",
                    "path": path,
                    "name": name,
                    "duration": duration,
                    "transcript": transcript_text,
                    "events": events_text,
                    "transcript_data": transcript_data,
                    "events_data": events_data,
                })
                durations.append(duration)
                self.progress.emit(
                    int((index + 1) / total * 55)
                )

            sources = core.make_sources(self.paths, durations)
            by_id = {entry["id"]: entry for entry in entries}
            chunks = core.build_material_chunks(entries)
            if not chunks:
                raise ValueError("Не удалось подготовить материал.")

            self.status.emit(
                f"Проход 1: поиск кандидатов "
                f"({len(chunks)} блок(ов))..."
            )
            all_groups = []
            last_error = ""
            for chunk_index, chunk in enumerate(chunks, 1):
                self.check_cancel()
                body = (
                    "ЗАДАЧА ПРОХОДА 1\n"
                    "Найди кандидатов на смешные моменты во всех "
                    "источниках этого блока. Для каждого фрагмента "
                    "обязательно укажи source (id VIDEO_XX). Время — "
                    "локальное время этого файла.\n\n"
                    "МАТЕРИАЛ\n"
                    "ИСТОЧНИКИ В БЛОКЕ: "
                    + ", ".join(chunk["sources"])
                    + "\n\n"
                    + chunk["text"]
                )
                user = self.make_sources_user(
                    "ПРОХОД 1 — поиск кандидатов",
                    body,
                )
                messages = [
                    {"role": "system", "content": prompt_text},
                    {"role": "user", "content": user},
                ]
                self.status.emit(
                    f"Проход 1: блок {chunk_index}/{len(chunks)}..."
                )
                try:
                    answer = self.chat(messages)
                    try:
                        groups = core.decode_groups(
                            answer,
                            sources,
                            default_source=(
                                chunk["sources"][0]
                                if len(chunk["sources"]) == 1
                                else None
                            ),
                            max_groups=80,
                        )
                    except ValueError:
                        answer = self.chat(messages + [
                            {"role": "assistant", "content": answer},
                            {
                                "role": "user",
                                "content": (
                                    "Ответ не прошёл проверку JSON. "
                                    "Верни только корректный JSON по "
                                    "схеме, без Markdown и пояснений."
                                ),
                            },
                        ])
                        groups = core.decode_groups(
                            answer,
                            sources,
                            default_source=(
                                chunk["sources"][0]
                                if len(chunk["sources"]) == 1
                                else None
                            ),
                            max_groups=80,
                        )
                    all_groups.extend(groups)
                except Exception as error:
                    last_error = str(error)
                    warnings.append(
                        f"Блок {chunk_index} пропущен: {error}"
                    )
                self.progress.emit(
                    55 + int(chunk_index / len(chunks) * 25)
                )

            groups = core.dedupe_groups(all_groups)
            if not groups:
                raise ValueError(
                    "Модель не нашла подходящих моментов.\n"
                    "Попробуйте изменить пожелания или стиль.\n"
                    + (("\n" + last_error) if last_error else "")
                )
            groups.sort(
                key=lambda group: (
                    -group["score"],
                    group["duration"],
                )
            )
            if len(groups) > 120:
                groups = groups[:120]

            self.status.emit(
                "Проход 2: выбор лучших моментов и порядка..."
            )
            cards = core.build_cards(groups, by_id)
            manifest_lines = [
                f"{item['id']} = {item['name']} "
                f"({core.stamp(item['duration'])})"
                for item in sources
            ]
            body = (
                "ЗАДАЧА ПРОХОДА 2\n"
                "Выбери из карточек лучшие моменты и расположи их "
                "в порядке показа. Не обязательно брать все карточки. "
                "Думай о начале, развитии, callback-ах между файлами "
                "и сильном финале. Соблюдай лимит времени.\n\n"
                "ФАЙЛЫ ПРОЕКТА:\n"
                + "\n".join(manifest_lines)
                + "\n\nКАРТОЧКИ КАНДИДАТОВ:\n"
                + cards
            )
            user2 = self.make_sources_user(
                "ПРОХОД 2 — финальный отбор и порядок",
                body,
            )
            messages2 = [
                {"role": "system", "content": prompt_text},
                {"role": "user", "content": user2},
            ]
            budget = max(1, self.minutes * 60 - 1) if self.minutes else 0
            selected = []
            try:
                order_answer = self.chat(messages2)
                indices = decode_order(order_answer, len(groups))
                selected = core.select_ordered(
                    groups,
                    indices,
                    budget,
                    self.humor,
                )
                if not selected:
                    raise ValueError("Выбранные карточки не подошли.")
            except Exception as error:
                warnings.append(
                    f"Проход 2 не сработал, выбран локальный порядок: {error}"
                )
                selected = core.choose_groups(
                    groups,
                    budget,
                    self.humor,
                )
            if not selected:
                raise ValueError(
                    "Нет подходящих законченных сцен в пределах лимита.\n"
                    "Попробуйте изменить пожелания или длительность."
                )

            plan_limit = (
                self.minutes * 60 if self.minutes else 0
            )
            plan, plan_total = core.build_plan(
                selected,
                plan_limit,
                sources,
                self.humor,
            )
            if plan_limit and plan_total > plan_limit + 0.05:
                raise ValueError("Нарушен лимит длительности.")
            self.progress.emit(100)
            self.completed.emit({
                "plan": plan,
                "total": plan_total,
                "candidate_count": len(groups),
                "selected": len(selected),
                "sources": sources,
                "chunks": len(chunks),
                "warnings": warnings,
                "paths": self.paths,
            })
        except Interrupted:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(str(error))
