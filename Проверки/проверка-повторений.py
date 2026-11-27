# -*- coding: utf-8 -*-
"""проверка-повторений.py — троекратное повторение позиции прекращает партию

Правило FIDE 9.2: если одна и та же позиция встречается в третий раз (та же доска,
тот же цвет на очереди, те же права рокировки и реальное взятие на проходе), партия
окончена ничьей. Позиция носит в себе число своих встреч за партию (repeat_count),
и game_result() сам выдаёт «1/2-1/2», когда встреч стало три: про окончание знают
строка сообщений, движок, автоперезапуск, PGN и финальный звук.

Что проверяется («танец коней» Nf3-Nf6-Ng1-Ng8 дважды возвращает начальную позицию
в третий раз на восьмом полуходе):
  * после четвёртого полухода позиция стояла второй раз — игра продолжается;
  * на восьмом полуходе: итог «1/2-1/2», сообщение «— ничья: троекратное повторение
    позиции», счётчик на позиции равен трём, PGN с результатом 1/2-1/2, а из звуков
    сыгран финал, не стук;
  * движок в такой позиции не ходит: причина простоя — «игра окончена: троекратное
    повторение позиции», «Ход движка» задачи не берёт;
  * откат последнего полухода возвращает вторую встречу — игра идёт; повторный тот
    же ход снова приводит к ничьей;
  * в истории: позиция второй встречи при просмотре не объявлена ничьей, финал — ничья;
  * четвёртая и пятая встреча той же позиции — партия всё ещё окончена (счётчик растёт);
  * с включённым автоперезапуском: ничья вооружает отложенный старт, после паузы
    партия начинается заново пустой историей (счётчик на старте — ноль), а в строке
    сообщений названа причина; и новый цикл повторений доводит до ничьей ещё раз.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-повторений.py
"""

from __future__ import annotations

import os
import pathlib
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

#: кони туда-обратно два раза: восьмой полуход — третья встреча начальной позиции
DANCE = ["Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1", "Ng8"]


def fresh_app(auto_restart: bool = False) -> gui.App:
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=72, control="both", movetime_ms=250, threads=1, hash_mb=64,
                    fullscreen_board=False, auto_restart=auto_restart, sounds=True,
                    stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def ticks(app: gui.App, seconds: float) -> None:
    """Прокрутить окно столько-то секунд, как оно работает на самом деле."""
    end = pygame.time.get_ticks() + int(seconds * 1000)
    while pygame.time.get_ticks() < end:
        pygame.event.pump()
        app.update()
        pygame.time.wait(25)


def play(app: gui.App, sans: list[str]) -> None:
    for san in sans:
        app.apply_move(app.live().parse_san(san))
        ticks(app, 0.05)


def settle(app: gui.App, frames: int = 10) -> None:
    """Дождаться конца анимации последнего хода — только тогда решают таймеры."""
    for _ in range(frames):
        if app.animation is None:
            return
        app.update()
        time.sleep(0.08)


def check(condition: bool, title: str, failures: list, note: str = "") -> None:
    print("  %-4s %-52s %s" % ("ok" if condition else "FAIL", title,
                               ("| " + note) if note else ""))
    if not condition:
        failures.append(title)


def shot(app: gui.App, name: str) -> None:
    app.update()
    app.draw()
    pygame.image.save(app.screen, str(OUT / name))


def main() -> int:
    failures: list[str] = []
    pygame.init()

    # --- третья встреча — ничья -------------------------------------------
    app = fresh_app()
    play(app, DANCE[:4])
    check(app.live().repeat_count == 2 and app.live().game_result() is None,
          "вторая встреча начальной позиции — игра идёт", failures,
          "встреч %d, итог %r" % (app.live().repeat_count, app.live().game_result()))
    check("повторени" not in app.message[0], "сообщение о повторении молчит заранее",
          failures, app.message[0][:40])

    play(app, DANCE[4:])
    pos = app.live()
    check(pos.repeat_count == 3 and pos.game_result() == "1/2-1/2",
          "третья встреча — ничья по правилу", failures,
          "встреч %d, итог %r" % (pos.repeat_count, pos.game_result()))
    check("— ничья: троекратное повторение позиции" in app.message[0],
          "строка состояния называет причину ничьей", failures, app.message[0][:58])
    check(app.result_or_running() == "1/2-1/2" and "1/2-1/2" in app.pgn_text(),
          "PGN с результатом ничьей", failures, app.result_or_running())
    check(app.sounds.played.get("end", 0) == 1 and app.sounds.played.get("move", 0) == 7,
          "финальный ход звучит концом, а не стуком", failures, str(app.sounds.played))
    shot(app, "повторения-финал.png")

    # --- движок больше не ходит --------------------------------------------
    reason = app.engine_idle_reason()
    check("игра окончена: троекратное повторение позиции" in reason,
          "движок объясняет отказ окончанием по повторению", failures, reason[:52])
    app.set_roles("engine", "engine")
    sans_before = len(app.sans)
    app.maybe_engine_move()
    ticks(app, 0.4)
    check(app.engine_task == "" and len(app.sans) == sans_before,
          "на ходу движка позиция с ничьей не получает ход", failures,
          "задача %r, полуходов %d" % (app.engine_task, len(app.sans)))

    # --- откат и повтор последнего полухода --------------------------------
    app.undo()
    check(app.live().repeat_count == 2 and app.live().game_result() is None,
          "откатил финал — снова вторая встреча, игра идёт", failures,
          "встреч %d" % app.live().repeat_count)
    play(app, [DANCE[-1]])
    check(app.live().repeat_count == 3 and app.live().game_result() == "1/2-1/2",
          "тот же финал снова ведёт к ничьей", failures, str(app.live().repeat_count))

    # --- история показывает честные счётчики -------------------------------
    app.jump(-4)
    seen2 = app.shown()   # показанная позиция: live() — это всегда последний ход
    check(app.view == 4 and seen2.repeat_count == 2 and seen2.game_result() is None,
          "в истории вторая встреча не объявлена ничьей", failures,
          "смотрю %d из %d, встреч %d" % (app.view, len(app.positions) - 1,
                                           seen2.repeat_count))
    app.jump(4)
    check(app.at_live() and app.live().game_result() == "1/2-1/2",
          "вернулся к финалу — ничья на месте", failures, str(app.view))

    # --- четвёртая и пятая встреча той же позиции --------------------------
    long = fresh_app()
    play(long, DANCE + DANCE[:4])
    check(long.live().repeat_count == 4 and long.live().game_result() == "1/2-1/2",
          "четвёртая встреча — партия всё ещё окончена", failures,
          "встреч %d" % long.live().repeat_count)
    play(long, DANCE[4:8])
    check(long.live().repeat_count == 5 and long.live().game_result() == "1/2-1/2"
          and long.live().key() == rules.Position.starting().key(),
          "и пятая встреча держит ничью", failures, "встреч %d" % long.live().repeat_count)

    # --- автоперезапуск по ничьей повторения -------------------------------
    cycle = fresh_app(auto_restart=True)
    play(cycle, DANCE)
    check(cycle.restart_after > 0.0, "ничья по повторению вооружает автоперезапуск",
          failures, "через %.1f с" % (cycle.restart_after - time.monotonic()))
    settle(cycle)
    cycle.restart_after = time.monotonic() - 0.5
    cycle.update()
    check(not cycle.sans and cycle.live().fen() == rules.START_POSITION_FEN
          and cycle.live().repeat_count == 0 and cycle.live().game_result() is None,
          "перезапуск начинает чистую историю без повторов", failures,
          "полуходов %d" % len(cycle.sans))
    check(cycle.message[0].startswith("партия начата заново")
          and "повторени" in cycle.message[0],
          "строка состояния называет причину перезапуска", failures, cycle.message[0][:52])
    play(cycle, DANCE)
    check(cycle.live().game_result() == "1/2-1/2" and cycle.restart_after > 0.0,
          "новый цикл снова доведён до ничьей и вооружён", failures,
          "встреч %d" % cycle.live().repeat_count)
    check(cycle.sounds.played.get("end", 0) == 2,
          "финальный звук звучал в каждом из циклов", failures, str(cycle.sounds.played))

    print()
    print("итог: %s" % ("OK — троекратное повторение позиции завершает партию"
                        if not failures else "FAIL: " + ", ".join(failures)))
    pygame.quit()
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
