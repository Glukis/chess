# -*- coding: utf-8 -*-
"""проверка-отказа-движка.py — если движок отверг позицию, окно говорит об этом.

Раньше такое молчало: Stockfish пишет на неподходящую позицию служебную строку
«CRITICAL ERROR» и не шлёт bestmove. Окно ждало хода, watchdog срабатывал через
полминуты, автоход запускал поиск заново — и всё повторялось по кругу.

Проверяем два уровня:
  1) настоящий Stockfish — его жалоба превращается в понятную фразу;
  2) окно — фразу видно в строке сообщений, задача снята, повторного поиска
     по этой позиции нет, а на другой позиции движок снова работает.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-отказа-движка.py
"""

from __future__ import annotations

import os
import pathlib
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine  # noqa: E402
import gui  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# Лишняя белая фигура: 17 фигур у белых. Stockfish такую не принимает.
REJECTED = "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def live_complaint(failures: list) -> str:
    """Что движок говорит на отвергнутую позицию — своими словами, по-русски."""
    print("настоящий движок:")
    try:
        client = engine.Stockfish(movetime_ms=300, threads=1, hash_mb=32)
        client.start()
    except engine.EngineError as exc:
        print("  пропускаем: движок не запустился (%s)" % exc)
        return ""
    try:
        client.search(REJECTED, movetime_ms=300)
        note = ""
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline and not note:
            client.poll()
            note = client.take_error()
            if client.status.best:
                break
            time.sleep(0.05)
    finally:
        client.quit()
    if not note:
        failures.append("движок не сообщил о отказе")
        print("  FAIL жалоба не появилась; хвост: %s" % " / ".join(client.tail_log(4)))
    elif client.status.best:
        failures.append("движок сделал ход там, где должен отвергнуть позицию")
        print("  FAIL движок всё же нашёл ход: " + client.status.best)
    else:
        print("  ok   %-24s %s" % ("жалоба переведена", note))
    return note


class StubEngine:
    """Движок-заглушка: один поиск — и отказ, как у настоящего на плохой позиции."""

    kind = "stockfish"        # окно по этому полю решает, тот ли движок поднят

    def __init__(self, note: str) -> None:
        self.status = engine.EngineStatus()
        self.note = note
        self.searches = 0
        self.alive = True

    def poll(self) -> engine.EngineStatus:
        return self.status

    def take_error(self) -> str:
        note, self.note = self.note, ""
        return note

    def set_level(self, key: str) -> None:
        pass

    def set_multipv(self, value: int) -> None:
        pass

    def search(self, fen: str, **kwargs) -> None:
        self.searches += 1

    def stop(self) -> None:
        pass


def window_reacts(failures: list, note: str) -> None:
    print("окно на отказ:")
    settings = dict(gui.DEFAULT_SETTINGS)
    settings["control"] = "engine"
    settings["stockfish_path"] = ""
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    app.load_fen(START)
    stub = StubEngine(note)
    app.engine = stub
    app.engine_task = "move"
    app.poll_engine()
    if note not in app.message[0]:
        failures.append("отказ не показан в строке сообщений")
        print("  FAIL написали «%s»" % app.message[0])
    elif app.message[1] != "warn":
        failures.append("отказ показан не предупреждением")
    else:
        print("  ok   %-24s %s" % ("причина в окне", app.message[0]))
    if app.engine_task:
        failures.append("задача хода не снята после отказа")
    for _ in range(5):
        app.maybe_engine_move()
    if stub.searches:
        failures.append("окно заново шлёт движку отвергнутую позицию")
    else:
        print("  ok   %-24s повторного поиска нет" % "повтор")
    if app.engine_idle_reason() != note:
        failures.append("движок не объясняет отказ в строке о режиме")
    else:
        print("  ok   %-24s %s" % ("объяснение", app.engine_idle_reason()))
    # а на нормальной позиции движок снова играет
    app.apply_move(app.live().resolve("e2e4"))
    app.animation = None          # не ждём конец анимации перестановки
    app.auto_move_after = 0.0
    app.maybe_engine_move()
    if stub.searches:
        print("  ok   %-24s ищет дальше" % "новая позиция")
    else:
        failures.append("после отказа движок перестал играть и на хороших позициях")
    app.running = False


def main() -> int:
    failures: list = []
    note = live_complaint(failures)
    window_reacts(failures, note or "движок не принял позицию: у белых больше 16 фигур")
    print("итог: " + ("OK — отказ движка слышно" if not failures
                      else "есть промахи: " + ", ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
