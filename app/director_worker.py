"""Фоновая работа AI Director: запрос, проверка плана и один ремонт JSON."""

from PySide6.QtCore import QThread, Signal

import studio_engine as studio
import scene_polish
from net_client import RequestCancelled, chat_completion


REPAIR_INSTRUCTION = (
    "Твой предыдущий ответ не прошёл проверку: {error}\n\n"
    "Верни только один корректный JSON-объект по требуемой схеме. "
    "Без Markdown, без пояснений, без текста до или после JSON. "
    "Сохрани лучшие группы, исправь ошибку и проверь, что весь JSON "
    "разбирается парсером."
)


class DirectorWorker(QThread):
    status = Signal(str)
    raw = Signal(str)
    completed = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        base,
        key,
        model,
        system_text,
        request_content,
        duration,
        limit,
        humor,
        source=None,
        events_data=None,
        strict_laughter=False,
        vlog_mode=False,
    ):
        super().__init__()
        self.base = base
        self.key = key
        self.model = model
        self.system_text = system_text
        self.request_content = request_content
        self.duration = duration
        self.limit = limit
        self.humor = humor
        self.source = source
        self.events_data = events_data
        self.strict_laughter = bool(strict_laughter)
        self.vlog_mode = bool(vlog_mode)

    def payload(self, messages):
        return {"model": self.model, "messages": messages}

    def parse(self, raw):
        budget = max(1, self.limit - 1) if self.limit else 0
        if self.vlog_mode or self.strict_laughter:
            groups = studio.decode_groups(raw, self.duration)
            if not groups:
                raise ValueError("Модель не вернула ни одной сцены.")
            for group in groups:
                for clip in group.get("clips", []):
                    clip["source"] = "VIDEO_01"
            entry = {
                "duration": float(self.duration),
                "events_data": self.events_data,
            }
            by_id = {"VIDEO_01": entry}
            if self.strict_laughter:
                groups = [
                    group for group in groups
                    if scene_polish.has_laughter(group, by_id)
                ]
                if not groups:
                    raise scene_polish.NoLaughterError(
                        "В этом материале не найдено сцен, где после шутки "
                        "слышен смех. Снизьте чувствительность или "
                        "отключите строгий отбор."
                    )
            selected = studio.choose_groups(
                groups,
                budget,
                self.humor,
            )
            if not selected:
                raise ValueError("Не нашлось сцен, подходящих под лимит.")
            polished, stats = scene_polish.polish_groups(
                selected,
                by_id,
                strict_laughter=False,
                limit=budget,
                vlog=self.vlog_mode,
            )
            if not polished:
                raise ValueError(
                    "После расширения контекста не осталось сцен под лимит."
                )
            plan, total = studio.build_plan(polished, budget)
            if budget and total > budget + 0.05:
                raise ValueError("Нарушен лимит длительности.")
            found = len(groups)
            selected_count = len(polished)
        else:
            plan, total, found, selected_count = studio.process_result(
                raw,
                self.duration,
                budget,
                self.humor,
            )
        if self.limit:
            plan = plan.replace(
                f"Лимит в секундах: {budget}",
                f"Лимит в секундах: {self.limit}",
                1,
            )
        return {
            "plan": plan,
            "total": total,
            "found": found,
            "selected": selected_count,
        }

    def run(self):
        messages = [
            {"role": "system", "content": self.system_text},
            {"role": "user", "content": self.request_content},
        ]
        try:
            self.status.emit("Режиссёр анализирует материал...")
            raw = chat_completion(
                self.base,
                self.key,
                self.payload(messages),
                cancel=self.isInterruptionRequested,
            )
            self.raw.emit(raw)

            try:
                result = self.parse(raw)
            except scene_polish.NoLaughterError as error:
                # Это не ошибка формата JSON: ещё один запрос не создаст
                # смех в материале. Не тратим токены на бесполезный ремонт.
                self.failed.emit(str(error))
                return
            except Exception as first_error:
                if self.isInterruptionRequested():
                    raise RequestCancelled()
                self.status.emit(
                    "Ответ не прошёл проверку. Прошу модель исправить JSON..."
                )
                detail = str(first_error).strip()
                if len(detail) > 1400:
                    detail = detail[:1400] + "…"
                repair = REPAIR_INSTRUCTION.format(error=detail)
                messages = messages + [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": repair},
                ]
                raw = chat_completion(
                    self.base,
                    self.key,
                    self.payload(messages),
                    cancel=self.isInterruptionRequested,
                )
                self.raw.emit(raw)
                result = self.parse(raw)

            self.completed.emit(result)
        except RequestCancelled:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(str(error))
