# -*- coding: utf-8 -*-
"""llm.py — шахматный соперник через OpenAI-совместимый API (Strata).

Мы не считаем позицию сами: просим языковую модель сыграть ход по FEN и доверяем
окну проверить ответ. Всё общение — обычный HTTP поверх стандартной библиотеки,
никаких внешних пакетов и файлов.

Как это работает:
  * ``list_models`` спрашивает ``GET <base>/models`` — сервер сам называет модель,
    которая у него стоит (имя в окне никто не печатает руками);
  * ``request_move`` шлёт ``POST <base>/chat/completions`` с позицией FEN, списком
    легальных ходов и просьбой ответить ровно одним ходом — без лишних слов;
  * ответ проверяется правилами (``rules.Position.resolve`` принимает и UCI,
    и SAN): ход, которого нет среди легальных, соперником не становится;
  * время хода модели не ограничено ничем: ``request_move`` ждёт ответа столько,
    сколько сервер думает, и возвращает, сколько секунд ушло на обдумывание.

Клиент вызывается из фонового потока окна (gui.py), поэтому здесь только
блокирующие запросы и понятные ошибки: окно ловит ModelError и показывает её
человеческими словами, а не виснет.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

import rules

#: локальный сервер Strata: OpenAI-совместимый вход по умолчанию
DEFAULT_BASE_URL = "http://127.0.0.1:47831/v1"
#: API-ключ можно задать переменной окружения CHESS_API_KEY.
DEFAULT_API_KEY = os.environ.get("CHESS_API_KEY", "").strip()
#: сколько секунд ждать список моделей (сами ходы модели не ждутся никогда)
MODELS_TIMEOUT_SECONDS = 20.0

#: UCI-ход внутри любого ответа модели: e2e4 или превращение e7e8q
MOVE_RE = re.compile(r"\b([a-h][1-8][a-h][1-8][qrbn]?)\b", re.IGNORECASE)

SYSTEM_PROMPT = ("Ты играешь обычные шахматы и делаешь только легальные ходы. "
                 "Отвечаешь ровно одним ходом, без единого лишнего слова.")


class ModelError(RuntimeError):
    """Сервер недоступен, ответил непонятно или предложил невозможный ход."""


def normalize_base(url: str | None) -> str:
    """Базовый адрес API без пробелов и хвостовых косых черт ('' — адрес по умолчанию)."""
    text = (url or "").strip().strip("/")
    return text or DEFAULT_BASE_URL


def _headers(api_key: str) -> dict[str, str]:
    # Некоторые OpenAI-совместимые шлюзы (включая anymodel.org за Cloudflare)
    # блокируют стандартный Python-User-Agent. Явно представляемся обычным HTTP-клиентом.
    head = {"Accept": "application/json", "User-Agent": "chess-py/1.0"}
    if api_key:
        head["Authorization"] = "Bearer " + api_key
    return head


def _exchange(url: str, api_key: str | None, payload: dict | None,
              timeout: float | None) -> dict:
    """Один обмен с сервером; payload=None — GET, иначе POST с JSON.

    Ключ: None — ключ по умолчанию (тот, что выдаёт Strata), пустая строка —
    без авторизации. timeout=None означает «ждать сколько потребуется»: ход
    модели ничем не ограничен, сервер может думать минуты.
    """
    key = DEFAULT_API_KEY.strip() if api_key is None else api_key.strip()
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    head = _headers(key)
    if data is not None:
        head["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=head)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            body = answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except OSError:
            pass
        raise ModelError("сервер ответил ошибкой %d на %s%s"
                         % (exc.code, url, (": " + detail.strip()) if detail.strip() else "")) from exc
    except urllib.error.URLError as exc:
        raise ModelError("сервер %s не отвечает: %s" % (url, exc.reason)) from exc
    except OSError as exc:
        raise ModelError("связь с %s оборвалась: %s" % (url, exc)) from exc
    try:
        parsed = json.loads(body)
    except ValueError as exc:
        raise ModelError("сервер прислал не JSON: " + body[:120]) from exc
    if not isinstance(parsed, dict):
        raise ModelError("сервер прислал неожиданный ответ")
    return parsed


def list_models(base_url: str | None = None, api_key: str | None = None,
                timeout: float | None = MODELS_TIMEOUT_SECONDS) -> list[str]:
    """Имена моделей, которые сервер называет сам (GET <base>/models)."""
    url = normalize_base(base_url) + "/models"
    parsed = _exchange(url, api_key, None, timeout)
    data = parsed.get("data")
    if not isinstance(data, list):
        raise ModelError("в ответе /models нет списка data")
    names = [str(item.get("id", "")).strip() for item in data if isinstance(item, dict)]
    names = [name for name in names if name]
    if not names:
        raise ModelError("сервер не назвал ни одной модели")
    return names


def pick_model(models: list[str], requested: str = "") -> str:
    """Выбрать сохранённую модель, включая provider/model без префикса.

    Некоторые шлюзы в настройках хранят ``gpt-6.1-sol``, а в ``/models``
    возвращают ``cx/gpt-6.1-sol``. Если такое короткое имя однозначно, сохраняем
    полный идентификатор сервера — именно его нужно отправлять в API.
    """
    if not models:
        return ""
    requested = (requested or "").strip()
    if requested in models:
        return requested
    matches = [name for name in models if name.rsplit("/", 1)[-1] == requested]
    return matches[0] if len(matches) == 1 else models[0]


def legal_moves_text(position: rules.Position, limit: int = 240) -> str:
    """Легальные ходы позиции списком в форме e2e4 (превращение — e7e8q)."""
    return ", ".join(move.uci() for move in position.legal_moves()[:limit])


def move_prompt(position: rules.Position, history: list[str] | tuple[str, ...] = ()) -> str:
    """Запрос модели: FEN, полная история SAN и список легальных ходов."""
    side = "белых" if position.white_to_move else "чёрных"
    moves = " ".join(str(item) for item in history) or "(партия только началась)"
    return ("Позиция (FEN): %s\nХод %s.\nПолная история ходов этой партии (SAN): %s\n"
            "Легальные ходы этой позиции: %s\n"
            "Сделай один ход из списка. Ответь ровно одним ходом в форме e2e4 "
            "(превращение — e7e8q), без слов, знаков препинания и пояснений."
            % (position.fen(), side, moves, legal_moves_text(position)))


def answer_text(parsed: dict) -> str:
    """Текст ответа chat/completions ('' — структуры нет)."""
    choices = parsed.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict):
            return str(message.get("content", "") or "")
        return str(choices[0].get("text", "") or "")
    return ""


def strip_decoration(text: str) -> str:
    """Убираем то, чем модели любят оборачивать ответ: ``кавычки`` и блоки кода."""
    return text.replace("`", "").replace("*", "").strip()


def parse_move_reply(text: str, position: rules.Position) -> rules.Move:
    """Найти в ответе модели ход, легальный в этой позиции.

    Сначала пробуем весь ответ как ход (модель послушалась и молчит, кроме хода;
    SAN тоже принимается), потом ищем UCI-последовательности по тексту.
    """
    cleaned = strip_decoration(text)
    try:
        return position.resolve(cleaned)
    except ValueError:
        pass
    for candidate in MOVE_RE.findall(cleaned):
        try:
            return position.resolve(candidate.lower())
        except ValueError:
            continue
    raise ModelError("в ответе модели нет легального хода: " + cleaned[:80])


def request_move(position: rules.Position, model: str, *,
                 history: list[str] | tuple[str, ...] = (),
                 base_url: str | None = None, api_key: str | None = None,
                 timeout: float | None = None,
                 temperature: float = 0.0) -> tuple[rules.Move, float, str]:
    """Сыграть ход моделью: вернёт (ход, секунды обдумывания, сырой ответ).

    timeout=None (по умолчанию) — ограничения времени нет вовсе: модель может
    думать сколько хочет, окно в это время живёт своим чередом.
    """
    if not model:
        raise ModelError("имя модели неизвестно — сервер ещё не назвал её через /models")
    url = normalize_base(base_url) + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": move_prompt(position, history)},
        ],
        "temperature": temperature,
        "stream": False,
    }
    start = time.monotonic()
    parsed = _exchange(url, api_key, payload, timeout)
    seconds = time.monotonic() - start
    text = answer_text(parsed)
    if not text.strip():
        raise ModelError("модель ответила пустотой")
    move = parse_move_reply(text, position)
    return move, seconds, text


def engine_name(model: str) -> str:
    """Как подписать модель в окне: короткое имя пути, если сервер отдал длинный."""
    return (model or "").rsplit("/", 1)[-1]
