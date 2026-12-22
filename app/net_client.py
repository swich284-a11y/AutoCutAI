"""HTTP-запросы к OpenAI-совместимому API с отменой ожидания.

Сетевой вызов выполняется в фоновом daemon-потоке, а QThread-владелец
опрашивает результат и может бросить ожидание по кнопке «Остановить».
Сам TCP-запрос при этом не убивается (у requests нет такого API), но
интерфейс освобождается сразу; daemon-поток завершится сам.
"""

import threading

import requests


REQUEST_TIMEOUT = (15, 300)


class RequestCancelled(Exception):
    pass


def _wait_abortable(call, cancel=None, poll=0.05):
    if cancel is not None and cancel():
        raise RequestCancelled()

    holder = {}
    finished = threading.Event()

    def target():
        try:
            holder["result"] = call()
        except BaseException as error:  # noqa: BLE001 - переносим в поток QThread
            holder["error"] = error
        finally:
            finished.set()

    thread = threading.Thread(
        target=target,
        daemon=True,
        name="AutoCutHTTP",
    )
    thread.start()

    while not finished.wait(poll):
        if cancel is not None and cancel():
            raise RequestCancelled()

    if "error" in holder:
        raise holder["error"]
    return holder.get("result")


def _check_status(response):
    code = response.status_code
    if 200 <= code < 300:
        return

    messages = {
        400: "API отклонил запрос (проверьте модель и параметры).",
        401: "Неверный API-ключ или отсутствует авторизация.",
        402: "Недостаточно средств на балансе API.",
        403: "Провайдер запретил доступ.",
        404: "Метод или модель API не найдены. Проверьте Base URL.",
        429: "Превышен лимит запросов к API.",
    }
    message = messages.get(
        code,
        "Ошибка на стороне API." if code >= 500 else "API вернул ошибку.",
    )
    detail = ""
    try:
        detail = response.text[:1600].strip()
    except Exception:
        pass
    text = f"{message}\nHTTP {code}"
    if detail:
        text += f"\n{detail}"
    raise RuntimeError(text)


def chat_completion(base, key, payload, cancel=None, timeout=REQUEST_TIMEOUT):
    url = base.rstrip("/") + "/chat/completions"
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key

    response = _wait_abortable(
        lambda: requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=timeout,
            allow_redirects=False,
        ),
        cancel=cancel,
    )
    _check_status(response)

    try:
        data = response.json()
    except ValueError as error:
        raise RuntimeError("API вернул не JSON.") from error

    try:
        message = data["choices"][0]["message"]
        content = message["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("API вернул неожиданный формат ответа.") from error

    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text", "")
                if text:
                    parts.append(str(text))
            elif part:
                parts.append(str(part))
        content = "".join(parts)
    if content is None:
        raise RuntimeError("Модель не вернула текстовое сообщение.")
    return str(content)


def list_models(base, key, cancel=None, timeout=(10, 30)):
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key

    candidates = [base]
    if not base.endswith("/v1"):
        candidates.insert(0, base + "/v1")

    for index, candidate in enumerate(candidates):
        response = _wait_abortable(
            lambda url=candidate: requests.get(
                url.rstrip("/") + "/models",
                headers=headers,
                timeout=timeout,
                allow_redirects=False,
            ),
            cancel=cancel,
        )
        if response.status_code == 404 and index + 1 < len(candidates):
            continue
        _check_status(response)

        try:
            data = response.json()
        except ValueError as error:
            raise RuntimeError("API вернул не JSON.") from error
        if not isinstance(data, dict):
            raise RuntimeError("Неизвестный формат списка моделей.")

        models = sorted({
            item["id"]
            for item in data.get("data", [])
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        })
        if not models:
            raise RuntimeError(
                "API не вернул список моделей. "
                "Попробуйте указать модель вручную."
            )
        return {"base": candidate, "models": models}

    raise RuntimeError("API не вернул список моделей.")
