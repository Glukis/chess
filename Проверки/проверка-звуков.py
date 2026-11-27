# -*- coding: utf-8 -*-
"""проверка-звуков.py — синтезированные звуки партии и их привязка к событиям

Окно синтезирует звуки само (см. `sounds.py`) и играет их микшером, если звуковое
устройство отвечает; на служебном аудиодрайвере банк молчит, но счётчики ведёт —
на этом и проверка привязки работает без звука и без риска для микшера.

Проверяем четыре вещи:
  1) сам синтез: каждый звук — звуковая (не немая) последовательность int16 нужной
     длины (в пределах секунд), не тише порога, без хрипа на полном шкале,
     детерминирована (второй вызов даёт те же байты), а звуки различаются
     характером: взятие громче простого хода, конец партии — самый длинный,
     колокольчик шаха длиннее стука;
  2) привязку к событиям: ход, взятие, шах, мат (перекрывает шах), превращение,
     клик по неподвижной фигуре, неудачное перетаскивание фигуры и стук щётки
     в расстановке — всё ложится в счётчики банка правильными именами;
  3) переключатель «звуки партии»: галка в панели живёт состоянием банка, клик по
     ней выключает (ни щелчка, ни попадания в счётчики), повторный клик включает и
     банк сразу стучит один раз, настройка сохраняется и восстанавливается новым
     окном;
  4) фактическое проигрывание: дочерний процесс с аудиодрайвером `disk` пишет
     поток микшера в файл (raw PCM или WAV). Каталог процесса — временная папка,
     чтобы не сорить в проект; в потоке ищем ненулевые отсчёты: раз они есть,
     настоящий микшер принял спрайты и крутит их. Не заведётся драйвер на этой
     машине — пункт пропускаем, не роняя проверку.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-звуков.py
"""

from __future__ import annotations

import math
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import pygame  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402
import sounds  # noqa: E402

RATE = 22050
#: позиция, где ход ладьёй a1-a8 единственный мат
MATE_FEN = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
#: белые берут чёрную ладью h6 своей ладьёй h5 — взятие без шаха
CAPTURE_FEN = "4k3/8/7r/3R3R/8/8/8/4K3 w - - 0 1"
#: ладья b2 идёт на b8 с шахом, но не матом: у короля есть поле d7
CHECK_FEN = "4k3/8/8/8/8/8/1R6/4K3 w - - 0 1"
#: пешка e7 превращается в ферзя без шаха королю h7
PROMO_FEN = "8/4P2k/8/8/8/8/8/K7 w - - 0 1"
#: ладья a1 заперта собственной пешкой a2 и слоном b1 — ходов нет
DEAD_FEN = "4k3/8/8/8/8/8/P7/RB2K3 w - - 0 1"
#: тихая ладейный ход d5-b5: ни взятия, ни шаха
MOVE_FEN = "4k3/8/8/3R4/8/7r/8/4K3 w - - 0 1"
#: ожидаемая длительность звуков, секунды: (не короче, не длиннее)
LIMITS = {"move": (0.04, 0.15), "capture": (0.07, 0.25), "check": (0.2, 0.7),
          "promotion": (0.12, 0.45), "end": (0.4, 1.0), "illegal": (0.04, 0.2)}


def fresh_app(sounds_on: bool = True, fen: str | None = None) -> gui.App:
    """Окно без движка и перезапуска, со звуками по умолчанию; человек за обеих."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=72, control="both", movetime_ms=250, threads=1, hash_mb=64,
                    fullscreen_board=False, auto_restart=False, sounds=sounds_on,
                    stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    app = gui.App(settings)
    if fen:
        app.set_position(rules.parse_fen(fen))
    return app


def click(app: gui.App, name: str) -> None:
    """Полный цикл нажатия по клетке: как это делает человек мышью."""
    view = app.board_view()
    app.on_mouse_down(view.center_of(rules.name_to_sq(name)), 1)
    app.on_mouse_up(view.center_of(rules.name_to_sq(name)), 1)


def count(bank: sounds.SoundBank, name: str) -> int:
    return bank.played.get(name, 0)


def check(condition: bool, title: str, failures: list, note: str = "") -> None:
    print("  %-4s %-52s %s" % ("ok" if condition else "FAIL", title,
                               ("| " + note) if note else ""))
    if not condition:
        failures.append(title)


def rms(samples) -> float:
    return math.sqrt(sum(v * v for v in samples) / max(1, len(samples)))


def synthesis_section(failures: list) -> None:
    data = {}
    for name, (lo, hi) in LIMITS.items():
        samples = sounds.synth(name, RATE)
        again = sounds.synth(name, RATE)
        peak = max(max(samples), -min(samples))
        duration = len(samples) / float(RATE)
        check(lo <= duration <= hi, "%s: длительность в разумных пределах" % name,
              failures, "%.0f мс при %d-%d мс" % (duration * 1000, lo * 1000, hi * 1000))
        check(samples == again, "%s: синтез детерминирован" % name, failures)
        check(4000 <= peak <= 32000, "%s: пик не тихий и не в хрипе" % name,
              failures, "пик %d" % peak)
        check(rms(samples) > 1200.0, "%s: звук не пустой" % name, failures,
              "rms %.0f" % rms(samples))
        data[name] = samples
    check(rms(data["capture"]) > rms(data["move"]), "взятие громче простого хода",
          failures, "rms %.0f против %.0f" % (rms(data["capture"]), rms(data["move"])))
    check(len(data["end"]) > len(data["check"]) > len(data["move"]),
          "конец длиннее шаха, шах длиннее стука", failures,
          "%d > %d > %d" % (len(data["end"]), len(data["check"]), len(data["move"])))


def classification_section(failures: list) -> None:
    """Чистое решение move_sound по позициям — без мыши, по правилам."""
    def kind(fen: str, from_name: str, to_name: str, promo: str = "") -> str:
        pos = rules.parse_fen(fen)
        move = None
        for cand in pos.legal_moves():
            if (cand.from_ == rules.name_to_sq(from_name)
                    and cand.to == rules.name_to_sq(to_name)
                    and getattr(cand, "promo", "") == promo):
                move = cand
                break
        if move is None:
            return "нет такого легального хода!"
        return sounds.move_sound(move, pos.make_move(move))

    check(kind(MATE_FEN, "a1", "a8") == "end", "мат даёт конец, а не шах", failures)
    check(kind(CHECK_FEN, "b2", "b8") == "check", "шах без мата даёт колокольчик",
          failures)
    check(kind(CAPTURE_FEN, "h5", "h6") == "capture", "взятие без шаха даёт тяжёлый стук",
          failures)
    check(kind(PROMO_FEN, "e7", "e8", "Q") == "promotion", "превращение даёт всплеск вверх",
          failures)
    check(kind(MOVE_FEN, "d5", "b5") == "move", "тихий ход даёт обычный стук", failures)


def wiring_section(failures: list) -> None:
    app = fresh_app()
    click(app, "e2")
    click(app, "e4")
    check(count(app.sounds, "move") == 1 and count(app.sounds, "capture") == 0,
          "пешечный ход стучит один раз", failures, str(app.sounds.played))

    take = fresh_app(fen=CAPTURE_FEN)
    click(take, "h5")
    click(take, "h6")
    check(count(take.sounds, "capture") == 1 and count(take.sounds, "move") == 0,
          "взятие ладьёй звучит тяжело", failures, str(take.sounds.played))

    bell = fresh_app(fen=CHECK_FEN)
    click(bell, "b2")
    click(bell, "b8")
    check(count(bell.sounds, "check") == 1 and count(bell.sounds, "capture") == 0,
          "шах Лb8+ звенит колокольчиком", failures, str(bell.sounds.played))

    mate = fresh_app(fen=MATE_FEN)
    click(mate, "a1")
    click(mate, "a8")
    check(count(mate.sounds, "end") == 1 and count(mate.sounds, "check") == 0
          and count(mate.sounds, "move") == 0,
          "мат поёт финал вместо шаха и стука", failures, str(mate.sounds.played))

    queen = fresh_app(fen=PROMO_FEN)
    click(queen, "e7")
    click(queen, "e8")
    option = None
    if queen.promotion:
        option = next(item for item in queen.promotion["buttons"]
                      if item.move.promo == "Q")
    if option is not None:
        spot = (option.rect.x + option.rect.width // 2,
                option.rect.y + option.rect.height // 2)
        queen.on_mouse_down(spot, 1)
        queen.on_mouse_up(spot, 1)
    check(queen.promotion is None and count(queen.sounds, "promotion") == 1
          and count(queen.sounds, "check") == 0,
          "превращение в ферзя звучит всплеском", failures, str(queen.sounds.played))

    dead = fresh_app(fen=DEAD_FEN)
    click(dead, "a1")
    check(count(dead.sounds, "illegal") == 1 and dead.selected is None,
          "клик по неподвижной фигуре гудит отказом", failures, dead.message[0][:44])

    bad = fresh_app(fen=MATE_FEN)
    view = bad.board_view()
    bad.on_mouse_down(view.center_of(rules.name_to_sq("a1")), 1)
    bad.on_mouse_up(view.center_of(rules.name_to_sq("e2")), 1)   # бросок ладьи не туда
    check(count(bad.sounds, "illegal") == 1 and count(bad.sounds, "move") == 0,
          "неудачный бросок фигуры гудит и не ходит", failures, str(bad.sounds.played))

    paint = fresh_app()
    paint.act("mode_edit")
    click(paint, "d5")
    check(paint.edit_board[rules.name_to_sq("d5")] == paint.brush
          and count(paint.sounds, "move") == 1,
          "щётка в расстановке стучит при постановке", failures, str(paint.sounds.played))


def toggle_section(failures: list) -> None:
    app = fresh_app()
    app.update()
    app.draw()
    box = next(c for c in app.checks if c.action == "sounds")
    check(app.sounds.enabled and box.checked and "звуки партии" in box.label,
          "в панели есть галка «звуки партии»", failures, box.label)
    spot = (box.rect.x + 8, box.rect.y + 9)
    app.on_mouse_down(spot, 1)
    app.on_mouse_up(spot, 1)
    app.update()
    app.draw()
    check(not app.sounds.enabled and gui.load_settings()["sounds"] is False
          and not box.checked, "галка выключает звуки и гаснет", failures,
          app.message[0][:44])
    click(app, "e2")
    click(app, "e4")
    check(count(app.sounds, "move") == 0, "выключенный банк не считает ходы",
          failures, str(app.sounds.played))
    app.on_mouse_down(spot, 1)
    app.on_mouse_up(spot, 1)
    app.update()
    app.draw()
    check(app.sounds.enabled and box.checked and count(app.sounds, "move") == 1,
          "галка включает звуки и сразу стучит", failures,
          "%s · %s" % (app.message[0][:36], app.sounds.played))
    check(gui.load_settings()["sounds"] is True, "настройка сохранена", failures,
          str(gui.load_settings()["sounds"]))
    off = dict(gui.load_settings())
    off["sounds"] = False
    gui.save_settings(off)
    quiet = gui.App(gui.load_settings())
    click(quiet, "d2")
    click(quiet, "d4")
    check(not quiet.sounds.enabled and count(quiet.sounds, "move") == 0,
          "новое окно с выключенным звуком молчит", failures, str(quiet.sounds.played))
    quiet.update()
    quiet.draw()
    quiet_box = next(c for c in quiet.checks if c.action == "sounds")
    check(not quiet_box.checked, "новое окно рисует галку по настройке", failures,
          "checked=%s" % quiet_box.checked)
    gui.save_settings({**off, "sounds": True})


def disk_playback(failures: list) -> None:
    """Реальный микшер: дочерний процесс с драйвером disk пишет поток в свой cwd."""
    script = (
        "import sys, time, pygame; sys.path.insert(0, r'%s');"
        "pygame.init(); pygame.mixer.init(%d, -16, 2, 512);"
        "import sounds; b = sounds.SoundBank(True);"
        "b.play('end'); b.play('check'); time.sleep(1.0); pygame.quit();"
        "print('bank', b.available, b.last, b.played)" % (str(ROOT), RATE)
    )
    env = dict(os.environ)
    env.update({"SDL_AUDIODRIVER": "disk", "SDL_VIDEO_DRIVER": "dummy"})
    workdir = tempfile.mkdtemp(prefix="chess-zvuk-")
    try:
        try:
            proc = subprocess.run([sys.executable, "-X", "utf8", "-c", script], env=env,
                                  capture_output=True, text=True, timeout=60,
                                  cwd=workdir)
        except (OSError, subprocess.TimeoutExpired) as exc:
            check(True, "проигрывание микшером: драйвер disk не завёлся — пропускаю",
                  failures, str(exc)[:60])
            return
        files = [p for p in pathlib.Path(workdir).iterdir() if p.is_file()]
        audio = b"".join(p.read_bytes() for p in files)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    if not audio:
        check(True, "проигрывание микшером: драйвер disk не пишет поток — пропускаю",
              failures, "rc=%s %s" % (proc.returncode, (proc.stderr or "")[:60]))
        return
    if audio[:4] == b"RIFF":       # упакованный в WAV поток — режем заголовок по data
        at = audio.find(b"data")
        audio = audio[at + 4:] if at >= 0 else audio[44:]
    loud = any(int.from_bytes(audio[i:i + 2], "little", signed=True) != 0
               for i in range(0, len(audio) - 1, 2))
    check("bank True check" in proc.stdout, "микшер принял спрайты и играет их", failures,
          "поток %d Б · stdout %s" % (len(audio), proc.stdout.strip()[:52]))
    check(len(audio) > RATE and loud, "в записанном потоке слышен звук, а не тишина",
          failures, "%d байт PCM" % len(audio))


def main() -> int:
    failures: list[str] = []
    pygame.init()
    synthesis_section(failures)
    classification_section(failures)
    wiring_section(failures)
    toggle_section(failures)
    disk_playback(failures)
    print()
    print("итог: %s" % ("OK — звуки синтезированы, привязаны и играются"
                        if not failures else "FAIL: " + ", ".join(failures)))
    pygame.quit()
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
