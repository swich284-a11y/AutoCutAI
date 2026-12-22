"""Фоновая работа AI Director: запрос, проверка плана и один ремонт JSON."""

from PySide6.QtCore import QThread, Signal

import studio_engine as studio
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

    def payload(self, messages):
        return {"model": self.model, "messages": messages}

    def parse(self, raw):
        budget = max(1, self.limit - 1) if self.limit else 0
        plan, total, found, selected = studio.process_result(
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
            "selected": selected,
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
