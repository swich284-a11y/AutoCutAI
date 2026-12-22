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
from json_tools import extract_json
from net_client import RequestCancelled, chat_completion
from paths import resource_path
import scene_polish


class Interrupted(Exception):
    pass


def strip_fences(text):
    text = str(text).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def decode_order(text, count):
    data = extract_json(text)
    raw = data.get("order") if isinstance(data, dict) else data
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
        use_laughter=True,
        laughter_sensitivity=55,
        strict_laughter=False,
        vlog_mode=False,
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
        self.use_laughter = bool(use_laughter)
        self.laughter_sensitivity = int(laughter_sensitivity)
        self.strict_laughter = bool(strict_laughter)
        self.vlog_mode = bool(vlog_mode)
        self.prompt_path = resource_path(
            "prompts",
            "vlog.txt" if self.vlog_mode else "multireel.txt",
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
        worker.start()
        while worker.isRunning():
            if self.isInterruptionRequested():
                worker.requestInterruption()
                worker.wait()
                raise Interrupted()
            worker.wait(50)
        self.check_cancel()
        worker.wait()
        if holder.get("error"):
            raise RuntimeError(str(holder["error"]))
        if "result" not in holder:
            raise RuntimeError(f"{label}: анализ не вернул результат.")
        return holder["result"]

    def chat(self, messages):
        for attempt in range(2):
            try:
                return chat_completion(
                    self.base,
                    self.key,
                    {
                        "model": self.model,
                        "messages": messages,
                    },
                    cancel=self.isInterruptionRequested,
                )
            except RequestCancelled:
                raise Interrupted()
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
        raise Interrupted()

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
                            use_laughter=(
                                self.use_laughter
                                and not self.vlog_mode
                            ),
                            laughter_sensitivity=(
                                self.laughter_sensitivity
                            ),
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
            if self.strict_laughter and not self.vlog_mode:
                if not self.use_events or not self.use_laughter:
                    raise ValueError(
                        "Строгий отбор по смеху требует включённых "
                        "событий и детектора смеха."
                    )
            for chunk_index, chunk in enumerate(chunks, 1):
                self.check_cancel()
                if self.vlog_mode:
                    discovery = (
                        "Найди лучшие содержательные сцены для "
                        "тёплого влога о поездке или событии. "
                        "Бери моменты с понятным действием, "
                        "красивыми планами и живыми эмоциями. "
                        "Для каждого фрагмента обязательно укажи "
                        "source (id VIDEO_XX). Время — локальное "
                        "время этого файла."
                    )
                else:
                    discovery = (
                        "Найди кандидатов на смешные моменты во всех "
                        "источниках этого блока. Для каждого фрагмента "
                        "обязательно укажи source (id VIDEO_XX). Время — "
                        "локальное время этого файла."
                    )
                body = (
                    "ЗАДАЧА ПРОХОДА 1\n"
                    + discovery
                    + "\n\n"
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
                    except ValueError as first_error:
                        self.check_cancel()
                        detail = str(first_error).strip()
                        if len(detail) > 1200:
                            detail = detail[:1200] + "…"
                        answer = self.chat(messages + [
                            {"role": "assistant", "content": answer},
                            {
                                "role": "user",
                                "content": (
                                    "Ответ не прошёл проверку JSON: "
                                    + detail
                                    + "\n"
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
            gated_out = 0
            if self.strict_laughter and not self.vlog_mode:
                before_count = len(groups)
                groups = [
                    group for group in groups
                    if scene_polish.has_laughter(group, by_id)
                ]
                gated_out = before_count - len(groups)
                if not groups:
                    raise ValueError(
                        "Строгий отбор по смеху не нашёл ни одной "
                        f"сцены среди {before_count} кандидатов.\n"
                        "Уменьшите порог/чувствительность, выключите "
                        "строгий фильтр или проверьте, что в клипах "
                        "есть слышимый смех."
                    )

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
                + (
                    "Выбери лучшие сцены для тёплого влога и "
                    "расположи их в порядке показа. "
                    if self.vlog_mode
                    else
                    "Выбери из карточек лучшие моменты и расположи их "
                    "в порядке показа. "
                )
                + "Не обязательно брать все карточки. "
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
                try:
                    indices = decode_order(order_answer, len(groups))
                except ValueError as first_error:
                    self.check_cancel()
                    detail = str(first_error).strip()
                    if len(detail) > 1200:
                        detail = detail[:1200] + "…"
                    order_answer = self.chat(messages2 + [
                        {"role": "assistant", "content": order_answer},
                        {
                            "role": "user",
                            "content": (
                                "Ответ не прошёл проверку: " + detail + "\n"
                                "Верни только JSON вида "
                                '{"order":["001","002"]}, без пояснений.'
                            ),
                        },
                    ])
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
            selected, polish_stats = scene_polish.polish_groups(
                selected,
                by_id,
                strict_laughter=False,
                limit=plan_limit,
                vlog=self.vlog_mode,
            )
            if not selected:
                raise ValueError(
                    "После уточнения контекста и лимита не осталось "
                    "сцен. Увеличьте лимит или выберите другие моменты."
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
                "laughter_gated": gated_out,
                "merged_groups": polish_stats.get("merged", 0),
                "trimmed_groups": polish_stats.get("trimmed", 0),
                "vlog_mode": self.vlog_mode,
            })
        except Interrupted:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(str(error))
