# -*- coding: utf-8 -*-
"""проверка-модели.py — игра с языковой моделью через OpenAI-совместимый API

Окно играет моделью (модуль llm): адрес сервера задаётся в панели, по умолчанию
это http://127.0.0.1:47831/v1; имя модель называет сама через GET <адрес>/models,
руками его вводить не нужно. Ход запрашивается по FEN с ответом «ровно один ход»,
времени на обдумывание не отводится вовсе, а сколько модель думала — видно
в списке ходов. Режимы: «человек–модель», «модель–модель», «Stockfish–модель»;
в первом и третьем цвет модели выбирается рядом «модель играет …».

Живой сервер не нужен: функции llm подменяются подставным сервером, который
думает с задержкой и отвечает заранее заготовленными ходами.

Что проверяется:
  * настройки по умолчанию: адрес http://127.0.0.1:47831/v1 и ключ sk-strata-…;
  * запрос модели содержит FEN позиции, а ответ «вот ваш ход: e7e5.» превращается
    в ход без лишних слов; нелепый ответ — ошибка, а не ход;
  * поле адреса в панели держит сохранённый URL, Enter применяет его и снова
    спрашивает /models;
  * имя модели приходит с сервера само (в панели появляется после ответа);
  * «человек–модель»: человек ходит, модель отвечает, в списке ходов у хода
    модели стоит её время обдумывания, у хода человека — нет;
  * хода модели ждут без ограничения времени: долгий ответ не прерывается;
  * отмена (ход назад) выбрасывает поздний ответ модели;
  * отказ сервера показан словами и не зацикливает запросы: два запроса подряд,
    затем пауза в минуту и новый круг — до тех пор, пока ход не отменят;
  * «Stockfish–модель» с выбором цвета: модель играет чёрными, а по кнопке
    «Ход движка» в позиции чёрных ходит модель, не Stockfish;
  * смена цвета рядом «модель играет белыми»: модель берёт белых, фигуру белых
    человеку выбрать нельзя;
  * «модель–модель»: модель играет обе стороны подряд;
  * отмена хода в «человек–модель» снимает пару полуходов.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-модели.py
"""

from __future__ import annotations

import inspect  # noqa: E402
import os  # noqa: E402
import pathlib  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402
import gui  # noqa: E402
import llm  # noqa: E402
import rules  # noqa: E402


class FakeServer:
    """Подставной OpenAI-совместимый сервер: список моделей и ходы по очереди."""

    def __init__(self, moves=(), models=("strata-shah-1.0",), delay: float = 0.0) -> None:
        self.moves = list(moves)
        self.index = 0
        self.models = list(models)
        self.delay = delay
        self.error = ""
        self.errors_left = 0
        self.list_calls = 0
        self.move_calls = 0            # сколько раз окно просило ход
        self.last_payload_fen = ""
        self.last_history = ()
        self.last_base = ""
        self.lock = threading.Lock()

    def list_models(self, base_url=None, api_key=None, timeout=None):
        self.list_calls += 1
        return list(self.models)

    def request_move(self, position, model, *, history=(), base_url=None, api_key=None,
                     timeout=None, temperature=0.0):
        self.move_calls += 1
        self.last_history = tuple(history)
        self.last_base = base_url or ""
        if self.errors_left:
            self.errors_left -= 1
            raise llm.ModelError("временная ошибка")
        if self.error:
            raise llm.ModelError(self.error)
        if self.delay:
            time.sleep(self.delay)
        with self.lock:
            san = self.moves[self.index] if self.index < len(self.moves) else self.moves[-1]
            self.index += 1
        start = time.monotonic()
        move = position.resolve(san)
        return move, max(0.05, 0.31 + (time.monotonic() - start)), san


def check(condition: bool, title: str, failures: list, note: str = "") -> None:
    print("  %-4s %-52s %s" % ("ok" if condition else "FAIL", title,
                               ("| " + note) if note else ""))
    if not condition:
        failures.append(title)


#: короткие сценарии проверки → кто ведёт белые/чёрные
SCENARIOS = {
    "both": ("human", "human"),
    "white": ("human", "engine"),
    "engine": ("engine", "engine"),
    "human_model": ("human", "model"),
    "engine_model": ("engine", "model"),
    "model_model": ("model", "model"),
}


def fresh_app(scenario: str, server: FakeServer,
              models=("strata-shah-1.0",)) -> gui.App:
    settings = dict(gui.DEFAULT_SETTINGS)
    white, black = SCENARIOS.get(scenario, ("human", "engine"))
    settings.update(cell=72, role_white=white, role_black=black,
                    movetime_ms=250, threads=1, hash_mb=64,
                    fullscreen_board=False, sounds=False, marks=False, arrows=False,
                    stockfish_path="", fairy_path="", llm_model="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка-модели.json"
    server.models = list(models)
    llm.list_models = server.list_models
    llm.request_move = server.request_move
    app = gui.App(settings)
    wait(lambda: bool(app.llm_model), 2.0)      # сервер назвал модель при запуске
    return app


def wait(predicate, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def ticks(app: gui.App, seconds: float) -> None:
    """Прокрутить окно столько-то секунд, как оно работает на самом деле."""
    end = pygame.time.get_ticks() + int(seconds * 1000)
    while pygame.time.get_ticks() < end:
        pygame.event.pump()
        app.update()
        pygame.time.wait(20)


def human_move(app: gui.App, san: str) -> None:
    app.apply_move(app.live().parse_san(san))
    ticks(app, 0.3)          # дать доиграть анимации: машина ходит после неё


def main() -> int:
    failures: list[str] = []
    pygame.init()

    # --- модуль llm: адрес по умолчанию, запрос с FEN, ответ без лишних слов --
    check(gui.DEFAULT_SETTINGS["llm_base_url"] == "http://127.0.0.1:47831/v1",
          "адрес API по умолчанию — локальный Strata", failures,
          gui.DEFAULT_SETTINGS["llm_base_url"])
    check(gui.DEFAULT_SETTINGS["llm_api_key"] == llm.DEFAULT_API_KEY,
          "ключ API берётся из переменной окружения", failures,
          "задан" if gui.DEFAULT_SETTINGS["llm_api_key"] else "не задан")
    check(llm.normalize_base(" http://127.0.0.1:47831/v1/ ") ==
          "http://127.0.0.1:47831/v1", "адрес приводится к порядку", failures)
    check(llm.pick_model(["cx/gpt-6.1-sol"], "gpt-6.1-sol") == "cx/gpt-6.1-sol",
          "сохранённое короткое имя сопоставляется полному имени API", failures)

    start = rules.Position.starting()
    prompt = llm.move_prompt(start)
    history_prompt = llm.move_prompt(start, ("e4", "e5"))
    check(start.fen() in prompt and "ровно одним ходом" in prompt and
          "e4 e5" in history_prompt,
          "запрос содержит FEN, историю и просьбу ответить одним ходом", failures,
          history_prompt[:80].replace("\n", " "))
    knight = start.legal_moves()[0]
    check(llm.parse_move_reply("**%s** — хороший ход." % knight.uci(), start) == knight,
          "ответ «вот ваш ход» читается без лишних слов", failures, knight.uci())
    check(llm.parse_move_reply("e7e5", rules.parse_fen(
        "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")).uci() == "e7e5",
        "и голая форма e7e5 принимается", failures)
    try:
        llm.parse_move_reply("я думаю, лучше сходить конём", start)
        ok = False
    except llm.ModelError:
        ok = True
    check(ok, "словесный ответ без хода — понятная ошибка", failures)
    timeout_default = inspect.signature(llm.request_move).parameters["timeout"].default
    check(timeout_default is None,
          "хода модели ждём без ограничения времени (timeout=None)", failures,
          "timeout=%r" % (timeout_default,))

    # ключ по умолчанию подставляется из переменной окружения, если задан
    sent = {}
    real_urlopen = urllib.request.urlopen

    def spy_urlopen(request, timeout=None):
        sent["auth"] = request.headers.get("Authorization", "")
        raise OSError("дальше не идём")

    urllib.request.urlopen = spy_urlopen
    try:
        llm.list_models("http://127.0.0.1:9/v1", api_key=None)
    except llm.ModelError:
        pass
    finally:
        urllib.request.urlopen = real_urlopen
    expected_auth = ("Bearer " + llm.DEFAULT_API_KEY) if llm.DEFAULT_API_KEY else ""
    check(sent.get("auth") == expected_auth,
          "без явного ключа запрос использует ключ окружения", failures,
          (sent.get("auth") or "")[:22] + "…")

    # --- панель: отдельное окно настроек и автоимя модели ----------------------
    server = FakeServer(moves=["e5"])
    app = fresh_app("human_model", server)
    settings_button = next((item for item in app.buttons if item.action == "llm_models"), None)
    check(app.llm_field is None and settings_button is not None,
          "в панели есть кнопка отдельного окна настроек модели", failures)
    check(app.llm_model == "strata-shah-1.0",
          "имя модель назвала сама через /models", failures, app.llm_model)
    app.model_settings_results.put({"base_url": "http://example.test/v1/",
                                    "api_key": "test-key", "model": "strata-shah-1.0"})
    app.update()
    check(app.settings["llm_base_url"] == "http://example.test/v1" and
          app.settings["llm_api_key"] == "test-key" and
          {item.get("url") for item in app.settings.get("llm_profiles", [])} >=
          {"http://example.test/v1"} and
          app.llm_address() == "http://example.test/v1" and
          app.llm_key() == "test-key",
          "отдельное окно сохраняет общий URL и API KEY", failures,
          app.settings["llm_base_url"])
    check("llm_base_url_white" not in app.settings and
          "llm_api_key_black" not in app.settings,
          "URL и ключ больше не привязаны к цвету", failures)
    check(wait(lambda: server.list_calls >= 2, 2.0),
          "после смены URL настройки снова спрашивают /models", failures,
          "вызовов %d" % server.list_calls)
    app.model_settings_results.put({"base_url": "http://127.0.0.1:47831/v1",
                                    "api_key": llm.DEFAULT_API_KEY,
                                    "model": "strata-shah-1.0"})
    app.update()

    # --- человек–модель: ответ модели и её время в списке ходов --------------
    check(app.side_is_model(rules.BLACK) and not app.side_is_model(rules.WHITE),
          "в режиме «человек–модель» модель держит чёрных", failures)
    human_move(app, "e4")
    ticks(app, 1.2)
    check(app.sans == ["e4", "e5"], "модель ответила на ход человека", failures,
          " ".join(app.sans))
    check(app.model_last_seconds > 0,
          "время обдумывания модели записано", failures,
          "%.2f с" % app.model_last_seconds)
    retry_server = FakeServer(moves=["e5"])
    retry_server.errors_left = 1
    retry_app = fresh_app("human_model", retry_server)
    human_move(retry_app, "e4")
    ticks(retry_app, 1.0)
    check(retry_app.sans == ["e4", "e5"],
          "после временной ошибки запрос хода модели повторяется", failures,
          " ".join(retry_app.sans))
    check(server.last_history == ("e4",),
          "в запрос модели передана история партии", failures,
          str(server.last_history))
    check(app.move_times == [None, app.model_last_seconds] and
          app.think_label(1) == "0,3 с" and app.think_label(0) == "",
          "в списке ходов время у модели, у человека — пусто", failures,
          str(app.move_times))

    # --- долгого ответа ждут, сколько он идёт --------------------------------
    slow = FakeServer(moves=["e7e5"], delay=1.4)
    slow_app = fresh_app("human_model", slow)
    human_move(slow_app, "e4")
    ticks(slow_app, 0.5)
    check(slow_app.model_task == "move" and not slow_app.sans[1:],
          "пока модель думает, окно ждёт — задачи не сняты", failures,
          slow_app.model_task)
    check(slow_app.search_deadline == 0.0,
          "для хода модели watchdog не вооружён: лимита времени нет", failures)
    ticks(slow_app, 2.5)
    check(slow_app.sans == ["e4", "e5"],
          "долгий ответ модели доигран до конца", failures, " ".join(slow_app.sans))

    # --- поздний ответ отменённого запроса выбрасывается ----------------------
    hang = FakeServer(moves=["e7e5"], delay=1.0)
    hang_app = fresh_app("human_model", hang)
    human_move(hang_app, "e4")
    wait(lambda: hang_app.model_task == "move", 1.0)
    hang_app.undo()
    ticks(hang_app, 1.8)
    check(not hang_app.sans and hang_app.model_task == "",
          "отмена хода выбрасывает поздний ответ модели", failures,
          " ".join(hang_app.sans))

    # --- отказ сервера: словами, пауза и новые круги попыток --------------------
    broken = FakeServer(moves=["e7e5"])
    broken.error = "сервер не отвечает"
    bad_app = fresh_app("human_model", broken)
    human_move(bad_app, "e4")
    ticks(bad_app, 1.0)
    check("модель не сыграла" in bad_app.message[0],
          "отказ модели показан человеческими словами", failures, bad_app.message[0][:50])
    check(bad_app.model_refused[0] == bad_app.live().fen() and not bad_app.sans[1:],
          "окно не долбит сервер повторными запросами", failures, bad_app.model_task)
    check(bad_app.model_retry_cycle == 1 and bad_app.model_retry_at > 0.0
          and bad_app.model_task == "",
          "после неудачи ход не брошен: ждём минуту и спрашиваем снова", failures,
          "круг %d, пауза %d с" % (bad_app.model_retry_cycle, int(gui.MODEL_RETRY_PAUSE_S)))
    asked = broken.move_calls
    ticks(bad_app, 1.0)
    check(broken.move_calls == asked,
          "пока пауза не истекла, новых запросов нет", failures,
          "запросов: %d" % broken.move_calls)
    check("повторяю через" in bad_app.message[0] and
          bad_app.model_info_lines()[0][0].startswith("жду"),
          "окно говорит, когда спросит модель снова", failures,
          bad_app.model_info_lines()[0][0][:56])
    bad_app.engine_move_now()          # ручная просьба пробует снова, не дожидаясь минуты
    check(bad_app.model_refused[0] == "" and bad_app.model_task == "move",
          "кнопка «Ход движка» повторяет попытку после отказа", failures,
          bad_app.model_task)
    ticks(bad_app, 1.5)                # дождаться ответа: он тоже с ошибкой
    bad_app.model_retry_at = time.monotonic() - 0.1   # минута «истекла»
    ticks(bad_app, 0.8)
    check(bad_app.model_retry_cycle == 2 and broken.move_calls > asked,
          "пауза прошла — окно само спросило модель ещё раз", failures,
          "круг %d, запросов: %d" % (bad_app.model_retry_cycle, broken.move_calls))
    bad_app.model_retry_at = time.monotonic() - 0.1
    broken.error = ""                  # сервер ожил
    ticks(bad_app, 1.2)
    check(bad_app.sans == ["e4", "e5"] and bad_app.model_retry_at == 0.0,
          "оживший сервер доигрывает ход, который ждал своей очереди", failures,
          " ".join(bad_app.sans))
    ticks(bad_app, 1.0)
    check(bad_app.model_retry_at == 0.0 and bad_app.model_retry_cycle == 0,
          "удачный ответ закрывает круги попыток", failures,
          "круг %d" % bad_app.model_retry_cycle)
    stuck = FakeServer(moves=["d5"])
    stuck.error = "сервер не отвечает"
    stuck_app = fresh_app("human_model", stuck)
    human_move(stuck_app, "e4")
    ticks(stuck_app, 1.0)
    check(stuck_app.model_retry_cycle == 1,
          "отказного хода ждут кругами, а не обрывают партию", failures,
          "круг %d" % stuck_app.model_retry_cycle)
    stuck_app.undo()
    check(stuck_app.model_retry_at == 0.0 and stuck_app.model_retry_cycle == 0
          and stuck_app.model_task == "",
          "отмена хода снимает и отложенный круг попыток", failures,
          "круг %d" % stuck_app.model_retry_cycle)

    # --- Stockfish–модель: ход чёрных принадлежит модели ----------------------
    vs = FakeServer(moves=["d5"])
    vs_app = fresh_app("engine_model", vs)
    check(vs_app.side_is_model(rules.BLACK) and not vs_app.side_is_model(rules.WHITE),
          "в «Stockfish–модель» чёрные у модели, белые у Stockfish", failures)
    vs_app.load_fen("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
    vs_app.engine_move_now()           # очередь чёрных: это ход модели, не Stockfish
    ticks(vs_app, 1.2)
    check(vs_app.sans == ["d5"] and vs_app.move_times[0] is not None,
          "по кнопке ход делает модель — и со своим временем", failures,
          " ".join(vs_app.sans) + " · " + str(vs_app.move_times))
    check(vs_app.model_last_seconds > 0 and "думала" in " ".join(
        line for line, _ in vs_app.model_info_lines()),
          "строка панели рассказывает о последнем обдумывании модели", failures,
          vs_app.model_info_lines()[0][0][:56])

    # --- ряды «кто играет»: сторона выбирает человека, движок или модель --------
    white_side = FakeServer(moves=["d4"])
    ws_app = fresh_app("engine_model", white_side)
    check(set(ws_app.role_segments) == {rules.WHITE, rules.BLACK},
          "у белых и у чёрных свой ряд «кто играет»", failures)
    check(ws_app.engine_plays(rules.WHITE) and not ws_app.side_is_model(rules.WHITE),
          "в сценарии «Stockfish–модель» белые у движка", failures, str(ws_app.roles))
    #: панель пересобирается при смене роли, поэтому ряд каждый раз берём заново
    ws_app.role_segments[rules.WHITE].set_value("model")
    ws_app.on_segmented(ws_app.role_segments[rules.WHITE])
    check(ws_app.side_is_model(rules.WHITE), "ряд переводит белых на модель", failures,
          str(ws_app.roles))
    ws_app.role_segments[rules.BLACK].set_value("engine")
    ws_app.on_segmented(ws_app.role_segments[rules.BLACK])
    check(ws_app.side_is_model(rules.WHITE) and not ws_app.side_is_model(rules.BLACK),
          "ряды независимы: чёрных вернули Stockfish", failures, str(ws_app.roles))
    check(list(ws_app.model_buttons) == [rules.WHITE],
          "строка выбора модели есть только у стороны с моделью", failures,
          str(list(ws_app.model_buttons)))
    ws_app.load_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
    ws_app.select_square(rules.sq_of(4, 1))            # пешка e2: её ведёт модель
    check("модель" in ws_app.message[0] and ws_app.selected is None,
          "фигуру модели человеку выбрать нельзя", failures, ws_app.message[0][:40])
    ws_app.engine_move_now()
    ticks(ws_app, 0.8)
    check(ws_app.sans[0] == "d4", "модель играет за белых, как выбрано", failures,
          " ".join(ws_app.sans))

    # --- обе стороны у моделей, каждая держит свою модель -----------------------
    mirror = FakeServer(moves=["e4", "e5", "Nf3"])
    mm = fresh_app("model_model", mirror, models=["alpha-one", "beta-two"])
    check(all(mm.side_is_model(color) for color in (rules.WHITE, rules.BLACK)),
          "оба ряда переведены в модель — модель водит обе стороны", failures,
          str(mm.roles))
    check(set(mm.model_buttons) == {rules.WHITE, rules.BLACK},
          "у каждой модельной стороны своя кнопка выбора модели", failures)
    check(mm.panel_bottom <= gui.WINDOW_H - gui.MARGIN,
          "панель с двумя строками выбора модели умещается в окно", failures,
          "низ %d из %d" % (mm.panel_bottom, gui.WINDOW_H - gui.MARGIN))
    ticks(mm, 3.5)
    check(mm.sans == ["e4", "e5", "Nf3"],
          "модель водит обе стороны подряд", failures, " ".join(mm.sans))
    check(all(t is not None for t in mm.move_times),
          "каждый ход партии несёт своё время обдумывания", failures,
          str([round(t or 0, 2) for t in mm.move_times]))
    check(mm.model_for_side(rules.WHITE) == "alpha-one",
          "сторона стартует с общей модели сервера", failures,
          mm.model_for_side(rules.WHITE))
    mm.act("model_pick_white")
    check(mm.model_for_side(rules.WHITE) == "beta-two" and
          mm.model_for_side(rules.BLACK) == "alpha-one",
          "кнопка меняет модель только своей стороны", failures,
          "%s / %s" % (mm.model_for_side(rules.WHITE), mm.model_for_side(rules.BLACK)))
    mm.model_task = "move"
    mm.model_think_model = mm.model_for_side(rules.BLACK)
    check(mm.model_info_lines()[0][0].startswith("alpha-one думает"),
          "строка обдумывания показывает модель текущего цвета", failures,
          mm.model_info_lines()[0][0])

    # --- отмена пары полуходов в «человек–модель» -------------------------------
    check(app.sans == ["e4", "e5"], "перед отменой сыграны два полухода", failures,
          " ".join(app.sans))
    app.undo()
    check(not app.sans and not app.move_times,
          "в «человек–модель» отмена снимает и ответ модели, и мой ход", failures,
          " ".join(app.sans))

    print()
    print("итог: %s" % ("OK — модель играет по OpenAI API, ждётся без лимита, время видно"
                        if not failures else "FAIL: " + ", ".join(failures)))
    pygame.quit()
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
