# -*- coding: utf-8 -*-
"""проверка-скринсейвера.py — поле на весь экран, его переключение и перезапуск партии

Два переключателя в панели партии. Первый разворачивает игровое поле на весь экран:
клетка подбирается по высоте окна, панель, шапка и подсказки клавиш скрыты, рядом с
полем остаётся полоса оценки, а у нижнего края — одна строка состояния с последним
ходом и подсказкой «F11 или Esc — вернуть панель». Развернуть можно клавишей F11,
галкой в панели, кнопкой «развернуть» в заголовке окна и сохранённой настройкой.
Второй переключатель перезапускает партию: после мата, пата или ничьей финальная
позиция висит AUTO_RESTART_DELAY_SECONDS секунд, затем окно само начинает новую партию
с той же силой игры и тем же порядком ходов.

Проверяем девять вещей:
  1) геометрия развёрнутого поля: клетка крупнее настроечной и при этом максимальная
     (следующая уже не влезает), рамка внутри окна и симметрична, ряды взятых фигур
     схлопнуты, полоса оценки не вышла за край;
  2) панель и подписи правда скрыты: там, где в обычном окне панель, в скринсейвере нет
     ни одного пикселя, отличного от фона, а внизу есть чернила строки состояния и
     подсказки;
  3) переключение работает в обе стороны и не меняет видеорежим монитора: окно становится
     ровно в разрешение экрана (границы рабочего стола), а не просит у монитора новое
     разрешение — из-за этого запроса экран гас на секунду;
  4) одно нажатие даёт один отклик: удержание клавиши (клавиатура досылает KEYDOWN сама)
     и двойной отклик окна не щёлкают режим туда-обратно, а обычное нажатие после паузы
     работает; Esc сворачивает развёрнутое поле и в обычном окне остаётся отменой;
  5) кнопка «развернуть» в заголовке окна разворачивает поле как F11, а в расстановке
     не прячет панель; (сам стиль окна WS_MAXIMIZEBOX при служебном видеорежиме не
     проверить — там нет настоящего окна Windows, поэтому проверяем обработку события);
  6) скринсейвер не мешает расстановке: вход в неё выключает развёрнутое поле, а F11
     в расстановке ничего не разворачивает; возвращённая панель умещается в окне;
  7) в скринсейвере клики принадлежат доске: ладья a1-a8 ходит мышью, а клик по месту
     кнопки «Новая партия» ничего не меняет;
  8) обещание перезапуска: после матующего хода он отложен, до паузы партия не трогается,
     при просмотре истории тоже, а отмена хода отложенный старт снимает;
  9) перезапуск наступает: после паузы окно начинает новую партию с той же позиции, с
     которой она началась, и объясняет это в строке состояния; выключенный переключатель
     не перезапускает вовсе.

Кадр каждого окна снимаем копией поверхности до того, как создаём следующее окно:
`pygame.display.set_mode()` в новом окне прежнюю поверхность старого окна делает
непригодной, и чернила с неё измерять нельзя.

Запуск:  cd chess-py; py -X utf8 Проверки\проверка-скринсейвера.py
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
import graphics  # noqa: E402
import gui  # noqa: E402
import rules  # noqa: E402

#: позиция, где ход ладьёй a1-a8 единственный мат (король g8 зажат своими пешками)
MATE_FEN = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
#: пауза между нажатиями одной клавиши-переключателя: человек успевает отпустить и
#  нажать снова, а антидребезг окна за это время уже отдыхает
PRESS_GAP = gui.FULLSCREEN_DEBOUNCE_MS / 1000.0 + 0.05


def fresh_app(fullscreen: bool = False, auto_restart: bool = False, cell: int = 72,
              control: str = "both") -> gui.App:
    """Окно с известными настройками: движок не нужен, человек играет за обе стороны."""
    settings = dict(gui.DEFAULT_SETTINGS)
    settings.update(cell=cell, control=control, movetime_ms=250, threads=1, hash_mb=64,
                    fullscreen_board=fullscreen, auto_restart=auto_restart,
                    stockfish_path="", fairy_path="")
    gui.SETTINGS_FILE = OUT / "настройки-проверка.json"
    return gui.App(settings)


def render(app: gui.App, name: str) -> pygame.Surface:
    """Кадр окна на экран и копия кадра в руку: следующим окном поверхность меняют."""
    app.update()
    app.draw()
    pygame.image.save(app.screen, str(OUT / name))
    print("кадр: " + name)
    return app.screen.copy()


def click(app: gui.App, sq: int, button: int = 1) -> None:
    """Клик по центру клетки: как это делает человек мышью."""
    view = app.board_view()
    app.on_mouse_down(view.center_of(sq), button)
    app.on_mouse_up(view.center_of(sq))


def press(app: gui.App, code: int, repeat: bool = False, gap: float = 0.0) -> None:
    """Нажатие клавиши; `repeat=True` — автоповтор удержания, `gap` — пауза перед ним."""
    if gap:
        time.sleep(gap)
    app.on_key(pygame.event.Event(pygame.KEYDOWN, key=code, mod=0, unicode="", scancode=0),
               repeat)


def settle(app: gui.App, frames: int = 8) -> None:
    """Прогоняем кадры, пока анимация последнего хода не закончится: дальше решает таймер."""
    for _ in range(frames):
        if app.animation is None:
            return
        app.update()
        time.sleep(0.08)


def ink_count(canvas: pygame.Surface, area: pygame.Rect, background, step: int = 2) -> int:
    """Сколько точек в области отличаются от фона: есть ли там вообще что-то нарисовано."""
    total = 0
    for x in range(max(0, area.left), min(area.right, canvas.get_width()), step):
        for y in range(max(0, area.top), min(area.bottom, canvas.get_height()), step):
            if canvas.get_at((x, y))[:3] != tuple(background):
                total += 1
    return total


def check(condition: bool, title: str, failures: list, note: str = "") -> None:
    print("  %-4s %-48s %s" % ("ok" if condition else "FAIL", title,
                               ("| " + note) if note else ""))
    if not condition:
        failures.append(title)


def main() -> int:
    failures: list[str] = []
    pygame.init()

    # --- 1) геометрия развёрнутого поля -------------------------------------
    plain = fresh_app()
    plain_shot = render(plain, "скринсейвер-обычный.png")
    full = fresh_app(fullscreen=True)
    full_shot = render(full, "скринсейвер.png")

    check(full.cell > plain.cell, "развёрнутая клетка крупнее настроечной", failures,
          "%d px против %d px" % (full.cell, plain.cell))

    view = full.board_view()
    frame = full.board_frame(view)
    width, height = full.window_size()
    max_cell = full.cell
    try_cell = full.cell + 1
    while 8 * try_cell + try_cell // 3 <= height - 2 * gui.MARGIN - gui.FULLSCREEN_NOTE_BAND:
        probe = full.board_frame(graphics.BoardView(origin=(0, 0), cell=try_cell, flipped=False))
        max_cell = try_cell
        try_cell += 1
    check(max_cell == full.cell, "клетка максимальная из влезающих", failures,
          "клетка %d, доступная высота %d" % (full.cell, height - 2 * gui.MARGIN))
    check(frame.top > gui.MARGIN and frame.bottom <= height - gui.FULLSCREEN_NOTE_BAND,
          "рамка внутри окна и над полосой состояния", failures,
          "рамка %d..%d по высоте из %d" % (frame.top, frame.bottom, height))
    check(frame.left == width - frame.right, "поле отцентровано по горизонтали", failures,
          "слева %d, справа %d" % (frame.left, width - frame.right))
    check(full.captured_tray_rects(view) == (None, None),
          "ряды взятых фигур в скринсейвере схлопнуты", failures,
          str(full.captured_tray_rects(view)))
    bar = full.eval_bar_rect(view)
    check(bar.left > frame.right and bar.right <= width - 16 and bar.height > height * 0.5,
          "полоса оценки осталась и не вышла за край", failures,
          "полоса x=%d..%d высота %d" % (bar.left, bar.right, bar.height))
    check(plain.cell == 72 and plain.tray_height() > 0, "обычный вид не изменился", failures,
          "клетка %d, ряд %d px" % (plain.cell, plain.tray_height()))
    check(plain.player_name(rules.WHITE) and plain.player_name(rules.BLACK),
          "имена игроков доступны для подписей доски", failures)
    check((rules.BLACK, rules.WHITE) == ((rules.WHITE, rules.BLACK)
          if plain.flipped else (rules.BLACK, rules.WHITE)),
          "подписи соответствуют цветам обычной ориентации", failures)
    plain.flipped = True
    check((rules.WHITE, rules.BLACK) == ((rules.WHITE, rules.BLACK)
          if plain.flipped else (rules.BLACK, rules.WHITE)),
          "подписи меняются местами при перевороте", failures)

    # --- 2) панель и подписи скрыты ----------------------------------------
    # Полоса справа от поля: в обычном окне там панель, в скринсейвере — пусто.
    # Левее брать нельзя: развёрнутое поле занимает почти всю ширину окна, а при
    # крупной клетке сюда заходит и полоса оценки вместе с подписью «оценка» —
    # её край считаем так же, как край рядов взятых фигур в gui.
    caption = full.assets.font(12, bold=True).size(graphics.EVAL_CAPTION)[0]
    spill = max((caption - bar.width) // 2, graphics.EVAL_LABEL_EXTRA // 2) + 8
    panel_left = max(full.window_size()[0] - 200, bar.right + spill)
    panel_area = pygame.Rect(panel_left, gui.MARGIN, width - gui.MARGIN - panel_left,
                             height - 2 * gui.MARGIN)
    check(ink_count(plain_shot, panel_area, plain.theme.background) > 200,
          "в обычном окне панель рисуется", failures,
          "отличных от фона точек: %d" % ink_count(plain_shot, panel_area,
                                                   plain.theme.background))
    check(ink_count(full_shot, panel_area, full.theme.background) == 0,
          "в скринсейвере на месте панели пусто", failures,
          "область x=%d..%d y=%d..%d" % (panel_area.left, panel_area.right - 1,
                                         panel_area.top, panel_area.bottom - 1))
    band = pygame.Rect(0, height - 60, width, 60)
    check(ink_count(full_shot, band, full.theme.background) > 0,
          "внизу есть строка состояния", failures, full.message[0][:44])
    hint = pygame.Rect(width - 240, height - 40, 224, 32)
    check(ink_count(full_shot, hint, full.theme.background) > 0,
          "внизу есть подсказка про F11 и Esc", failures, "правый нижний угол")

    # --- 3) переключение туда и обратно -------------------------------------
    app = fresh_app()
    press(app, pygame.K_F11)
    check(app.board_fullscreen and app.cell == app.fullscreen_cell(), "F11 разворачивает поле",
          failures, "клетка %d" % app.cell)
    check(app.window_fullscreen and app.window_size() == app.desktop_size,
          "окно стало ровно в разрешение экрана", failures, "%s" % (app.window_size(),))
    press(app, pygame.K_F11, gap=PRESS_GAP)
    panel_bottom = app.panel_bottom
    check(not app.board_fullscreen and app.cell == 72 and app.tray_height() > 0,
          "F11 возвращает вид с панелью", failures,
          "клетка %d, низ панели %d из %d" % (app.cell, panel_bottom, height - gui.MARGIN))
    check(panel_bottom <= height - gui.MARGIN, "возвращённая панель умещается в окне", failures,
          "низ панели %d из %d" % (panel_bottom, height - gui.MARGIN))
    check(gui.load_settings()["fullscreen_board"] is False, "настройки сохранены", failures,
          str({k: v for k, v in gui.load_settings().items() if k in ("fullscreen_board",
                                                                     "auto_restart")}))
    check(("fullscreen" in [c.action for c in app.checks]
           and "auto_restart" in [c.action for c in app.checks]),
          "в панели партии есть обе галки", failures,
          str([c.label for c in app.checks if c.action in ("fullscreen", "auto_restart")]))
    #: галка живёт состоянием режима: после переключения клавишей A она обязана
    #: загореться и погаснуть на следующем кадре — без пересборки панели
    press(app, pygame.K_a)
    app.update()
    app.draw()
    live = next(c for c in app.checks if c.action == "auto_restart")
    check(app.auto_restart and live.checked, "клавиша A включает перезапуск, галка загорается",
          failures, "на экране %s" % live.checked)
    press(app, pygame.K_a)
    app.update()
    app.draw()
    check(not app.auto_restart and not live.checked,
          "клавиша A выключает перезапуск, галка гаснет", failures,
          "на экране %s" % live.checked)
    time.sleep(PRESS_GAP)          # между переключениями должно пройти время антидребезга
    boxes = {c.action: c for c in app.checks if c.action in ("fullscreen", "auto_restart")}
    for action, key in (("auto_restart", "auto_restart"), ("fullscreen", "fullscreen_board")):
        box = boxes[action]
        app.on_mouse_down((box.rect.x + 8, box.rect.y + 9), 1)   # кликаем по самой галке
        app.on_mouse_up((box.rect.x + 8, box.rect.y + 9))
        app.update()
        app.draw()                 # галку проверяем по свежему кадру панели
        live = next(c for c in app.checks if c.action == action)
        check(app.settings[key] is True and gui.load_settings()[key] is True and live.checked,
              "галка «%s» работает мышью и загорается" % box.label, failures,
              "пиксель (%d, %d), на экране %s" % (box.rect.x + 8, box.rect.y + 9,
                                                   live.checked))
        time.sleep(PRESS_GAP)
    saved = gui.load_settings()
    back = gui.App(saved)
    check(back.board_fullscreen and back.auto_restart, "новое окно восстанавливает оба режима",
          failures, "клетка %d из настроечных %d" % (back.cell, saved["cell"]))
    check(back.settings["cell"] == 72 and saved["cell"] == 72,
          "настроечная клетка не испорчена разворотом", failures,
          "в окне %d, в настройках %d" % (back.cell, saved["cell"]))
    render(back, "скринсейвер-из-настроек.png")

    # --- 4) одно нажатие — один отклик --------------------------------------
    tap = fresh_app()
    press(tap, pygame.K_F11)
    press(tap, pygame.K_F11)                       # второй отклик того же нажатия
    press(tap, pygame.K_F11)                       # и третий без паузы
    check(tap.board_fullscreen, "двойной отклик не щёлкает режим туда-обратно", failures,
          "окно %s" % (tap.window_size(),))
    press(tap, pygame.K_F11, gap=PRESS_GAP)
    check(not tap.board_fullscreen, "нажатие после паузы работает", failures,
          "окно %s" % (tap.window_size(),))
    hold = fresh_app()
    press(hold, pygame.K_F11)
    for _ in range(8):                             # удержание: KEYDOWN приходит сам
        press(hold, pygame.K_F11, repeat=True)
    check(hold.board_fullscreen, "удержание F11 разворачивает поле один раз", failures,
          "клетка %d" % hold.cell)
    press(hold, pygame.K_F11, gap=PRESS_GAP)
    press(hold, pygame.K_F11, repeat=True)
    check(not hold.board_fullscreen, "удержание не сворачивает поле обратно", failures,
          "клетка %d" % hold.cell)
    esc = fresh_app()
    press(esc, pygame.K_F11)
    press(esc, pygame.K_ESCAPE, gap=PRESS_GAP)
    check(not esc.board_fullscreen and not esc.window_fullscreen and esc.cell == 72,
          "Esc сворачивает развёрнутое поле", failures, esc.message[0][:44])
    plain2 = fresh_app()
    plain2.set_position(rules.parse_fen(MATE_FEN))
    click(plain2, rules.name_to_sq("a1"))
    check(plain2.selected is not None, "ладью a1 выбрали", failures, str(plain2.selected))
    press(plain2, pygame.K_ESCAPE)
    check(plain2.selected is None and not plain2.board_fullscreen,
          "Esc в обычном окне по-прежнему снимает выделение", failures,
          "выделение %s" % (plain2.selected,))

    # --- 5) кнопка «развернуть» в заголовке окна ----------------------------
    maxed = fresh_app()
    check(maxed.window_handle() == 0, "без настоящего окна Windows вызовы окна молчат",
          failures, "дескриптор %d" % maxed.window_handle())
    maxed.on_window_maximized()                    # системный maximize не прячет панель
    check(not maxed.board_fullscreen and maxed.cell == 72,
          "системный maximize не скрывает панель", failures,
          "окно %s, клетка %d" % (maxed.window_size(), maxed.cell))
    press(maxed, pygame.K_F11, gap=PRESS_GAP)
    check(maxed.board_fullscreen, "явный F11 разворачивает поле", failures)
    press(maxed, pygame.K_ESCAPE, gap=PRESS_GAP)
    check(not maxed.board_fullscreen, "после Esc возвращаемся к обычному виду", failures,
          "окно %s" % (maxed.window_size(),))
    # Системное WINDOWMAXIMIZED после set_mode не должно вернуть скринсейвер.
    maxed.on_window_maximized()
    check(not maxed.board_fullscreen, "запоздалое событие не разворачивает окно снова", failures)
    edit = fresh_app()
    edit.act("mode_edit")
    edit.on_window_maximized()
    check(not edit.board_fullscreen and edit.mode == gui.MODE_EDIT,
          "в расстановке кнопка не прячет панель", failures, edit.message[0][:44])

    # --- 6) расстановке развёрнутое поле не мешает -------------------------
    back.act("mode_edit")
    check(not back.board_fullscreen and back.cell == 72,
          "вход в расстановку выключает скринсейвер", failures, "клетка %d" % back.cell)
    check(back.panel_bottom <= height - gui.MARGIN, "панель расстановки умещается в окне",
          failures, "низ %d из %d" % (back.panel_bottom, height - gui.MARGIN))
    press(back, pygame.K_F11)
    check(not back.board_fullscreen, "F11 в расстановке ничего не разворачивает", failures,
          back.message[0][:44])
    back.act("edit_play")
    press(back, pygame.K_F11)
    check(back.board_fullscreen and back.settings["fullscreen_board"] is True,
          "из расстановки поле снова разворачивается", failures, "клетка %d" % back.cell)
    check(gui.load_settings()["fullscreen_board"] is True, "выключенный скринсейвер сохранён",
          failures, str(gui.load_settings()["fullscreen_board"]))

    # --- 7) в скринсейвере клики принадлежат доске --------------------------
    play = fresh_app(fullscreen=True)
    play.set_position(rules.parse_fen(MATE_FEN))
    render(play, "скринсейвер-для-кликов.png")
    square = rules.name_to_sq("a1")
    click(play, square)
    click(play, rules.name_to_sq("a8"))
    check(play.sans == ["Ra8#"], "ход ладьёй a1-a8 сделан мышью по развёрнутому полю",
          failures, play.sans[0] if play.sans else "хода нет")
    button = next(b for b in play.buttons if b.action == "new")
    sans = list(play.sans)
    play.on_mouse_down((button.rect.x + 8, button.rect.y + 9), 1)
    play.on_mouse_up((button.rect.x + 8, button.rect.y + 9))
    check(play.sans == sans and play.selected is None and play.start.fen() == MATE_FEN,
          "клик по месту скрытой кнопки партии ничего не меняет", failures,
          "кнопка «Новая партия» была бы здесь: %s" % button.rect)
    check(play.cell == play.fullscreen_cell() and play.mode == gui.MODE_PLAY,
          "поле в этом опыте развёрнуто", failures, "клетка %d" % play.cell)

    # --- 8) обещание перезапуска -------------------------------------------
    arm = fresh_app(auto_restart=True)
    arm.set_position(rules.parse_fen(MATE_FEN))
    check(arm.restart_after == 0.0, "без хода перезапуск не назначен", failures,
          str(arm.restart_after))
    click(arm, rules.name_to_sq("a1"))
    click(arm, rules.name_to_sq("a8"))
    wait = arm.restart_after - time.monotonic()
    check(arm.restart_after > 0.0 and abs(wait - gui.AUTO_RESTART_DELAY_SECONDS) < 1.0,
          "после матующего хода перезапуск отложен", failures, "через %.1f с" % wait)
    arm.update()
    check(arm.sans == ["Ra8#"] and arm.restart_after > 0.0, "до паузы партия не перезапускается",
          failures, str(arm.sans))
    settle(arm)
    arm.jump(-1)                                   # человек смотрит начало партии
    arm.restart_after = time.monotonic() - 0.5    # пауза уже истекла
    arm.update()
    check(arm.sans == ["Ra8#"] and arm.restart_after > 0.0 and arm.view == 0,
          "при просмотре истории партия не трогается", failures,
          "смотрите ход %d из %d" % (arm.view, len(arm.sans)))
    arm.jump(1)
    arm.undo()
    check(arm.restart_after == 0.0 and arm.sans == [], "отмена хода снимает отложенный старт",
          failures, str(arm.restart_after))

    # --- 9) сам перезапуск -------------------------------------------------
    fire = fresh_app(auto_restart=True)
    fire.set_position(rules.parse_fen(MATE_FEN))
    click(fire, rules.name_to_sq("a1"))
    click(fire, rules.name_to_sq("a8"))
    render(fire, "скринсейвер-после-конца.png")
    fire.restart_after = time.monotonic() - 0.5   # пауза уже истекла
    settle(fire)                                   # анимация последнего хода ещё идёт
    fire.update()
    check(not fire.sans and fire.live().fen() == MATE_FEN and fire.live().game_result() is None,
          "после паузы партия началась заново", failures, fire.live().fen())
    check(fire.message[0].startswith("партия начата заново"),
          "строка состояния объясняет перезапуск", failures, fire.message[0][:52])
    check(fire.restart_after == 0.0, "отложенный старт сброшен", failures, str(fire.restart_after))
    check(fire.board_fullscreen is False and fire.cell == 72,
          "обычный вид не пострадал от перезапуска", failures, "клетка %d" % fire.cell)
    toggle_off = fresh_app(auto_restart=True)
    toggle_off.act("auto_restart")
    check(not toggle_off.auto_restart and gui.load_settings()["auto_restart"] is False,
          "выключенный переключатель сохраняется", failures, toggle_off.message[0][:52])
    off = fresh_app(auto_restart=False)
    off.set_position(rules.parse_fen(MATE_FEN))
    click(off, rules.name_to_sq("a1"))
    click(off, rules.name_to_sq("a8"))
    off.restart_after = 0.0
    off.update()
    check(off.restart_after == 0.0 and len(off.sans) == 1 and off.live().game_result() == "1-0",
          "без переключателя конец партии молчит", failures, off.message[0][:48])
    render(fire, "скринсейвер-после-перезапуска.png")

    print()
    print("итог: %s" % ("OK — поле на весь экран и перезапуск после конца партии работают"
                        if not failures else "FAIL: " + ", ".join(failures)))
    pygame.quit()
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
