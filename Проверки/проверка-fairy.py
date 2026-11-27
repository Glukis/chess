# -*- coding: utf-8 -*-
"""проверка-fairy.py — невозможные расстановки играет Fairy-Stockfish.

Шахматный Stockfish не берёт позицию, где у стороны больше 16 фигур или 8 пешек:
он пишет служебную строку и молчит. Fairy-Stockfish (https://fairy-stockfish.github.io)
такие позиции играет — для него «лишняя фигура» обычное дело.

Что проверяем живьём:
  1) Fairy-Stockfish принимает невозможную расстановку и называет нормальный ход;
  2) окно с установленным Fairy само берёт его для такой позиции, пускает в игру
     и делает ход; на обычной позиции снова играет обычный Stockfish.

Ставка на честность: без bin\\fairy-stockfish.exe проверка сообщает пропуск и не
считается провалом — про блокировку без Fairy есть проверка ожиданий движка.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-fairy.py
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
import rules  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# Лишняя белая фигура: 17 фигур у белых, при этом ход и короли в порядке.
EXTRA_QUEEN = "Qrbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# Девять чёрных пешек — второй способ упереться в лимит шахматного движка.
NINE_PAWNS = "4k3/pppppppp/4p3/8/8/8/8/4K3 b - - 0 1"
# Три белых ферзя: тут Fairy должен показать и мат.
THREE_QUEENS = "4k3/8/8/8/8/8/PPPPPPPP/KQQQ4 w - - 0 1"


def fairy_client(**over) -> engine.Stockfish:
    """Живой Fairy-Stockfish: много ресурсов для невозможной позиции не нужно."""
    options = dict(movetime_ms=400, threads=2, hash_mb=64, level_key="full", multipv=2)
    options.update(over)
    client = engine.Stockfish(fairy=True, **options)
    client.start()
    return client


def best_reply(client: engine.Stockfish, fen: str, timeout: float = 25.0):
    """Запустить поиск и дождаться хода; вернуть (ход, жалобу движка)."""
    client.search(fen, movetime_ms=400)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = client.poll()
        if status.best:
            return status.best, ""
        note = client.take_error()
        if note:
            return "", note
        time.sleep(0.03)
    return "", "нет хода за %.0f с: %s" % (timeout, " / ".join(client.tail_log(3)))


def live_fairy(failures: list) -> None:
    """Позиции, которые шахматный движок отвергает, a Fairy-Stockfish играет."""
    print("настоящий Fairy-Stockfish:")
    if not engine.fairy_ready():
        print("  пропуск: Fairy-Stockfish не найден (нужен bin\\fairy-stockfish.exe)")
        return
    print("  бинарник: %s" % engine.find_fairy())
    try:
        client = fairy_client()
    except engine.EngineError as exc:
        failures.append("Fairy-Stockfish не запустился")
        print("  FAIL %s" % exc)
        return
    try:
        name = client.engine_name()
        if not client.is_fairy or "fairy" not in name.lower():
            failures.append("запустился не Fairy-Stockfish")
            print("  FAIL это %s" % name)
        else:
            print("  ok   %-24s %s" % ("движок", name))
        for fen, label in ((EXTRA_QUEEN, "17 белых фигур"),
                           (NINE_PAWNS, "9 чёрных пешек"),
                           (THREE_QUEENS, "три белых ферзя"),
                           (START, "контроль: стартовая")):
            move, note = best_reply(client, fen)
            if not move:
                failures.append(label)
                print("  FAIL %-24s %s" % (label, note))
                continue
            try:
                san = rules.parse_fen(fen).san(rules.parse_fen(fen).resolve(move))
            except ValueError as exc:
                failures.append(label + " — ход вне позиции")
                print("  FAIL %-24s %s (%s)" % (label, move, exc))
                continue
            print("  ok   %-24s %s  оценка %s" % (label, san,
                                                  engine.score_phrase(
                                                      client.poll().primary,
                                                      rules.parse_fen(fen).side_to_move())))
    finally:
        client.quit()


def window_switches(failures: list) -> None:
    """Окно само решает, каким движком играть, и доводит невозможную позицию до хода."""
    print("окно с Fairy-Stockfish:")
    if not engine.fairy_ready():
        print("  пропуск: Fairy-Stockfish не найден")
        return
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=72, control="engine", level="full", movetime_ms=300,
                    threads=2, hash_mb=64, multipv=2, fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    app.enter_edit()
    app.load_fen(EXTRA_QUEEN)
    app.enter_play()
    if app.mode != gui.MODE_PLAY:
        failures.append("невозможную расстановку не пустили в игру")
        print("  FAIL %s" % app.message[0])
        app.running = False
        return
    app.auto_move_after = 0.0
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline and len(app.positions) == 1:
        app.update()
        time.sleep(0.05)
    if len(app.positions) == 1:
        failures.append("Fairy-Stockfish не сделал ход в невозможной позиции")
        print("  FAIL ход так и не появился: %s" % app.message[0])
    else:
        print("  ok   %-24s %s" % ("первый ход", app.sans[-1]))
    if app.engine is None or app.engine.kind != "fairy":
        failures.append("для лишней фигуры окно выбрало не Fairy-Stockfish")
    else:
        print("  ok   %-24s %s" % ("движок", app.engine.engine_name()))
    # Обычная позиция должна вернуться к шахматному движку.
    app.load_fen(START)
    app.auto_move_after = 0.0
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline:
        app.update()
        if app.engine is not None and app.engine.kind == "stockfish" and len(app.positions) > 1:
            break
        time.sleep(0.05)
    if app.engine is None or app.engine.kind != "stockfish":
        failures.append("окно не вернулось на Stockfish в обычной позиции")
        print("  FAIL %s" % (app.engine.engine_name() if app.engine else "движка нет"))
    elif len(app.positions) == 1:
        failures.append("Stockfish не ответил в обычной позиции после переезда с Fairy")
        print("  FAIL хода нет: %s" % app.message[0])
    else:
        print("  ok   %-24s %s (%s)" % ("обычная позиция", app.engine.engine_name(),
                                        app.sans[-1]))
    app.running = False


def main() -> int:
    failures: list = []
    live_fairy(failures)
    window_switches(failures)
    print("итог: " + ("OK — невозможные расстановки играются" if not failures
                      else "есть промахи: " + ", ".join(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
