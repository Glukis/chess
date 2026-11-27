# -*- coding: utf-8 -*-
"""gui.py — графический шахматный движок: Stockfish + произвольная расстановка.

Что умеет окно:
  * игра с Stockfish (человек за белых/чёрных, обе стороны за человеком или
    обе за движком) с выбором уровня силы и контроля по времени;
  * игра с языковой моделью через OpenAI-совместимый API (Strata, модуль llm):
    режимы «человек–модель», «модель–модель» и «Stockfish–модель»; адрес сервера
    задаётся в панели, имя модели называет сам сервер (/models), модель ходит по
    FEN без ограничения времени, а её обдумывание видно в списке ходов;
  * анализ: движок считает оценку и варианты, полоса оценки слева от доски;
  * режим расстановки: фигуры ставятся произвольно (палитра, перетаскивание,
    правый клик = стереть), задаётся очередь хода и права рокировки, FEN
    можно ввести или скопировать, позиция проверяется на пригодность для игры;
  * этюды: список награждённых этюдов (база arves.org, модуль studies) — любой
    этюд можно выбрать из списка, решить его против Stockfish и сверить свою
    линию с решением;
  * история ходов с переходом по ним, отмена хода, переворот доски, PGN/FEN.

Порядок кадров: update() (опрос движка, анимация, автоход) -> handle(events)
-> draw(). Движок никогда не блокирует окно: поиск асинхронный, результаты
считываются из очереди в engine.Stockfish.poll().

Запуск:  py chess-py/gui.py   (или двойной клик по Шахматы.pyw)
"""

from __future__ import annotations

import ctypes
import json
import os
import pathlib
import queue
import sys
import threading
import time
from typing import Callable, Iterable
import tkinter as tk
from tkinter import ttk

import pygame

import engine
import graphics
import llm
import rules
import sounds
import studies

PROJECT_DIR = pathlib.Path(__file__).resolve().parent
SETTINGS_FILE = PROJECT_DIR / "настройки.json"

WINDOW_W = 1240
#: высота окна с запасом под полосы подписей игроков у краёв доски:
#: ряды взятых фигур и имена не должны перекрывать друг друга
WINDOW_H = 880
MARGIN = 18
#: сколько ширины отведено заголовку «Шахматы · …»: дальше начинается строка с ФЕН
TITLE_WIDTH = 320
#: сколько высоты панели отводится списку ходов: прежные 216 пикселя плюс прибавка
#: к высоте окна, чтобы новые ряды панели не укорачивали список
MOVELIST_BUDGET = 266
WINDOW_TITLE = "Шахматы — Stockfish и произвольная расстановка"

#: стили окна Windows: pygame делает окно фиксированного размера, и Windows держит
#: кнопку «развернуть» в заголовке серой — нажатие на неё ничего не делает
GWL_STYLE = -16                  # какой показатель стиля читать/писать у окна
WS_MAXIMIZEBOX = 0x00010000      # та самая кнопка «развернуть»
SW_RESTORE = 9                   # ShowWindow: вернуть окну его обычный размер
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020        # пересчитать рамку окна после смены стиля

MODE_PLAY = "play"
MODE_EDIT = "edit"

#: кто может вести сторону партии
ROLE_HUMAN = "human"
ROLE_ENGINE = "engine"
ROLE_MODEL = "model"                 # старое значение, читается при миграции
ROLE_VARIANT1 = "variant1"
ROLE_VARIANT2 = "variant2"
ROLE_KEYS = (ROLE_HUMAN, ROLE_ENGINE, ROLE_VARIANT1, ROLE_VARIANT2)
MODEL_ROLES = (ROLE_MODEL, ROLE_VARIANT1, ROLE_VARIANT2)
#: как называть роль в ряду выбора и в заголовке окна
ROLE_LABELS = {ROLE_HUMAN: "человек", ROLE_ENGINE: "Stockfish",
               ROLE_VARIANT1: "модель 1", ROLE_VARIANT2: "модель 2",
               ROLE_MODEL: "модель 1"}
#: та же роль в форме «X против Y»
ROLE_VERSUS = {ROLE_HUMAN: "человека", ROLE_ENGINE: "Stockfish",
               ROLE_VARIANT1: "модели 1", ROLE_VARIANT2: "модели 2",
               ROLE_MODEL: "модели 1"}
#: старые режимы из сохранённых настроек → кто ведёт белые/чёрные
LEGACY_CONTROL_ROLES = {
    "white": (ROLE_HUMAN, ROLE_ENGINE),
    "black": (ROLE_ENGINE, ROLE_HUMAN),
    "both": (ROLE_HUMAN, ROLE_HUMAN),
    "engine": (ROLE_ENGINE, ROLE_ENGINE),
    "model_model": (ROLE_MODEL, ROLE_MODEL),
}
#: сколько раз повторить запрос хода после временной ошибки API или модели
MODEL_MOVE_ATTEMPTS = 2
#: если быстрые повторы не удались, новый круг попыток стартует через эту паузу;
#: круги идут, пока ход не отменят или сервер не ответит
MODEL_RETRY_PAUSE_S = 60.0

#: короткие подписи для переключателя силы (полные имена видны в строке информации)
LEVEL_SHORT = {
    "novice": "Новичок",
    "beginner": "Любитель",
    "club": "Клубный",
    "fms": "Разрядник",
    "cms": "КМС",
    "master": "Мастер",
    "gm": "ГМ",
    "full": "Без лимита",
}

DEFAULT_SETTINGS = {
    "stockfish_path": "",
    #: Fairy-Stockfish: он играет позиции, которые обычный шахматный движок не
    #: принимает (лишняя фигура, девять пешек). Пусто — искать сам.
    "fairy_path": "",
    "level": "club",
    #: время на ход, в миллисекундах; 0 — вариант «до кнопки»: движок думает без
    #: ограничения, пока не нажато «Ход движка»
    "movetime_ms": 900,
    "threads": 0,
    "hash_mb": 256,
    "multipv": 3,
    "theme": "classic",
    "cell": 72,
    #: кто ведёт каждую сторону: человек, Stockfish или модель.
    #: пусто — значит в настройках только старый общий режим (см. control ниже)
    "role_white": "",
    "role_black": "",
    #: устаревшее: один общий режим партии и цвет модели. Нужны, чтобы старые
    #: настройки не потерялись; новых значений окно уже не пишет
    "control": "white",
    "model_side": "black",
    #: режим знаков оценки ходов (!! ! !? ?! ? ??): движок размечает сыгранные ходы
    "marks": False,
    #: стрелки лучших ходов на доске: первый ход посчитанных вариантов полной силы
    "arrows": True,
    #: режим скринсейвера: игровое поле развёрнуто на весь экран, панель и подписи скрыты
    "fullscreen_board": False,
    #: после конца партии игра начинается заново — нужно, чтобы партия не останавливалась
    "auto_restart": False,
    #: звуки партии: стук фигуры, взятие, шах, превращение, конец и невозможный ход
    "sounds": True,
    #: игра с языковой моделью: общий адрес OpenAI-совместимого API (Strata), ключ и
    #: модель по умолчанию; имя сервер называет сам через GET <адрес>/models
    "llm_base_url": llm.DEFAULT_BASE_URL,
    "llm_api_key": llm.DEFAULT_API_KEY,
    #: ранее использованные пары URL/API KEY — они же серверы на выбор стороны
    "llm_profiles": [],
    "llm_model": "",
    #: какой сервер и какую модель выбрала каждая сторона;
    #: пусто — общий адрес и первая модель его сервера
    "llm_server_white": "",
    "llm_server_black": "",
    "llm_model_white": "",
    "llm_model_black": "",
    "llm_variant1_url": "",
    "llm_variant1_key": "",
    "llm_variant1_model": "",
    "llm_variant2_url": "",
    "llm_variant2_key": "",
    "llm_variant2_model": "",
}

#: где каждая сторона хранит свой сервер и свою модель
SERVER_KEYS = {rules.WHITE: "llm_server_white", rules.BLACK: "llm_server_black"}
MODEL_KEYS = {rules.WHITE: "llm_model_white", rules.BLACK: "llm_model_black"}


def server_tag(url: str) -> str:
    """Короткая подпись адреса для кнопки: хост с портом, без схемы и пути."""
    text = str(url or "").strip()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0] or "адрес не задан"


def roles_from_settings(settings: dict) -> dict[int, str]:
    """Кто ведёт каждую сторону.

    Новые настройки хранят роль каждого цвета: `role_white` и `role_black`.
    Старые хранили один общий режим `control` (а цвет модели — в `model_side`):
    по нему и восстанавливаем расклад, чтобы сохранённая партия не поменялась
    после обновления окна.
    """
    control = str(settings.get("control", "") or "")
    legacy = LEGACY_CONTROL_ROLES.get(control)
    if legacy is None and control in ("human_model", "engine_model"):
        #: модель держала сторону `model_side`, вторую — человек или Stockfish
        model_at = rules.WHITE if str(settings.get("model_side", "black")) == "white" \
            else rules.BLACK
        other = ROLE_HUMAN if control == "human_model" else ROLE_ENGINE
        legacy = tuple(ROLE_MODEL if color == model_at else other
                       for color in (rules.WHITE, rules.BLACK))
    if legacy is None:
        #: нового расклада и старого общего режима нет вовсе: человек против Stockfish
        legacy = (ROLE_HUMAN, ROLE_ENGINE)
    roles: dict[int, str] = {}
    for color, key in ((rules.WHITE, "role_white"), (rules.BLACK, "role_black")):
        value = str(settings.get(key, "") or "")
        if value == ROLE_MODEL:
            value = ROLE_VARIANT1
        if value in ROLE_KEYS:
            roles[color] = value
        else:
            #: роли ещё не выбирали — берём её из старого общего режима
            roles[color] = legacy[0 if color == rules.WHITE else 1]
    return roles


#: сколько секунд держим финальную позицию, прежде чем партия начнётся заново
AUTO_RESTART_DELAY_SECONDS = 8.0
#: антидребезг полноэкранного переключателя: второй отклик того же нажатия раньше
#: этого срока режим не щёлкает — иначе экран моргает туда-обратно
FULLSCREEN_DEBOUNCE_MS = 120
#: в режиме скринсейвера у нижнего края окна остаётся полоса под строку состояния
FULLSCREEN_NOTE_BAND = 30

#: варианты ресурсов движка в окне: число потоков не больше ядер машины
THREAD_CHOICES = (1, 2, 4, 8, 12, 16, 24, 32, 48)
#: типовые размеры транспозиционной таблицы, в мегабайтах
HASH_CHOICES_MB = (256, 1024, 2048, 4096)
#: сколько секунд ждём bestmove после того, как попросили движка закончить расчёт
BESTMOVE_AFTER_STOP_SECONDS = 12.0


def auto_threads() -> int:
    """Сколько потоков взять, если в настройках стоит 0 (автоматически)."""
    return max(1, min(4, os.cpu_count() or 1))


def threads_label(count: int) -> str:
    """Подпись вида «12 потоков» с правильным русским окончанием."""
    tail, tenth = count % 10, count % 100
    if 11 <= tenth <= 14:
        word = "потоков"
    elif tail == 1:
        word = "поток"
    elif tail in (2, 3, 4):
        word = "потока"
    else:
        word = "потоков"
    return "%d %s" % (count, word)


def thread_options(current: int) -> list[tuple[str, str]]:
    """Сегмент «потоки»: пять последних значений в пределах ядер плюс сохранённое."""
    cpus = max(1, os.cpu_count() or 1)
    values = [value for value in THREAD_CHOICES if value <= cpus]
    if int(current) > 0:
        values.append(max(1, min(cpus, int(current))))
    values = sorted(set(values))[-5:]
    return [(str(value), threads_label(value)) for value in values]


def hash_options(current: int) -> list[tuple[str, str]]:
    """Сегмент «таблицы»: типовые размеры плюс сохранённое значение, если оно необычное."""
    values = list(HASH_CHOICES_MB)
    if int(current) > 0:
        values.append(int(current))
    return [(str(value), "%d МБ" % value) for value in sorted(set(values))[:6]]


PALETTE_KINDS = ("K", "Q", "R", "B", "N", "P")
BRUSH_ERASE = "erase"          # стереть фигуру с клетки
BRUSH_COLOR = "color"          # поменять цвет фигуры на клетке
BRUSH_PICK = "pick"            # взять фигуру с клетки в щётку
BRUSH_TOOLS = (BRUSH_ERASE, BRUSH_COLOR, BRUSH_PICK)
#: короткие подписи кнопок инструментов и длинные имена для строки сообщений
TOOL_SHORT = {BRUSH_ERASE: "стереть", BRUSH_COLOR: "цвет", BRUSH_PICK: "щётка"}
TOOL_LABELS = {BRUSH_ERASE: "стереть фигуру", BRUSH_COLOR: "поменять цвет фигуры",
               BRUSH_PICK: "взять фигуру с клетки в щётку"}
#: щётка при входе в расстановку: белая пешка
DEFAULT_BRUSH = "P"

HOTKEYS = ("Esc — отмена · Space — анализ · U/↓ — назад · F — перевернуть · E — расстановка · "
           "S — этюды · M — знаки · B — стрелки · F11 — весь экран, Esc — назад · "
           "A — автоперезапуск")

#: подсказка в панели расстановки: как ставить, менять и удалять фигуры
SETUP_HINT = ("ЛКМ — поставить или заменить, перетащить — перенести, ПКМ — убрать, "
              "средняя кнопка — в щётку. Клавиши: K Q R B N P (Shift — чёрные), "
              "D или Delete — стереть, C — цвет, V — щётка.")

#: список этюдов поверх доски: высота строки и подпись внизу (берётся первый умещающийся вариант)
STUDY_ROW_HEIGHT = 22
STUDY_HINTS = ("клик по строке — взять этюд · Enter — взять · ↑↓ — выбор · колесо — страницы",
               "клик — взять этюд · ↑↓ — выбор · колесо — страницы",
               "клик — взять · ↑↓ — выбор · колесо — страницы",
               "выбор ↑↓ и колесо")
STUDY_SEARCH_HINT = "поиск: автор, год, конкурс, номер"


class ModelSettingsWindow:
    """Два независимых профиля сервер + API KEY + модель."""

    def __init__(self, app: "App") -> None:
        self.app = app
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        root = tk.Tk()
        root.title("Настройки моделей")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        profiles = [item for item in self.app.settings.get("llm_profiles", [])
                    if isinstance(item, dict) and str(item.get("url", "")).strip()]
        profile_urls = [str(item["url"]) for item in profiles]
        profile_keys = {str(item["url"]): str(item.get("key", "")) for item in profiles}
        values = {}
        widgets = {}
        model_combos = {}
        for variant, row in ((1, 0), (2, 9)):
            ttk.Label(frame, text="Модель %d" % variant).grid(row=row, column=0,
                                                                columnspan=2, sticky="w", pady=(0, 3))
            base = tk.StringVar(value=self.app.variant_address(variant))
            key = tk.StringVar(value=self.app.variant_key(variant))
            model = tk.StringVar(value=self.app.variant_model(variant))
            values[variant] = (base, key, model)
            ttk.Label(frame, text="Сервер запроса моделей").grid(row=row+1, column=0, columnspan=2, sticky="w")
            entry = ttk.Combobox(frame, textvariable=base, values=profile_urls, width=49)
            entry.grid(row=row+2, column=0, columnspan=2, pady=(2, 4), sticky="ew")
            widgets[variant] = entry
            ttk.Label(frame, text="API KEY").grid(row=row+3, column=0, sticky="w")
            ttk.Entry(frame, textvariable=key, width=36, show="*").grid(row=row+4, column=0, sticky="ew", pady=(2, 4))
            model_row = ttk.Frame(frame)
            model_row.grid(row=row+5, column=0, columnspan=2, sticky="ew")
            ttk.Label(model_row, text="Модель").pack(anchor="w")
            model_combo = ttk.Combobox(model_row, textvariable=model, values=(), width=46,
                                       state="readonly")
            model_combo.pack(fill="x", pady=(2, 0))
            model_combos[variant] = model_combo
            def bind_key(_event=None, b=base, k=key):
                k.set(profile_keys.get(b.get().strip(), k.get()))
            entry.bind("<<ComboboxSelected>>", bind_key)
        status = ttk.Label(frame, text="")
        status.grid(row=18, column=0, columnspan=2, sticky="w", pady=(4, 0))

        def discover(variant: int) -> None:
            base, key, model = values[variant]
            base_value = base.get().strip()
            key_value = key.get()
            status.configure(text="получаю список моделей для варианта %d…" % variant)
            def worker() -> None:
                try:
                    found = llm.list_models(base_value, key_value)
                    def done():
                        model_combos[variant].configure(values=found,
                                                        state="readonly" if found else "normal")
                        if found and model.get() not in found:
                            model.set(found[0])
                        status.configure(text="вариант %d: найдено моделей: %d" % (variant, len(found)))
                    root.after(0, done)
                except Exception as exc:
                    root.after(0, lambda: status.configure(text=str(exc)[:120]))
            threading.Thread(target=worker, daemon=True).start()

        for variant, row in ((1, 0), (2, 9)):
            ttk.Button(frame, text="Получить модели", command=lambda v=variant: discover(v)).grid(
                row=row+6, column=0, sticky="w", pady=(4, 4))

        def apply() -> None:
            result = {"variants": {str(v): {"base_url": values[v][0].get(),
                                              "api_key": values[v][1].get(),
                                              "model": values[v][2].get()}
                                    for v in (1, 2)}}
            self.app.model_settings_results.put(result)
            root.destroy()
        ttk.Button(frame, text="Сохранить", command=apply).grid(row=20, column=1, pady=6, sticky="e")
        widgets[1].focus_set()
        root.mainloop()

def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in settings:
                settings[key] = value
    return settings


def save_settings(settings: dict) -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    except OSError:
        pass


class App:
    """Главное окно: доска, панель движка и панель расстановки."""

    def __init__(self, settings: dict) -> None:
        self.settings = dict(DEFAULT_SETTINGS, **settings)
        # нули в настройках означают «как решит программа»: переводим в конкретные числа,
        # чтобы переключатели ресурсов в окне всегда показывали реальное положение дел.
        # Одно исключение — movetime_ms = 0: это вариант «до кнопки», движок думает без
        # ограничения времени, пока его не позовут кнопкой «Ход движка».
        if int(self.settings.get("threads", 0)) <= 0:
            self.settings["threads"] = auto_threads()
        if int(self.settings.get("hash_mb", 0)) <= 0:
            self.settings["hash_mb"] = DEFAULT_SETTINGS["hash_mb"]
        pygame.init()
        try:
            pygame.scrap.init()
            self.clipboard_ok = True
        except pygame.error:
            self.clipboard_ok = False
        #: звуки партии синтезируются на лету; не отвечал звук — банк молчит,
        #: но счётчики ведёт, и партия от отсутствия звука не ломается
        self.sounds = sounds.SoundBank(bool(self.settings.get("sounds", True)))
        pygame.display.set_caption(WINDOW_TITLE)
        pygame.key.set_repeat(420, 40)
        #: разрешение рабочего стола: по нему растягиваем окно в режим скринсейвера
        self.desktop_size = self.desktop_mode()
        self.screen = pygame.display.set_mode((WINDOW_W, WINDOW_H))
        self.allow_maximize_button()   # кнопка «развернуть» в заголовке = разворот поля

        self.theme = graphics.theme_by_key(self.settings["theme"])
        #: режим скринсейвера: игровое поле развёрнуто на весь экран, панель скрыта
        self.board_fullscreen = bool(self.settings.get("fullscreen_board", False))
        #: переведено ли само окно в полноэкранный режим (драйвер может это не уметь)
        self.window_fullscreen = False
        #: клавиши, которые держат сейчас: по ним видно автоповтор клавиатуры
        self.keys_held: set[int] = set()
        #: момент последнего переключения полноэкранного режима; заведомо в прошлом,
        #: чтобы первое переключение не выглядело повтором
        self.fullscreen_switch_at = 1 - FULLSCREEN_DEBOUNCE_MS
        #: после set_mode Windows/SDL может прислать запоздалое WINDOWMAXIMIZED;
        #: это служебное событие нельзя принять за новый клик по кнопке разворота
        self.fullscreen_transition_until = 0.0
        self.cell = self.board_cell()
        self.assets = graphics.Assets(self.theme)
        self.renderer = graphics.BoardRenderer(self.assets)
        #: спрайты фигур обоих размеров поля готовы заранее: новый размер стоит
        #: около 50 мс, и без этого первый кадр после разворота поля тормозит
        self.warm_pieces(self.cell)
        if self.desktop_size[1] > 0:
            self.warm_pieces(self.cell_for_height(self.desktop_size[1]))

        self.start = rules.Position.starting()
        self.positions: list[rules.Position] = [self.start.copy()]
        self.moves: list[rules.Move] = []
        self.sans: list[str] = []
        #: сколько секунд machine (движок или модель) думала над i-м полуходом;
        #: None — ход человека, его времени в списке нет
        self.move_times: list[float | None] = []
        self.view = 0
        self.flipped = False
        self.mode = MODE_PLAY
        #: партия не начинает автоматические ходы до нажатия кнопки «Старт»
        self.game_started = False
        #: кто ведёт каждую сторону: человек, Stockfish или модель
        self.roles: dict[int, str] = roles_from_settings(self.settings)
        #: устаревшие ключи прочитаны и больше не нужны: их место заняли роли сторон
        self.settings.pop("control", None)
        self.settings.pop("model_side", None)
        self.settings["role_white"] = self.roles[rules.WHITE]
        self.settings["role_black"] = self.roles[rules.BLACK]

        self.selected: int | None = None
        self.choices: dict[int, rules.Move] = {}
        self.drag: dict | None = None
        self.promotion: dict | None = None
        self.animation: dict | None = None
        self.hint_squares: tuple[int, ...] = ()
        self.message = ("Выберите фигуру или включите анализ.", "info")
        self.blocked: list[str] = []

        # состояние редактора позиции
        self.edit_board: list[str] = list(self.start.board)
        self.edit_white = True
        self.edit_castling = set(self.start.castling)
        self.brush: str = DEFAULT_BRUSH      # литера фигуры («P» — белые, «p» — чёрные) или инструмент
        self.edit_color = rules.color_of(self.brush)

        # движок
        self.engine: engine.Stockfish | None = None
        self.engine_error = ""
        self.engine_starting = False
        self.analyzing = False
        self.engine_task = ""          # "" | "move" | "analysis"
        self.auto_move_after = 0.0
        self.pending_action = ""
        self.search_deadline = 0.0
        self.refused: tuple[str, str] = ("", "")   # FEN + причина: её движок отверг
        self._last_eval_cp: int | None = None
        self._last_eval_mate: int | None = None
        self._last_eval_fen: str = ""      # позиция, к которой относится эта оценка
        self._last_eval_side: int = rules.WHITE   # кому ходил в той позиции
        self._last_eval_line = None              # исходная строка info этого поиска
        #: с какого момента считаем обдумывание текущего хода Stockfish
        #: (в списке ходов оно пишется рядом с самим ходом)
        self.engine_think_start = 0.0

        # языковая модель через OpenAI API (Strata): ответы приходят из фонового
        # потока в очередь; времени на обдумывание модели не отводим вовсе
        self.llm_models: list[str] = []          # имена, которые назвал общий сервер
        #: какие модели держит каждый из адресов (общий и серверы сторон)
        self.llm_models_by_server: dict[str, list[str]] = {}
        #: адреса, о которых уже спрашали и которые ответили отказом
        self.llm_servers_bad: set[str] = set()
        self.llm_model = str(self.settings.get("llm_model", "") or "")
        self.llm_model_white = str(self.settings.get("llm_model_white", "") or "")
        self.llm_model_black = str(self.settings.get("llm_model_black", "") or "")
        self.llm_error = ""                      # почему сервер не назвал модель
        self.llm_starting = False                # запрос /models уже в пути
        #: сервер назвал модели — строки выбора модели в панели обновим в следующем кадре
        self.panel_dirty = False
        self.model_task = ""                     # "" | "move": модель готовит ход
        self.model_attempt = 0                   # текущая попытка запроса хода модели
        #: круг «через минуту»: сколько таких кругов уже было по этому ходу
        self.model_retry_cycle = 0
        #: когда наступить следующая попытка после неудачи (0 — ожидания нет)
        self.model_retry_at = 0.0
        #: позиция, по которой ждём новой попытки
        self.model_retry_fen = ""
        self.model_epoch = 0                     # поздние ответы отменённых запросов
        self.model_think_start = 0.0             # с какого момента думаем сейчас
        self.model_think_side = rules.BLACK       # цвет текущего запроса модели
        self.model_think_model = ""               # модель текущего запроса
        #: адрес сервера, куда ушёл текущий запрос модели
        self.model_think_base = ""
        self.model_last_seconds = 0.0            # сколько модель думала над последним ходом
        self.model_refused: tuple[str, str] = ("", "")   # FEN + причина: модель не сыграла
        self.model_results: queue.Queue[dict] = queue.Queue()
        self.model_settings_results: queue.Queue[dict] = queue.Queue()
        self.model_settings_window: ModelSettingsWindow | None = None

        # знаки оценки сыгранных ходов (!! ! !? ?! ? ??)
        self.marks_on = bool(self.settings.get("marks", False))
        self.move_marks: list[str] = []          # знак i-го полухода ('' — знака нет)
        self.mark_notes: list[str] = []          # почему знак такой (пояснение движка)
        self.mark_jobs: list[dict] = []          # полуходы, которым ещё нужен расчёт
        self.mark_job: dict | None = None        # знак, ради которого движок думает сейчас
        #: снимки поисков: FEN → {"side": кому ходил, "lines": строки info}. Одна позиция
        #: закрывает «после» предыдущего хода и «до» следующего, поэтому повторных
        #: расчётов нет.
        self.mark_seen: dict[str, dict] = {}
        self.mark_last_ms = 0                    # сколько движок думал ради последнего знака
        #: ярлык знака на доске: прямоугольник у клетки походившей фигуры (None, если нет)
        self.mark_chip: pygame.Rect | None = None

        # стрелки лучших ходов на доске
        self.arrows_on = bool(self.settings.get("arrows", True))
        #: стрелки, нарисованные на последнем кадре (пусто, если их нет)
        self.board_arrows: list[graphics.BoardArrow] = []
        #: сколько раз просили досчитать позицию ради стрелок (FEN → число попыток)
        self.advice_tries: dict[str, int] = {}

        #: автоперезапуск: партия начнётся заново через несколько секунд после конца
        self.auto_restart = bool(self.settings.get("auto_restart", False))
        #: момент, когда наступить перезапуск (0 — ничего не назначено)
        self.restart_after = 0.0

        # взятые фигуры у краёв доски и перевес по материалу в пешках
        #: взятые к показанной позиции: индекс позиции → (какие белые, какие чёрные)
        self.captured_cache: dict[int, tuple[list[str], list[str]]] = {}
        #: ряды, нарисованные на последнем кадре: (верхний, нижний); None — ряда нет
        self.captured_rects: tuple[pygame.Rect | None, pygame.Rect | None] = (None, None)

        self.level_segment = None
        self.time_segment = None
        self.threads_segment = None
        self.hash_segment = None
        #: ряды «кто играет белыми» и «кто играет чёрными»
        self.role_segments: dict[int, graphics.Segmented] = {}
        #: кнопки выбора модели для тех сторон, которым назначена модель
        self.model_buttons: dict[int, graphics.Button] = {}
        self.edit_side_segment = None
        self.fen_field = None
        #: поле адреса OpenAI-совместимого API (появляется в панели режима партии)
        self.llm_field = None
        #: этюды: список поверх доски, активный этюд и сверка партии с решением
        self.study_pool: list[studies.Study] | None = None   # грузим при первом открытии
        self.study_error = ""
        self.study_open = False
        self.study_line_open = False
        self.study_field = None
        self.study_wish = None
        self.study_prev = None
        self.study_next = None
        self.study_wish_key = "any"
        self.study_items: list[studies.Study] = []
        self.study_window: list[studies.Study] = []
        self.study_rows: list[tuple[pygame.Rect, int]] = []
        #: рамка списка этюдов, закрытого нажатием мыши: следующий нажим внутрь неё —
        #: второй клик двойного нажатия, доске и панели он не принадлежит
        self.study_closed_rect: pygame.Rect | None = None
        self.study_first = 0
        self.study_pages = 0
        self.study_cursor = 0
        self.active_study: studies.Study | None = None
        self.study_match: studies.Match | None = None
        self.study_note = ""
        self.soft_problems: list[str] = []
        self._build_panel()
        #: какую модель держит сервер — узнаём сразу, чтобы к первому ходу модели
        #: имя уже было известно (отказ не мешает обычной игре с Stockfish)
        self.ensure_models()
        self.clock = pygame.time.Clock()
        self.running = True

    # ------------------------------------------------------------------
    # панель инструментов (перестраивается при смене режима)
    # ------------------------------------------------------------------
    def _panel_rect(self) -> pygame.Rect:
        view = self.board_view()
        # между рамкой доски и панелью умещаются полоса оценки и её подписи
        x = view.rect.right + self.frame_overhang() + 38
        return pygame.Rect(x, MARGIN, WINDOW_W - x - MARGIN, WINDOW_H - 2 * MARGIN)

    def _build_panel(self) -> None:
        panel = self._panel_rect()
        self.panel = panel
        x, width = panel.x, panel.width
        y = panel.y
        self.sections: list[graphics.Section] = []
        self.buttons: list[graphics.Button] = []
        self.segmenteds: list[graphics.Segmented] = []
        self.checks: list[graphics.Checkbox] = []
        self.icons: list[graphics.IconButton] = []
        self.info_rows: list[tuple[pygame.Rect, str]] = []
        #: поле адреса модели создаётся ниже, только в режиме партии
        self.llm_field = None
        #: ряды «кто играет» и кнопки выбора модели стороны — пересобираются ниже
        self.role_segments = {}
        self.model_buttons = {}

        def section(title: str) -> None:
            nonlocal y
            self.sections.append(graphics.Section(pygame.Rect(x, y, width, 18), title))
            y += 22

        def button_row(items: Iterable[tuple[str, str, str]], height: int = 26) -> None:
            nonlocal y
            items = list(items)
            gap = 6
            each = (width - gap * (len(items) - 1)) // max(1, len(items))
            for index, (action, label, kind) in enumerate(items):
                rect = pygame.Rect(x + index * (each + gap), y, each, height)
                self.buttons.append(graphics.Button(rect, label, action, danger=(kind == "danger")))
            y += height + 8

        def segmented(key: str, options: list[tuple[str, str]], height: int = 26) -> graphics.Segmented:
            nonlocal y
            widget = graphics.Segmented(pygame.Rect(x, y, width, height), options, 0, key)
            self.segmenteds.append(widget)
            y += height + 6
            return widget

        # --- движок ---------------------------------------------------
        section("Движок и сила игры")
        self.level_segment = segmented("level",
                                       [(lvl.key, LEVEL_SHORT.get(lvl.key, lvl.name))
                                        for lvl in engine.LEVELS])
        self.level_segment.set_value(self.settings["level"])
        time_options = [(str(ms), label) for label, ms in engine.TIME_PRESETS]
        self.time_segment = segmented("time", time_options)
        preset = next((i for i, (_, ms) in enumerate(engine.TIME_PRESETS)
                       if ms == int(self.settings["movetime_ms"])), 2)
        self.time_segment.selected = preset

        # ресурсы движка: ядра и память таблиц меняются прямо в окне
        self.threads_segment = segmented("threads", thread_options(self.settings["threads"]))
        self.threads_segment.set_value(str(int(self.settings["threads"])))
        self.hash_segment = segmented("hash", hash_options(self.settings["hash_mb"]))
        self.hash_segment.set_value(str(int(self.settings["hash_mb"])))

        button_row([("analyze", "Анализ", "toggle"), ("engine_move", "Ход движка", ""),
                    ("hint", "Подсказка", ""), ("stop", "Старт", "primary")])

        #: строка чекбоксов, не влезшая в одну строку панели (учитывается ниже)
        extra_rows = 0
        if self.mode == MODE_PLAY:
            #: два режима на доске: знаки у походившей фигуры и стрелки лучших ходов.
            #: в широкой панели оба чекбокса стоят в одной строке, в узкой — друг под
            #: другом, чтобы подписи не обрезались
            marks_label = "знаки ходов (!!  !  !?  ?!  ?  ??)"
            arrows_label = "стрелки лучших ходов"
            if width >= 462:
                self.checks.append(graphics.Checkbox(pygame.Rect(x, y, 300, 18),
                                                     marks_label, self.marks_on, "marks"))
                self.checks.append(graphics.Checkbox(pygame.Rect(x + 306, y, width - 306, 18),
                                                     arrows_label, self.arrows_on, "arrows"))
            else:
                self.checks.append(graphics.Checkbox(pygame.Rect(x, y, width, 18),
                                                     marks_label, self.marks_on, "marks"))
                self.checks.append(graphics.Checkbox(pygame.Rect(x, y + 22, width, 18),
                                                     arrows_label, self.arrows_on, "arrows"))
                extra_rows = 22
            y += 18 + 4 + extra_rows

        # в расстановке строки о движке почти не нужны, а место нужно инструментам
        for _ in range(2 if self.mode == MODE_EDIT else 5):
            self.info_rows.append((pygame.Rect(x, y, width, 20), ""))
            y += 20
        y += 4

        # --- кто играет ------------------------------------------------
        #: за каждую сторону играет кто-то один: человек, Stockfish или модель;
        #: какую именно модель — выбирается там же, кнопкой под списком
        section("Кто играет")
        for color in (rules.WHITE, rules.BLACK):
            who = "белые" if color == rules.WHITE else "чёрные"
            widget = segmented("role_" + ("white" if color == rules.WHITE else "black"),
                               [(key, "%s · %s" % (who, ROLE_LABELS[key])) for key in (ROLE_HUMAN, ROLE_ENGINE, ROLE_VARIANT1, ROLE_VARIANT2)])
            widget.set_value(self.roles[color])
            self.role_segments[color] = widget

        # --- партия ----------------------------------------------------
        section("Партия")
        button_row([("new", "Новая партия", ""), ("undo", "Отменить ход", ""),
                    ("flip", "Перевернуть", ""), ("mode_edit", "Расстановка", "")])
        button_row([("prev", "< раньше", ""), ("next", "позже >", ""),
                    ("copy_pgn", "PGN в буфер", ""), ("copy_fen", "FEN в буфер", "")])
        if self.mode == MODE_PLAY:
            #: переключатели партии: поле на весь экран (скринсейвер) и перезапуск после
            #: её конца — в две колонки, в узкой панели друг под другом, чтобы подписи
            #: не обрезались; третьим под ними встанет переключатель звуков
            screen_label = "поле на весь экран (F11)"
            restart_label = "перезапуск после конца (A)"
            narrow = width < 462
            if not narrow:
                self.checks.append(graphics.Checkbox(pygame.Rect(x, y, 300, 18),
                                                     screen_label, self.board_fullscreen,
                                                     "fullscreen"))
                self.checks.append(graphics.Checkbox(pygame.Rect(x + 306, y, width - 306, 18),
                                                     restart_label, self.auto_restart,
                                                     "auto_restart"))
            else:
                self.checks.append(graphics.Checkbox(pygame.Rect(x, y, width, 18),
                                                     screen_label, self.board_fullscreen,
                                                     "fullscreen"))
                self.checks.append(graphics.Checkbox(pygame.Rect(x, y + 22, width, 18),
                                                     restart_label, self.auto_restart,
                                                     "auto_restart"))
                extra_rows += 22
            y += 18 + 4 + (22 if narrow else 0)
            #: звуки — отдельной строкой: они про уши, а не про раскладку поля,
            #: и в узкой панели подпись их не должна обрезаться
            self.checks.append(graphics.Checkbox(pygame.Rect(x, y, min(300, width), 18),
                                                 "звуки партии", self.sounds.enabled,
                                                 "sounds"))
            y += 18 + 4
        if self.mode == MODE_PLAY and self.active_study is not None:
            # строка появляется, только когда взят этюд: обычные партии не меняются
            button_row([("study_hint", "Ход этюда", "primary"),
                        ("study_line", "Решение этюда", ""),
                        ("study_off", "Снять этюд", "danger")])
        # --- модели ---------------------------------------------------------
        if self.mode == MODE_PLAY:
            section("Модели · OpenAI API")
            self.buttons.append(graphics.Button(pygame.Rect(x, y, width, 28),
                                                "настройка моделей", "llm_models"))
            y += 34
            for color in (rules.WHITE, rules.BLACK):
                role = self.roles[color]
                if role not in (ROLE_VARIANT1, ROLE_VARIANT2):
                    continue
                variant = 2 if role == ROLE_VARIANT2 else 1
                who = "белых" if color == rules.WHITE else "чёрных"
                name = llm.engine_name(self.variant_model(variant)) or "модель не задана"
                self.info_rows.append((pygame.Rect(x, y, width, 20),
                                       "%s · вариант %d · %s" % (who, variant, name)))
                y += 22
        self.movelist_top = y
        # в режиме игры под список ходов отдаём свободную нижнюю часть панели,
        # в расстановке списка нет — там нужны инструменты и подсказка;
        # 56 пикселей выше отдал блоку модели, 22 — заголовку «Кто играет»,
        # по 32 — второму ряду этого блока и каждой строке выбора модели.
        # сам запас считаем от высоты окна: панель выросла, а список ходов
        # от этого укорачиваться не должен (панель обязана умещаться в окно)
        model_rows = 56 + 22 + 32 * (len(self.role_segments) - 1) \
            + 32 * len(self.model_buttons)
        self.movelist_height = 0 if self.mode == MODE_EDIT \
            else max(48, MOVELIST_BUDGET - extra_rows - model_rows)
        y += self.movelist_height + (0 if self.mode == MODE_EDIT else 6)

        # --- позиция ---------------------------------------------------
        section("Позиция (FEN) · Ctrl+V — вставить")
        study_width = 88
        fen_width = width - study_width - 6
        self.fen_field = graphics.TextField(pygame.Rect(x, y, fen_width, 28),
                                            placeholder="введите FEN и нажмите Enter",
                                            action="load_fen", assets=self.assets)
        #: кнопка списка этюдов стоит рядом с полем FEN и не отнимает высоту панели
        self.buttons.append(graphics.Button(pygame.Rect(x + fen_width + 6, y, study_width, 28),
                                            "Этюды…", "study_open",
                                            active=self.active_study is not None))
        y += 28 + 6
        self.fen_field.set_value(self.current_fen())

        # --- расстановка -----------------------------------------------
        if self.mode == MODE_EDIT:
            section("Расстановка фигур")
            self.edit_side_segment = segmented("edit_side",
                                               [("white", "Ходят белые"),
                                                ("black", "Ходят чёрные")])
            self.edit_side_segment.set_value("white" if self.edit_white else "black")

            size = 38
            gap = 5
            icon_height = size + 16

            def icon_row(row_y: int, color: int, tools: tuple[str, ...]) -> int:
                """Ряд миниатюр всех фигур одного цвета и кнопки инструментов."""
                items: list[tuple[str, str, pygame.Surface | None]] = []
                for kind in PALETTE_KINDS:
                    items.append((rules.piece_letter(kind, color), graphics.KIND_LETTER[kind],
                                  self.assets.piece(kind, color, size)))
                for tool in tools:
                    items.append((tool, TOOL_SHORT[tool], None))
                each = (width - gap * (len(items) - 1)) // len(items)
                for index, (action, label, sprite) in enumerate(items):
                    rect = pygame.Rect(x + index * (each + gap), row_y, each, icon_height)
                    self.icons.append(graphics.IconButton(rect, "brush:" + action, label, sprite,
                                                          active=self.brush == action))
                return row_y + icon_height + 6

            # первый ряд — белые фигуры и удаление, второй — чёрные, смена цвета и «щётка»
            y = icon_row(y, rules.WHITE, (BRUSH_ERASE,))
            y = icon_row(y, rules.BLACK, (BRUSH_COLOR, BRUSH_PICK))

            button_row([("edit_start", "Начальная позиция", ""), ("edit_clear", "Очистить доску", ""),
                        ("edit_mirror", "Зеркально", "")])
            check_y = y
            labels = [("WK", "рокировка белых K"), ("WQ", "рокировка белых Q"),
                      ("BK", "рокировка чёрных k"), ("BQ", "рокировка чёрных q")]
            half = width // 2
            for index, (tag, label) in enumerate(labels):
                rect = pygame.Rect(x + (index % 2) * half, check_y + (index // 2) * 20,
                                   half - 8, 18)
                self.checks.append(graphics.Checkbox(rect, label, tag in self.edit_castling,
                                                     "castle:" + tag))
            y = check_y + 2 * 20 + 6
            button_row([("edit_play", "Играть эту позицию", "primary")])
            self.setup_note_top = y
            # строка о позиции и подсказка про инструменты: запас считаем по
            # фактической ширине панели, чтобы текст не залезал за край окна
            hint_font = self.assets.font(13, bold=True)
            lines = graphics.wrap_lines(hint_font, SETUP_HINT, width, 3)
            self.setup_hint_lines = len(lines)
            y += 20 + self.setup_hint_lines * hint_font.get_linesize() + 4

        self.panel_bottom = y

    # ------------------------------------------------------------------
    # позиция и партия
    # ------------------------------------------------------------------
    def live(self) -> rules.Position:
        return self.positions[-1]

    def shown(self) -> rules.Position:
        if self.mode == MODE_EDIT:
            return self.edit_position()
        return self.positions[self.view]

    def at_live(self) -> bool:
        return self.mode == MODE_PLAY and self.view == len(self.positions) - 1

    def current_fen(self) -> str:
        if self.mode == MODE_EDIT:
            return self.edit_position().fen()
        return self.positions[self.view].fen()

    def edit_position(self) -> rules.Position:
        return rules.Position(list(self.edit_board), self.edit_white,
                              frozenset(self.edit_castling), None, 0, 1)

    def set_position(self, position: rules.Position, *, preserve_start: bool = False) -> None:
        """Сбросить партию и начать с новой позиции."""
        self.positions = [position.copy()]
        if not preserve_start:
            self.start = position.copy()
        self.moves = []
        self.sans = []
        self.move_times = []
        self.view = 0
        self.clear_selection()
        self.hint_squares = ()
        self.promotion = None
        self.animation = None
        self._last_eval_cp = None
        self._last_eval_mate = None
        self._last_eval_fen = ""
        self._last_eval_side = rules.WHITE
        self._last_eval_line = None
        self._reset_marks()
        self.restart_after = 0.0        # новая партия — отложенный перезапуск не нужен
        self._sync_fen_field()
        self._refresh_legality()
        self.engine_restart()
        if self.analyzing:
            self._start_analysis()

    def captured_kinds(self, index: int | None = None) -> tuple[list[str], list[str]]:
        """Фигуры, снятые с доски к показанной позиции: (какие у белых, какие у чёрных).

        Считаем по ходам партии, а не по разнице с начальным набором: так верно
        выходит и взятие на проходе, и превращение (пешка, ставшая ферзём, взятой
        не считается). Результат держим в кэше по индексу позиции — кадр рисуется
        часто, а история ходов меняется редко.
        """
        if self.mode != MODE_PLAY:
            return [], []
        index = max(0, min(self.view if index is None else index, len(self.moves)))
        cached = self.captured_cache.get(index)
        if cached is not None:
            return cached
        lost = {rules.WHITE: [], rules.BLACK: []}
        for step in range(index):
            letter = self.positions[step].captured_of(self.moves[step])
            if letter:
                lost[rules.color_of(letter)].append(rules.kind_of(letter))
        result = (lost[rules.WHITE], lost[rules.BLACK])
        self.captured_cache[index] = result
        return result

    def tray_colors(self) -> tuple[int, int]:
        """Какого цвета фигурки стоят в верхнем и нижнем рядах (цвет взятой фигуры).

        Ряд относится к краю того, кто эти фигуры и взял: на не перевёрнутой доске чёрные
        стоят сверху, поэтому в верхнем ряду лежат белые фигурки — то, что потеряли белые,
        а в нижнем чёрные — то, что потеряли чёрные; при перевороте ряды меняются местами.
        """
        if self.flipped:
            return rules.BLACK, rules.WHITE
        return rules.WHITE, rules.BLACK

    def variant_for_side(self, color: int) -> int:
        return 2 if self.role(color) == ROLE_VARIANT2 else 1

    def variant_address(self, variant: int) -> str:
        value = self.settings.get("llm_variant%d_url" % variant, "")
        return llm.normalize_base(value or (self.settings.get("llm_base_url") if variant == 1 else ""))

    def variant_key(self, variant: int) -> str:
        value = self.settings.get("llm_variant%d_key" % variant, "")
        return str(value or (self.settings.get("llm_api_key") if variant == 1 else ""))

    def variant_model(self, variant: int) -> str:
        return str(self.settings.get("llm_variant%d_model" % variant, "") or "")

    def model_for_side(self, color: int) -> str:
        """Модель назначенного варианта."""
        variant = self.variant_for_side(color)
        selected = self.variant_model(variant)
        models = self.models_of(self.variant_address(variant))
        return selected if selected else (models[0] if models else "")

    def player_name(self, color: int) -> str:
        """Кто играл эту сторону — для заголовков PGN."""
        if not self.engine_plays(color):
            return "человек"
        if self.side_is_model(color):
            model = self.model_for_side(color)
            return "модель " + llm.engine_name(model) if model else "модель"
        return self.engine.engine_name() if self.engine is not None else "Stockfish"

    def pgn_text(self) -> str:
        return self.start.to_pgn(self.sans, self.result_or_running(),
                                 {"White": self.player_name(rules.WHITE),
                                  "Black": self.player_name(rules.BLACK),
                                  "FEN": self.start.fen(), "SetUp": "1"}, self.move_marks)

    def result_or_running(self) -> str:
        result = self.live().game_result()
        return result if result else "*"

    def role(self, color: int) -> str:
        """Кто ведёт эту сторону: человек, Stockfish или модель."""
        return self.roles.get(color, ROLE_HUMAN)

    def side_is_model(self, color: int) -> bool:
        """Играет ли эту сторону языковая модель (OpenAI API, модуль llm)."""
        return self.role(color) in (ROLE_VARIANT1, ROLE_VARIANT2, ROLE_MODEL)

    def engine_plays(self, color: int) -> bool:
        """Ходит ли за эту сторону машина — Stockfish или модель: руками не водим."""
        return self.role(color) != ROLE_HUMAN

    def human_plays(self, color: int) -> bool:
        return self.role(color) == ROLE_HUMAN

    def both_machine(self) -> bool:
        """Обе стороны у машин: между ходами держим короткую паузу,
        чтобы доска не щёлкала двумя фигурами в одном кадре."""
        return self.engine_plays(rules.WHITE) and self.engine_plays(rules.BLACK)

    def uses_model(self) -> bool:
        """Хоть одной стороне доверена модель: панели нужны строки об API."""
        return self.side_is_model(rules.WHITE) or self.side_is_model(rules.BLACK)

    def control_label(self) -> str:
        """Текущий расклад человеческими словами — для заголовка и сообщений."""
        white, black = self.role(rules.WHITE), self.role(rules.BLACK)
        if white == ROLE_HUMAN and black == ROLE_HUMAN:
            return "разбор позиции"
        if white == ROLE_ENGINE and black == ROLE_ENGINE:
            return "игра с Stockfish"
        return "%s против %s" % (ROLE_LABELS[white], ROLE_VERSUS[black])

    def _save_roles(self) -> None:
        self.settings["role_white"] = self.roles[rules.WHITE]
        self.settings["role_black"] = self.roles[rules.BLACK]
        save_settings(self.settings)

    def _after_roles_changed(self) -> None:
        """Стороны поменялись: незавершённые ходы снимает, панель пересобирает."""
        self.clear_selection()
        self.pending_action = ""
        self.cancel_model_move()        # прежняя сторона не доигрывает за новую
        #: панель пересобираем: у стороны с моделью появляется строка её выбора
        self._build_panel()
        if self.both_machine():
            self.auto_move_after = time.monotonic()
        #: новой модельной стороне может понадобиться свой сервер — спросим его модели
        self.ensure_side_models()

    def set_role(self, color: int, value: str) -> None:
        """Сменить, кто ведёт одну сторону: снять её незавершённый ход и объяснить выбор."""
        if value not in ROLE_KEYS or self.role(color) == value:
            return
        self.roles[color] = value
        self._save_roles()
        self._after_roles_changed()
        who = "белых" if color == rules.WHITE else "чёрных"
        reason = self.engine_idle_reason()
        self.set_message("за %s теперь %s%s" % (who, ROLE_LABELS[value],
                                                ((" — " + reason) if reason else "")), "info")

    def set_roles(self, white: str, black: str) -> None:
        """Назначить, кто ведёт обе стороны сразу: этюд, разбор или старый расклад."""
        white = white if white in ROLE_KEYS else ROLE_HUMAN
        black = black if black in ROLE_KEYS else ROLE_HUMAN
        if (self.roles[rules.WHITE], self.roles[rules.BLACK]) == (white, black):
            return
        self.roles[rules.WHITE] = white
        self.roles[rules.BLACK] = black
        self._save_roles()
        self._after_roles_changed()

    def cycle_model(self, color: int) -> None:
        """Выбрать стороне следующую модель её сервера.

        Сервер чаще всего держит не одну модель, а сервера у сторон могут быть
        разные: список берётся именно того адреса, который выбрала сторона.
        """
        base = self.llm_address(color)
        models = self.models_of(base)
        if not models:
            self.llm_servers_bad.discard(base)
            self.ensure_models(force=True)
            self.ensure_side_models()
            self.set_message("сервер %s ещё не назвал модели — спрашиваю список снова"
                             % server_tag(base), "info")
            return
        if len(models) == 1:
            self.set_message("на сервере %s одна модель: %s"
                             % (server_tag(base), llm.engine_name(models[0])), "info")
            return
        try:
            index = models.index(self.model_for_side(color))
        except ValueError:
            index = -1
        chosen = models[(index + 1) % len(models)]
        self.set_side_model(color, chosen)
        who = "белых" if color == rules.WHITE else "чёрных"
        self.set_message("модель %s: %s · сервер %s"
                         % (who, llm.engine_name(chosen), server_tag(base)), "good")

    def set_side_model(self, color: int, model: str) -> None:
        """Запомнить, какую модель выбрала сторона."""
        if color == rules.WHITE:
            self.llm_model_white = model
        else:
            self.llm_model_black = model
        self.settings[MODEL_KEYS[color]] = model
        save_settings(self.settings)
        self._build_panel()              # подпись кнопки показывает новый выбор

    def cycle_server(self, color: int) -> None:
        """Выбрать стороне следующий сохранённый сервер: локальный, облачный — какой есть.

        Так за белых можно посадить модель с домашнего сервера, а за чёрных —
        модель из облака: адрес и ключ берутся из профиля выбранного сервера.
        """
        bases = self.known_servers()
        if len(bases) < 2:
            self.set_message("адрес сохранён в одном экземпляре: добавьте второй "
                             "в «настройки модели…»", "info")
            return
        current = self.llm_address(color)
        index = bases.index(current) if current in bases else -1
        chosen = bases[(index + 1) % len(bases)]
        self.settings[SERVER_KEYS[color]] = chosen
        #: модель прежнего сервера новому не принадлежит — сторона возьмёт первую свою
        self.set_side_model(color, "")
        self.ensure_side_models()
        who = "белых" if color == rules.WHITE else "чёрных"
        self.set_message("сервер %s: %s" % (who, server_tag(chosen)), "good")

    def finish_phrase(self, pos: rules.Position) -> str:
        """Чем именно окончена позиция — человеческими словами."""
        if pos.is_checkmate():
            return "мат"
        if pos.is_repetition_draw():
            return "троекратное повторение позиции"
        if pos.is_stalemate():
            return "пат"
        if pos.is_insufficient_material():
            return "мало материала для мата"
        if pos.halfmove >= 100:
            return "пятьдесят ходов без взятий и пешек"
        return "партия окончена"

    def engine_idle_reason(self) -> str:
        """Почему движок не делает ход сам; пусто — значит ходит или сейчас пойдёт.

        После ручной расстановки движок часто молчит «непонятно из-за чего»: то ли
        очередь хода не того цвета, то ли позиция уже пат. Этот текст как раз про то.
        """
        if self.mode != MODE_PLAY:
            return ""
        pos = self.live()
        if self.refused[0] == pos.fen():
            return self.refused[1]
        if self.model_refused[0] == pos.fen():
            return self.model_refused[1]
        if self.blocked:
            return "позиция нелегальна: " + self.blocked[0] + self.fairy_hint(pos.fen())
        if self.analyzing:
            return "включён разбор: в режиме анализа движок не делает ходы"
        if not self.at_live():
            return "ты смотришь историю: движок ходит, только когда показан последний ход"
        result = pos.game_result()
        if result:
            return "игра окончена: " + self.finish_phrase(pos) + " — ходить нечего"
        if self.animation is not None or self.promotion is not None or self.engine_task \
                or self.model_task:
            return ""
        if time.monotonic() < self.auto_move_after:
            return ""
        if not self.engine_plays(pos.side_to_move()):
            if self.human_plays(rules.WHITE) and self.human_plays(rules.BLACK):
                return ("ты играешь за обе стороны: посади за одну из них Stockfish "
                        "или модель — или нажми «Ход движка»")
            who = "белые" if pos.white_to_move else "чёрные"
            return "сейчас твой ход (" + who + "): сходи сам или нажми «Ход движка»"
        return ""

    def announce_engine_state(self, ok_message: str) -> None:
        """После смены позиции: либо хорошая весть, либо почему движок молчит."""
        reason = self.engine_idle_reason()
        if reason:
            hard = (bool(self.blocked) or self.refused[0] == self.live().fen()
                    or self.live().game_result() is not None)
            self.set_message(reason, "warn" if hard else "info")
        else:
            self.set_message(ok_message, "good")

    # ------------------------------------------------------------------
    # ходы
    # ------------------------------------------------------------------
    def clear_selection(self) -> None:
        self.selected = None
        self.choices = {}
        self.drag = None

    def select_square(self, sq: int) -> None:
        pos = self.shown()
        letter = pos.piece(sq)
        if not letter:
            self.clear_selection()
            return
        color = rules.color_of(letter)
        if not self.human_plays(color):
            self.set_message("эту сторону сейчас ходит %s"
                             % ("модель" if self.side_is_model(color) else "движок"), "warn")
            self.clear_selection()
            return
        if self.blocked:
            self.set_message("позиция нелегальна: " + self.blocked[0], "warn")
            return
        self.choices = {}
        for move in pos.legal_moves():
            if move.from_ == sq:
                self.choices[move.to] = move
        if not self.choices:
            self.set_message("у этой фигуры нет ходов", "warn")
            self.sounds.play("illegal")
            self.clear_selection()
            return
        self.selected = sq

    def try_move(self, from_sq: int, to_sq: int) -> bool:
        move = self.choices.get(to_sq)
        if move is None or move.from_ != from_sq:
            return False
        if move.is_promo:
            options = [item for item in self.shown().legal_moves()
                       if item.from_ == from_sq and item.to == to_sq]
            if len(options) > 1:
                self.promotion = {"from": from_sq, "to": to_sq, "options": options,
                                  "side": self.shown().side_to_move()}
                self._build_promotion_buttons()
                return True
        self.apply_move(move)
        return True

    def apply_move(self, move: rules.Move, by_engine: bool = False,
                   think_seconds: float | None = None) -> None:
        """Сыграть ход. think_seconds — сколько машина думала (для списка ходов)."""
        pos = self.live()
        if self.engine_task == "advice":
            # человек уже выбрал ход: расчёт ради стрелок снимаем, чтобы он не держал
            # в очереди ни ход движка, ни расчёт знака этого хода
            self._cancel_advice_search()
        san = pos.san(move)
        moving_letter = pos.piece(move.from_)
        captured = pos.piece(move.to)
        next_pos = pos.make_move(move)
        #: троекратное повторение одной и той же позиции за партию — ничья по
        #: правилам (FIDE 9.2). Позиция носит в себе число своих встреч в истории,
        #: и все, кто смотрит game_result() — движок, автоперезапуск, PGN, звук —
        #: про окончание узнают сами, без отдельной проверки на каждом месте
        key = next_pos.key()
        next_pos.repeat_count = 1 + sum(1 for p in self.positions if p.key() == key)
        #: звук сопровождает сам ход: главное событие партии слышно сразу,
        #: не дожидаясь конца анимации
        self.sounds.play(sounds.move_sound(move, next_pos))
        self.positions.append(next_pos.copy())
        self.moves.append(move)
        self.sans.append(san)
        self.move_times.append(think_seconds)   # None — ход человека, времени нет
        self.move_marks.append("")          # знак появится, когда движок досчитает позиции
        self.mark_notes.append("")
        self._queue_mark(len(self.sans) - 1, pos, move, next_pos)
        self.captured_cache.clear()          # ряд взятых фигур станет длиннее на этот ход
        self.view = len(self.positions) - 1
        self.clear_selection()
        self.hint_squares = ()
        self.animation = {"letter": moving_letter, "from": move.from_, "to": move.to,
                          "captured": captured, "start": pygame.time.get_ticks(),
                          "duration": 210 if not by_engine else 250}
        self._sync_fen_field()
        self._refresh_legality()
        side = "белые" if pos.white_to_move else "чёрные"
        self.set_message("%s: %s %s" % (side, san, self._status_text(next_pos)), "info")
        if by_engine:
            self.engine_task = ""
            self.model_task = ""
        if self.auto_restart and self.mode == MODE_PLAY and next_pos.game_result():
            self.arm_auto_restart()     # финальная позиция постоит и партия начнётся заново
        if self.analyzing:
            self._start_analysis()

    def _status_text(self, pos: rules.Position) -> str:
        result = pos.game_result()
        if result == "1-0":
            return "— мат, победа белых"
        if result == "0-1":
            return "— мат, победа чёрных"
        if result == "1/2-1/2":
            return "— ничья: " + self.finish_phrase(pos)
        if pos.in_check():
            return "(шах)"
        return ""

    def _undoes_pair(self) -> bool:
        """Отменять два полухода сразу: мой ход и ответ машины.

        Последний ход сделал цвет, противоположный очереди хода. Если он у машины,
        а теперь очередь человека — отменяют пару: по одному полуходу каждой стороны.
        """
        now = self.live().side_to_move()
        mover = rules.WHITE if now == rules.BLACK else rules.BLACK
        return self.engine_plays(mover) and self.human_plays(now)

    def undo(self, hint_count: int | None = None) -> None:
        if not self.moves:
            self.set_message("отменять нечего", "warn")
            return
        count = 1
        if hint_count:
            count = hint_count
        elif len(self.moves) >= 2 and self._undoes_pair():
            count = 2         # снимается и ответ соперника (движка или модели), и мой ход
        count = min(count, len(self.moves))
        for _ in range(count):
            self.moves.pop()
            self.sans.pop()
            self.positions.pop()
            if self.move_times:
                self.move_times.pop()
            if self.move_marks:
                self.move_marks.pop()
            if self.mark_notes:
                self.mark_notes.pop()
        self._drop_mark_jobs()
        self.captured_cache.clear()          # ряды взятых фигур пересчитаем заново
        self.view = len(self.positions) - 1
        self.clear_selection()
        self.animation = None
        self.promotion = None
        self.hint_squares = ()
        self._sync_fen_field()
        self._refresh_legality()
        self.engine_restart()
        if not self.live().game_result():
            self.restart_after = 0.0    # отменённый мат — перезапуск больше не нужен
        if self.analyzing:
            self._start_analysis()
        else:
            self._stop_analysis_search()
        self.set_message("отменено ходов: %d" % count, "info")

    # ------------------------------------------------------------------
    # знаки оценки сыгранных ходов (!! ! !? ?! ? ??)
    # ------------------------------------------------------------------
    def _reset_marks(self) -> None:
        """Партия началась заново — знаков, стрелок и рядов взятых фигур больше нет."""
        self.move_marks = []
        self.mark_notes = []
        self.mark_jobs = []
        self.mark_job = None
        self.mark_seen = {}
        self.board_arrows = []
        self.advice_tries = {}
        self.captured_cache.clear()

    def _drop_mark_jobs(self) -> None:
        """Знаки отменённых ходов больше не нужны, и их расчёт не нужен тоже."""
        self.mark_jobs = [job for job in self.mark_jobs if job["ply"] < len(self.sans)]
        if self.mark_job is not None and self.mark_job["ply"] >= len(self.sans):
            self.mark_job = None
            if self.engine_task == "mark":
                self.engine_stop()

    def toggle_marks(self) -> None:
        """Включить или выключить разметку сыгранных ходов знаками."""
        self.marks_on = not self.marks_on
        self.settings["marks"] = self.marks_on
        save_settings(self.settings)
        if not self.marks_on:
            self.move_marks = [""] * len(self.sans)
            self.mark_notes = [""] * len(self.sans)
            self.mark_jobs = []
            if self.mark_job is not None:
                self.mark_job = None
                if self.engine_task == "mark":
                    self.engine_stop()
            self.set_message("знаки ходов выключены", "info")
            return
        self._rebuild_mark_jobs()
        self.set_message("знаки ходов включены · " + engine.MARK_LEGEND, "info")

    def _rebuild_mark_jobs(self) -> None:
        """Разметить уже сыгранные ходы: старые знаки прочь, недостающие досчитаем."""
        self.move_marks = [""] * len(self.sans)
        self.mark_notes = [""] * len(self.sans)
        self.mark_jobs = []
        for ply in range(len(self.sans)):
            self._queue_mark(ply, self.positions[ply], self.moves[ply],
                             self.positions[ply + 1])

    def _queue_mark(self, ply: int, before: rules.Position, move: rules.Move,
                    after: rules.Position) -> None:
        """Записать полуход, которому нужен знак.

        Знак требует двух расчётов: позиции ДО хода (там видно лучший ход и отрыв от
        него) и позиции ПОСЛЕ хода (там видно, что получилось на самом деле). Если обе
        уже посчитаны — например, потому что шёл анализ, — знак ставится сразу.
        """
        if not self.marks_on or self.mode != MODE_PLAY:
            return
        if before.fen() == self.refused[0] or after.fen() == self.refused[0]:
            self.mark_notes[ply] = "движок такую позицию не играет"
            return
        self.mark_jobs = [job for job in self.mark_jobs if job["ply"] != ply]
        job = {"ply": ply, "played": move.uci(), "before_fen": before.fen(),
               "after_fen": after.fen(), "tries": 0, "terminal": None}
        if after.game_result():
            # После финального хода движок искать отказывается: «у позиции нет легальных
            # ходов». Итог записываем сами: нас матуют или нет — решает сам итог партии.
            job["terminal"] = self._terminal_line(after)
        self.mark_jobs.append(job)
        self._finish_mark_jobs()

    def _terminal_line(self, after: rules.Position) -> engine.InfoLine:
        """Строка info для позиции, в которой партия уже окончена (движок её не считает)."""
        if after.is_checkmate():
            # Скор относится к тому, кто ходит после нашего хода: минус — мат ему,
            # то есть мат мы и дали.
            return engine.InfoLine(depth=engine.MARK_MIN_DEPTH, multipv=1, score_mate=-1)
        return engine.InfoLine(depth=engine.MARK_MIN_DEPTH, multipv=1, score_cp=0)

    def _note_snapshot(self, pos: rules.Position, lines: list[engine.InfoLine],
                       strong: bool = True) -> None:
        """Запомнить строки info позиции, посчитанной движком в полную силу.

        Одна позиция закрывает сразу две роли: «после» предыдущего полухода и «до»
        следующего, поэтому второе искать не нужно. Храним самый глубокий расчёт.
        Расчёты ослабленного движка не запоминаем вовсе: на слабых уровнях он играет
        с наложенными ошибками, и его оценка не является меркой качества хода.
        """
        if not strong or not lines or lines[0].depth < engine.MARK_MIN_DEPTH:
            return                      # слишком мелко: сравнивать такую оценку нельзя
        keep = self.mark_seen.get(pos.fen())
        if keep is not None and keep["lines"][0].depth >= lines[0].depth:
            return
        self.mark_seen[pos.fen()] = {"side": pos.side_to_move(), "lines": list(lines[:3])}
        while len(self.mark_seen) > engine.MARK_CACHE_SIZE:
            self.mark_seen.pop(next(iter(self.mark_seen)))

    def _mark_need(self, job: dict) -> str:
        """Чего не хватает для знака этого полухода: «before», «after» или ничего."""
        before = self.mark_seen.get(job["before_fen"])
        # Для позиции «до» нужно минимум два варианта: по одному ходу нельзя понять,
        # был ли сыгранный ход лучшим или одним из равных.
        if before is None or len(before["lines"]) < 2:
            return "before"
        if job["after_fen"] not in self.mark_seen and job["terminal"] is None:
            return "after"
        return ""

    def _finish_mark_jobs(self) -> None:
        """Поставить знаки тем полуходам, обе позиции которых уже досчитаны."""
        waiting: list[dict] = []
        for job in self.mark_jobs:
            ply = job["ply"]
            if ply >= len(self.sans):
                continue
            before = self.mark_seen.get(job["before_fen"])
            after = self.mark_seen.get(job["after_fen"]) or job["terminal"]
            if before is None or after is None:
                waiting.append(job)
                continue
            after_lines = after["lines"] if isinstance(after, dict) else [after]
            verdict = engine.judge_move(before["lines"], after_lines[0], job["played"])
            self.move_marks[ply] = verdict.glyph
            self.mark_notes[ply] = verdict.note
            if verdict.glyph:
                kind = "good" if verdict.glyph in engine.MARK_GOOD_GLYPHS else "warn"
                self.set_message("%s %s" % (self.sans[ply], verdict.phrase), kind)
        self.mark_jobs = waiting

    def mark_search_ms(self) -> int:
        """Сколько движок думает ради одного знака: не меньше минимума для глубины,
        но не больше времени, которое мы вообще ему отвели."""
        return int(max(engine.MARK_SEARCH_MS, min(2000, self.time_segment_value())))

    def full_level(self) -> str:
        """Уровень силы, по которому ставятся знаки: полный, независимо от настроек игры.

        Ослабленный движок играет с намеренными ошибками, и по его оценкам нельзя
        сказать, был ли ход сильным или слабым.
        """
        return engine.FULL_LEVEL_KEY

    def level_full(self) -> bool:
        """Играем ли с движком в полную силу: тогда его собственные расчёты годятся для знаков."""
        return self.level_segment is not None and self.level_segment.value() == engine.FULL_LEVEL_KEY

    def tick_marks(self) -> None:
        """Досчитать недостающие знаки — но только когда движку не нужен настоящий расчёт.

        Пока идёт анализ или собственный ход движка, отдельный расчёт не нужен: его
        строки сами закрывают нужные позиции. Знаки при этом считаются по расчётам
        полной силы, поэтому на ослабленных уровнях движок для знаков отдельный.
        """
        if not self.marks_on or self.mode != MODE_PLAY:
            return
        self._finish_mark_jobs()
        if self.mark_job is not None or self.engine_task or self.analyzing:
            return
        pos = self.live()
        if self.blocked or pos.game_result():
            return          # партия окончена: знак финального хода ставим сами
        if (self.engine_plays(pos.side_to_move()) and not self.side_is_model(pos.side_to_move())
                and self.level_full()):
            return          # полный уровень: свой поиск движка даст обе позиции даром
        self.mark_jobs = [job for job in self.mark_jobs if job["tries"] < 3]
        job = self.mark_jobs[0] if self.mark_jobs else None
        if job is None:
            return
        need = self._mark_need(job)
        if not need:
            self._finish_mark_jobs()
            return
        client = self.ensure_engine()
        if client is None:
            return
        client.set_level(self.full_level())
        ms = self.mark_search_ms()
        self.mark_last_ms = ms
        client.search(job["before_fen"] if need == "before" else job["after_fen"],
                      movetime_ms=ms, multipv=max(2, int(self.settings.get("multipv", 3))))
        self.arm_watchdog(ms)
        job["tries"] += 1
        self.mark_job = job
        self.engine_task = "mark"

    def mark_status(self) -> str:
        """Сколько полуходов уже размечено — для строки состояния."""
        counted = sum(1 for glyph in self.move_marks if glyph)
        return "знаки ходов: %d из %d" % (counted, len(self.sans))

    def mark_note(self, ply: int) -> str:
        """Пояснение к знаку i-го полухода (пусто — пояснения нет)."""
        if 0 <= ply < len(self.mark_notes):
            return self.mark_notes[ply]
        return ""

    # ------------------------------------------------------------------
    # стрелки лучших ходов на доске
    # ------------------------------------------------------------------
    def toggle_arrows(self) -> None:
        """Включить или выключить стрелки лучших ходов на доске."""
        self.arrows_on = not self.arrows_on
        self.settings["arrows"] = self.arrows_on
        save_settings(self.settings)
        self.board_arrows = []
        if not self.arrows_on:
            self._cancel_advice_search()
            self.set_message("стрелки лучших ходов выключены", "info")
            return
        self.set_message("стрелки лучших ходов включены · их даёт расчёт в полную силу",
                         "info")

    def arrow_moves(self, pos: rules.Position) -> list[tuple[int, int]]:
        """Первые ходы посчитанных вариантов позиции: список пар (откуда, куда).

        Стрелки берутся из тех же расчётов полной силы, что и знаки: ослабленный
        движок играет с намеренными ошибками, и по его ходам нельзя сказать, какой
        ход действительно лучший. Ход, которого в этой позиции нет, пропускается.
        """
        seen = self.mark_seen.get(pos.fen())
        if seen is None or seen["side"] != pos.side_to_move():
            return []
        pairs: list[tuple[int, int]] = []
        for line in seen["lines"]:
            if not line.pv:
                continue
            try:
                move = pos.resolve(line.pv[0])
            except ValueError:
                continue
            pair = (move.from_, move.to)
            if pair not in pairs:
                pairs.append(pair)
        return pairs[:graphics.ARROW_LIMIT]

    def tick_arrows(self) -> None:
        """Досчитать позицию для стрелок — если движку не нужен расчёт важнее.

        Стрелки рисуются по расчёту в полную силу, поэтому на ослабленных уровнях
        для них отдельный короткий поиск. Он стартует только когда очередь хода за
        человеком и эта позиция ещё не посчитана; как только человек делает ход,
        совет снимается — он не должен ждать ни хода движка, ни расчёта знаков.
        """
        if not self.arrows_on or self.mode != MODE_PLAY:
            return
        if self.engine_task or self.analyzing or self.mark_job is not None:
            return
        if self.animation or self.promotion is not None or self.drag is not None:
            return
        pos = self.live()
        if self.blocked or pos.game_result():
            return
        if self.engine_plays(pos.side_to_move()):
            return          # очередь за движком: пусть сначала играет своим расчётом
        if pos.fen() == self.refused[0] or pos.fen() in self.mark_seen:
            return
        if self.advice_tries.get(pos.fen(), 0) >= 2:
            return          # движок уже дважды не досчитал эту позицию: не настаиваем
        client = self.ensure_engine()
        if client is None:
            return
        client.set_level(self.full_level())
        ms = self.mark_search_ms()
        client.search(pos.fen(), movetime_ms=ms,
                      multipv=max(2, int(self.settings.get("multipv", graphics.ARROW_LIMIT))))
        self.arm_watchdog(ms)
        if len(self.advice_tries) > 128:
            self.advice_tries.clear()
        self.advice_tries[pos.fen()] = self.advice_tries.get(pos.fen(), 0) + 1
        self.engine_task = "advice"

    def _cancel_advice_search(self) -> None:
        """Расчёт ради стрелок больше не нужен: снимаем его, чтобы он никого не ждал."""
        if self.engine_task != "advice":
            return
        self.engine_task = ""
        self.search_deadline = 0.0
        self.board_arrows = []
        if self.engine is not None:
            self.engine.stop()
            self.engine.status = engine.EngineStatus()

    def jump(self, delta: int) -> None:
        if self.mode != MODE_PLAY:
            return
        target = max(0, min(len(self.positions) - 1, self.view + delta))
        if target == self.view:
            return
        self.view = target
        self.clear_selection()
        self.animation = None
        self.hint_squares = ()
        self._sync_fen_field()
        self.set_message("просмотр: %d ход(ов) от начальной позиции" % target, "info")

    # ------------------------------------------------------------------
    # проверка легальности отображаемой позиции
    # ------------------------------------------------------------------
    def _refresh_legality(self) -> None:
        fen = self.current_fen()
        problems = rules.fen_problems(fen)
        hard = self.hard_problems(fen)
        self.blocked = hard
        if hard:
            self.set_message("нелегально: " + hard[0] + self.fairy_hint(fen), "warn")
        self.soft_problems = problems

    # ------------------------------------------------------------------
    # FEN и буфер обмена
    # ------------------------------------------------------------------
    def _sync_fen_field(self) -> None:
        self.fen_field.set_value(self.current_fen())

    def load_fen(self, text: str | None = None) -> None:
        raw = (text if text is not None else self.fen_field.value).strip()
        if not raw:
            self.set_message("пустой FEN", "warn")
            return
        try:
            position = rules.parse_fen(raw)
        except ValueError as exc:
            self.set_message("не читается FEN: " + str(exc), "warn")
            return
        hard = self.hard_problems(position.fen())
        hint = self.fairy_hint(position.fen())
        if self.mode == MODE_EDIT:
            self.edit_board = list(position.board)
            self.edit_white = position.white_to_move
            self.edit_castling = set(position.castling)
            self._refresh_legality()
            self._sync_fen_field()
            self._build_panel()
            if hard:
                self.set_message("позиция с замечаниями: " + hard[0] + hint, "warn")
            else:
                self.set_message("позиция загружена в редактор", "good")
            return
        self.set_position(position)
        if hard:
            self.set_message("позиция загружена, но нелегальна: " + hard[0] + hint, "warn")
        else:
            self.announce_engine_state("позиция загружена")

    def copy_to_clipboard(self, text: str) -> None:
        if self.clipboard_ok:
            try:
                pygame.scrap.put(pygame.SCRAP_TEXT, text.encode("utf-8"))
                self.set_message("скопировано в буфер обмена", "good")
                return
            except pygame.error:
                pass
        fallback = PROJECT_DIR / "Проверки" / "последняя-позиция.txt"
        try:
            fallback.write_text(text, encoding="utf-8")
            self.set_message("буфер недоступен, записано в " + fallback.name, "warn")
        except OSError as exc:
            self.set_message("не удалось скопировать: " + str(exc), "warn")

    def paste_from_clipboard(self) -> str:
        if not self.clipboard_ok:
            return ""
        raw = pygame.scrap.get(pygame.SCRAP_TEXT)
        if not raw:
            return ""
        try:
            return raw.decode("utf-8", "replace").strip("\x00")
        except AttributeError:
            return str(raw).strip("\x00")

    # ------------------------------------------------------------------
    # редактор позиции
    # ------------------------------------------------------------------
    def enter_edit(self) -> None:
        pos = self.live()
        if self.board_fullscreen:
            #: палитра и кнопки расстановки живут в панели — скринсейвер выключаем
            self.board_fullscreen = False
            self.settings["fullscreen_board"] = False
            save_settings(self.settings)
            self.sync_window_fullscreen()
            self.cell = self.board_cell()
        self.mode = MODE_EDIT
        self.edit_board = list(pos.board)
        self.edit_white = pos.white_to_move
        self.edit_castling = set(pos.castling)
        self.brush = DEFAULT_BRUSH
        self.edit_color = rules.color_of(self.brush)
        self.clear_selection()
        self.analyzing = False
        self.engine_stop()
        self.engine_task = ""
        self._build_panel()
        self._sync_fen_field()
        self._refresh_legality()
        self.set_message("режим расстановки: выберите фигуру в палитре и кликните по клетке — "
                         "она поставит новую фигуру или заменит стоящую; перетаскивание — перенос, "
                         "правый клик — удалить", "info")

    def enter_play(self) -> None:
        position = self.edit_position()
        hard = self.hard_problems(position.fen())
        if hard:
            self.set_message("нельзя играть: " + hard[0]
                             + self.fairy_hint(position.fen()), "warn")
            return
        self.mode = MODE_PLAY
        self.set_position(position)
        self._build_panel()
        self.announce_engine_state("играем из расставленной позиции")

    def edit_set(self, sq: int, letter: str) -> None:
        self.edit_board[sq] = letter
        self._after_edit()

    def edit_move(self, from_sq: int, to_sq: int) -> None:
        if from_sq == to_sq:
            return
        letter = self.edit_board[from_sq]
        if not letter:
            return
        self.edit_board[from_sq] = ""
        self.edit_board[to_sq] = letter
        self._after_edit()

    def edit_clear(self, sq: int) -> None:
        self.edit_board[sq] = ""
        self._after_edit()

    def edit_swap_color(self, sq: int) -> None:
        """Поменять цвет фигуры на клетке, не меняя её род."""
        letter = self.edit_board[sq]
        if not letter:
            self.set_message("на этой клетке нет фигуры", "info")
            return
        self.edit_set(sq, letter.swapcase())

    def apply_edit_tool(self, sq: int) -> None:
        """Клик по клетке: поставить фигуру, заменить стоящую, стереть, сменить цвет или взять в щётку."""
        tool = self.brush
        if not tool:
            return
        if tool == BRUSH_ERASE:
            if self.edit_board[sq]:
                self.edit_clear(sq)
            else:
                self.set_message("клетка уже пустая", "info")
        elif tool == BRUSH_COLOR:
            self.edit_swap_color(sq)
        elif tool == BRUSH_PICK:
            self.pick_brush(sq)
        else:
            letter = self.edit_board[sq]
            self.edit_set(sq, tool)
            self.sounds.play("move")     # щётка-фигура тихо стукнет
            if letter and rules.kind_of(letter) != rules.kind_of(tool):
                self.set_message("%s заменена на %s" % (graphics.KIND_LETTER[rules.kind_of(letter)],
                                                         graphics.KIND_LETTER[rules.kind_of(tool)]),
                                 "info")
            elif letter:
                self.set_message("фигура заменена", "info")
            else:
                self.set_message("поставлена фигура: " + graphics.KIND_LETTER[rules.kind_of(tool)],
                                 "info")

    def pick_brush(self, sq: int) -> None:
        """Взять фигуру с клетки в щётку, чтобы расставлять такие же фигуры."""
        letter = self.edit_board[sq]
        if not letter:
            self.set_message("на этой клетке нет фигуры", "info")
            return
        self.brush = letter
        self.edit_color = rules.color_of(letter)
        self._after_edit()
        self.set_message("в щётку взята %s%s" % (graphics.KIND_LETTER[rules.kind_of(letter)],
                                                 " (чёрная)" if rules.color_of(letter) == rules.BLACK
                                                 else " (белая)"), "info")

    def edit_start_position(self) -> None:
        base = rules.Position.starting()
        self.edit_board = list(base.board)
        self.edit_white = True
        self.edit_castling = set(base.castling)
        self._after_edit()
        self.set_message("расставлена начальная позиция", "info")

    def edit_clear_board(self) -> None:
        self.edit_board = [""] * 64
        self.edit_castling = set()
        self._after_edit()
        self.set_message("доска очищена", "info")

    def edit_mirror(self) -> None:
        """Отразить позицию по горизонтали и поменять цвета/права местами."""
        mirrored = [""] * 64
        for sq, letter in enumerate(self.edit_board):
            if not letter:
                continue
            file_, rank = rules.file_of(sq), rules.rank_of(sq)
            kind = rules.kind_of(letter)
            color = rules.WHITE if rules.color_of(letter) == rules.BLACK else rules.BLACK
            mirrored[rules.sq_of(file_, 7 - rank)] = rules.piece_letter(kind, color)
        self.edit_board = mirrored
        self.edit_white = not self.edit_white
        swapped = set()
        for tag in self.edit_castling:
            swapped.add(("BK" if tag == "WK" else "BQ" if tag == "WQ"
                         else "WK" if tag == "BK" else "WQ"))
        self.edit_castling = swapped
        self._after_edit()
        self.set_message("позиция отражена зеркально", "info")

    def _after_edit(self) -> None:
        self._sync_fen_field()
        self._refresh_legality()
        for icon in self.icons:
            icon.active = icon.action.startswith("brush:") and icon.action[6:] == self.brush
        for check in self.checks:
            check.checked = check.action[7:] in self.edit_castling
        if self.analyzing:
            self._start_analysis()

    # ------------------------------------------------------------------
    # движок
    # ------------------------------------------------------------------
    def fairy_ready(self) -> bool:
        """Установлен ли Fairy-Stockfish — движок, играющий невозможные расстановки.

        Ищем bin/fairy-stockfish(.exe), PATH и явный путь из настроек. Результат
        помним, чтобы не дергать диск на каждом клике редактора.
        """
        path = str(self.settings.get("fairy_path") or "")
        if getattr(self, "_fairy_path_checked", None) != path:
            self._fairy_path_checked = path
            self._fairy_ok = engine.fairy_ready(path or None)
        return self._fairy_ok

    def engine_kind_for(self, fen: str) -> str:
        """Кто должен играть позицию: лишние фигуры отдаём Fairy-Stockfish."""
        if self.fairy_ready() and rules.over_standard_limits(fen):
            return "fairy"
        return "stockfish"

    def hard_problems(self, fen: str) -> list[str]:
        """Замечания, запрещающие игру.

        Fairy-Stockfish снимает пункт про 16 фигур и 8 пешек: с ним такая
        расстановка обычная.
        """
        return rules.fen_hard_problems(fen, fairy=self.fairy_ready())

    def fairy_hint(self, fen: str) -> str:
        """Куда посмотреть, если игру блокируют именно лимиты шахматного движка."""
        if self.fairy_ready() or not rules.over_standard_limits(fen):
            return ""
        return (" · такое играет Fairy-Stockfish: "
                + engine.ENGINE_DOWNLOADS["fairy"])

    def ensure_engine(self) -> engine.Stockfish | None:
        want = self.engine_kind_for(self._fen_for_search() or self.current_fen())
        if self.engine is not None and self.engine.alive:
            if getattr(self.engine, "kind", "stockfish") == want:
                return self.engine
            # позиция требует другого движка: гасим текущий, поднимаем нужный
            stale, self.engine = self.engine, None
            self.engine_task = ""
            threading.Thread(target=stale.quit, daemon=True).start()
            self.set_message("беру Fairy-Stockfish: такую позицию шахматный движок не играет"
                             if want == "fairy" else
                             "возвращаюсь на Stockfish: позиция обычная", "info")
        if self.engine_starting:
            return None
        self.engine_starting = True
        self.engine_error = ""

        def worker() -> None:
            try:
                key = "fairy_path" if want == "fairy" else "stockfish_path"
                client = engine.Stockfish(self.settings.get(key) or None,
                                          threads=int(self.settings.get("threads", 0)),
                                          hash_mb=int(self.settings.get("hash_mb", 256)),
                                          level_key=self.settings.get("level", "club"),
                                          movetime_ms=int(self.settings.get("movetime_ms", 900)),
                                          multipv=int(self.settings.get("multipv", 3)),
                                          fairy=(want == "fairy"))
                client.start()
                self.engine = client
                self.set_message("движок: %s (%d потоков)" % (client.engine_name(), client.threads),
                                 "good")
            except engine.EngineError as exc:
                self.engine_error = str(exc)
            finally:
                self.engine_starting = False

        threading.Thread(target=worker, daemon=True).start()
        return None

    def engine_restart(self) -> None:
        if self.engine is not None and self.engine.alive:
            self.engine.stop()
            self.engine.new_game()
        self.engine_task = ""
        self.engine_think_start = 0.0
        if self.engine is not None:
            self.engine.status = engine.EngineStatus()
        self.cancel_model_move()    # поздний ответ модели новой партии не принадлежит

    def engine_stop(self) -> None:
        if self.engine is not None:
            self.engine.stop()
            self.engine_task = ""

    def cancel_engine_search(self) -> None:
        """Снять текущий расчёт и не применять его результат: новый поиск начнётся сам."""
        self.engine_task = ""
        self.search_deadline = 0.0
        self.auto_move_after = time.monotonic()
        if self.engine is not None:
            self.engine.stop()

    def _fen_for_search(self) -> str | None:
        if self.blocked:
            return None
        return self.live().fen()

    def _start_analysis(self) -> None:
        client = self.ensure_engine()
        if client is None:
            self.pending_action = "analyze"
            self.set_message("движок запускается, анализ начнётся автоматически", "info")
            return
        fen = self._fen_for_search()
        if fen is None:
            self.set_message("нельзя анализировать нелегальную позицию", "warn")
            self.analyzing = False
            return
        client.set_level(self.level_segment.value())
        client.search(fen, infinite=True, multipv=max(2, int(self.settings.get("multipv", 3))))
        self.arm_watchdog(60000)
        self.engine_task = "analysis"

    def _stop_analysis_search(self) -> None:
        if self.engine is not None:
            self.engine.stop()
            self.engine.status = engine.EngineStatus()
        self.engine_task = ""

    def toggle_analysis(self) -> None:
        self.analyzing = not self.analyzing
        if self.analyzing:
            self._start_analysis()
        else:
            self._stop_analysis_search()
            self.set_message("анализ выключен", "info")

    def engine_move_now(self) -> None:
        finished = self.live().game_result()
        if finished:
            self.set_message("игра окончена: " + self.finish_phrase(self.live()) +
                             " — двигать нечего", "warn")
            return
        if self.side_is_model(self.live().side_to_move()):
            if self.model_task == "move":
                self.set_message("модель уже обдумывает ход — ждём ответа", "info")
                return
            self.model_refused = ("", "")   # раз позвали — пробуем заново, даже с ошибкой
            self.start_model_move()
            return
        client = self.ensure_engine()
        if client is None:
            self.pending_action = "move"
            self.set_message("движок запускается, ход будет сделан автоматически", "info")
            return
        fen = self._fen_for_search()
        if fen is None:
            self.set_message("нельзя играть из нелегальной позиции", "warn")
            return
        client.set_level(self.level_segment.value())
        if self.thinks_until_asked():
            self.ask_engine_to_move(client, fen)
            return
        self.engine_think_start = time.monotonic()
        client.search(fen, movetime_ms=int(self.time_segment_value()))
        self.arm_watchdog(int(self.time_segment_value()))
        self.engine_task = "move"

    def time_segment_value(self) -> int:
        index = self.time_segment.selected
        if 0 <= index < len(engine.TIME_PRESETS):
            return engine.TIME_PRESETS[index][1]
        return int(self.settings.get("movetime_ms", 900))

    def thinks_until_asked(self) -> bool:
        """Выбран вариант «до кнопки»: движок думает без ограничения времени."""
        return engine.unlimited_move_time(self.time_segment_value())

    def move_time_label(self) -> str:
        """Как подписать время хода в строке сведений о движке."""
        if self.thinks_until_asked():
            return "до кнопки"
        return ("%.1f с на ход" % (self.time_segment_value() / 1000.0)).replace(".", ",")

    def start_open_thinking(self, client, fen: str) -> None:
        """Расчёт без ограничения времени: watchdog не ставим — движок думает,
        пока его не позовут (кнопка «Ход движка» или «Стоп»).

        Силу движка подтверждаем здесь же: расчёт ради знака оценки временно ставит
        движка на полную силу, а играть свой ход он обязан на выбранном уровне.
        """
        client.set_level(self.level_segment.value())
        client.search(fen, infinite=True)
        self.engine_think_start = time.monotonic()
        self.search_deadline = 0.0
        self.engine_task = "move"
        self.set_message("думает без ограничения — нажми «Ход движка», чтобы сыграть найденное",
                         "info")

    def ask_engine_to_move(self, client, fen: str) -> None:
        """«Ход движка» в режиме без лимита.

        Пока движок думает — нажатие завершает обдумывание, и играется лучшее
        найденное. Если расчёт ещё не начался — нажатие его начинает.
        """
        status = client.status
        if self.engine_task == "move" and status.thinking and status.search_fen == fen:
            self.set_message("движок завершает обдумывание: глубина %d, %s узлов" %
                             (status.depth, "{:,}".format(status.nodes).replace(",", " ")),
                             "info")
            client.stop()
            self.search_deadline = time.monotonic() + BESTMOVE_AFTER_STOP_SECONDS
            return
        self.start_open_thinking(client, fen)

    def show_hint(self) -> None:
        if self.live().game_result():
            self.set_message("игра окончена: " + self.finish_phrase(self.live()) +
                             " — подсказывать нечего", "warn")
            return
        client = self.ensure_engine()
        if client is None:
            self.pending_action = "hint"
            self.set_message("движок запускается, подсказка придёт автоматически", "info")
            return
        fen = self._fen_for_search()
        if fen is None:
            return
        client.set_level(self.level_segment.value())
        client.search(fen, movetime_ms=max(400, self.time_segment_value()), multipv=1)
        self.arm_watchdog(max(400, self.time_segment_value()))
        self.hint_squares = ()
        self.engine_task = "hint"
        self.set_message("движок подбирает ход...", "info")

    # ------------------------------------------------------------------
    # игра с языковой моделью (OpenAI API, модуль llm)
    # ------------------------------------------------------------------
    def llm_address(self, color: int | None = None) -> str:
        """Адрес API назначенного стороне варианта."""
        if color is not None and self.role(color) in (ROLE_VARIANT1, ROLE_VARIANT2, ROLE_MODEL):
            return self.variant_address(self.variant_for_side(color))
        return llm.normalize_base(self.settings.get("llm_base_url"))

    def llm_key(self, color: int | None = None) -> str:
        """Ключ API назначенного варианта."""
        if color is not None and self.role(color) in (ROLE_VARIANT1, ROLE_VARIANT2, ROLE_MODEL):
            return self.variant_key(self.variant_for_side(color))
        base = self.llm_address(color)
        for item in self.settings.get("llm_profiles", []):
            if isinstance(item, dict) and llm.normalize_base(item.get("url")) == base:
                saved = str(item.get("key") or "")
                if saved:
                    return saved
                break
        return str(self.settings.get("llm_api_key") or llm.DEFAULT_API_KEY)

    def models_of(self, base: str) -> list[str]:
        """Какие модели держит этот адрес: ответ сервера или пусто, если ещё не спрашивали."""
        return list(self.llm_models_by_server.get(base) or [])

    def known_servers(self) -> list[str]:
        """Адреса, между которыми сторона выбирает сервер: общий плюс сохранённые профили."""
        bases = [llm.normalize_base(self.settings.get("llm_base_url"))]
        for item in self.settings.get("llm_profiles", []):
            if isinstance(item, dict):
                base = llm.normalize_base(item.get("url"))
                if base and base not in bases:
                    bases.append(base)
        return bases

    def ensure_models(self, force: bool = False) -> None:
        """Спросить сервер, какую модель он держит: GET <адрес>/models в фоновом потоке.

        Имя модели никто не печатает руками: сервер называет её сам. Если моделей
        несколько, сторона берёт любую своей кнопкой в блоке «Кто играет». Отказ
        не мешает игре с Stockfish: ошибка копится молча и показывается, когда
        модель понадобится.
        """
        if self.llm_starting or (self.llm_models and not force):
            return
        self.llm_starting = True
        self.llm_error = ""
        base, key = self.llm_address(), self.llm_key()

        def worker() -> None:
            try:
                models = llm.list_models(base, key)
                self.llm_models = models
                self.llm_models_by_server[base] = models
                keep = str(self.settings.get("llm_model", "") or "")
                self.llm_model = llm.pick_model(models, keep)
                self.settings["llm_model"] = self.llm_model
                save_settings(self.settings)
                self.panel_dirty = True
                note = "" if len(models) == 1 else \
                    " · на сервере %d моделей, сторона берёт любую своей кнопкой" % len(models)
                self.set_message("модель на сервере: %s%s" % (self.llm_model, note), "good")
            except (llm.ModelError, ValueError) as exc:
                self.llm_error = str(exc)
            finally:
                self.llm_starting = False
            self.ensure_side_models()

        threading.Thread(target=worker, daemon=True).start()

    def ensure_side_models(self) -> None:
        """Догнать список моделей у серверов сторон, если они отличаются от общего."""
        for color in (rules.WHITE, rules.BLACK):
            if not self.side_is_model(color):
                continue
            base = self.llm_address(color)
            if not base or base in self.llm_models_by_server or base in self.llm_servers_bad:
                continue
            key = self.llm_key(color)

            def worker(base: str = base, key: str = key) -> None:
                try:
                    self.llm_models_by_server[base] = list(llm.list_models(base, key))
                except (llm.ModelError, ValueError):
                    #: сервер недоступен: запоминаем и не зовём его каждый кадр
                    self.llm_servers_bad.add(base)
                self.panel_dirty = True

            threading.Thread(target=worker, daemon=True).start()

    def on_llm_button(self) -> None:
        """Открыть отдельное окно URL, ключа и выбора модели."""
        if self.model_settings_window is not None and self.model_settings_window.thread.is_alive():
            return
        self.model_settings_window = ModelSettingsWindow(self)
        self.set_message("открыты настройки модели", "info")

    def apply_llm_url(self) -> None:
        """Enter в поле адреса: сохраняем, старое имя забываем и спрашиваем сервер снова."""
        if self.llm_field is None:
            return
        url = llm.normalize_base(self.llm_field.value)
        changed = url != self.llm_address()
        self.llm_field.set_value(url)
        self.settings["llm_base_url"] = url
        if changed:
            self.llm_models = []
            self.llm_model = ""
            self.settings["llm_model"] = ""
            self.llm_error = ""
        save_settings(self.settings)
        self.ensure_models(force=True)
        self.set_message("адрес модели: %s — узнаю, какую модель держит сервер" % url,
                         "info")

    def start_model_move(self, retry: bool = False) -> None:
        """Попросить модель сыграть текущий ход.

        Ограничения по времени нет вовсе: фоновый поток ждёт ответа сколько сервер
        сочтёт нужным, а окно в это время живёт своим чередом. Отмена (ход назад,
        новая партия, смена режима) просто выбрасывает поздний ответ.
        """
        if self.model_task:
            return
        fen = self._fen_for_search()
        if fen is None:
            self.set_message("нельзя играть из нелегальной позиции", "warn")
            return
        position = self.live().copy()
        side = position.side_to_move()
        model = self.model_for_side(side)
        if not model:
            self.ensure_side_models()
            self.pending_action = "model_move"
            self.set_message("модель ещё не выбрана для этой стороны", "info")
            return
        history = tuple(self.sans)
        self.model_epoch += 1
        epoch = self.model_epoch
        if not retry:
            #: новый запрос — новый счёт попыток и никаких отложенных кругов
            self.model_attempt = 1
            self.model_retry_cycle = 0
            self.model_retry_at = 0.0
            self.model_retry_fen = ""
        self.model_task = "move"
        self.model_think_start = time.monotonic()
        side = position.side_to_move()
        self.model_think_side = side
        base, key = self.llm_address(side), self.llm_key(side)
        self.model_think_model = model
        self.model_think_base = base
        if not model:
            self.set_message("для этой стороны не назначена модель", "warn")
            self.model_task = ""
            return

        def worker() -> None:
            try:
                move, seconds, _raw = llm.request_move(position, model, history=history,
                                                       base_url=base, api_key=key)
                item = {"epoch": epoch, "fen": position.fen(), "uci": move.uci(),
                        "seconds": seconds, "error": ""}
            except (llm.ModelError, ValueError) as exc:
                item = {"epoch": epoch, "fen": position.fen(), "uci": "",
                        "seconds": 0.0, "error": str(exc)}
            self.model_results.put(item)

        threading.Thread(target=worker, daemon=True).start()
        self.set_message("модель %s думает над ходом на сервере %s — без ограничения времени"
                         % (llm.engine_name(model), server_tag(base)), "info")

    def cancel_model_move(self) -> None:
        """Снять ожидание хода модели: поздний ответ этого запроса будет выброшен."""
        self.model_epoch += 1
        self.model_attempt = 0
        self.model_task = ""
        self.clear_model_retry()
        self.pending_action = "" if self.pending_action == "model_move" \
            else self.pending_action

    def clear_model_retry(self) -> None:
        """Отложенный круг попыток снят: ход отменили, партию начали заново или позиция сменилась."""
        self.model_retry_cycle = 0
        self.model_retry_at = 0.0
        self.model_retry_fen = ""

    def retry_model_move(self) -> None:
        """Минута после неудачи прошла — спрашиваем модель про тот же ход ещё раз.

        Круги повторяются без конца: сервер мог лежать минуту, два или десять, и
        партия из-за этого не должна обрываться. Ожидание снимается отменой хода,
        новой партией, сменой режима или самим человеком кнопкой «Ход движка».
        """
        if not self.model_retry_at or self.model_task or self.engine_task:
            return
        if time.monotonic() < self.model_retry_at:
            return
        if self.mode != MODE_PLAY or self.analyzing or not self.at_live():
            self.clear_model_retry()
            return
        pos = self.live()
        if pos.game_result() or self.blocked or not self.side_is_model(pos.side_to_move()):
            self.clear_model_retry()
            return
        if self.model_retry_fen != pos.fen():
            self.clear_model_retry()      # прежний вопрос больше не про эту позицию
            return
        self.model_retry_at = 0.0
        self.model_attempt = 1            # новый круг — снова два запроса подряд
        self.model_refused = ("", "")     # сняли отказ: пробуем этот ход заново
        self.set_message("модель молчала минуту — спрашиваю снова (круг %d)"
                         % self.model_retry_cycle, "info")
        self.start_model_move(retry=True)

    def poll_model(self) -> None:
        """Разобрать ответы модели из фонового потока: ход или понятная ошибка."""
        while True:
            try:
                item = self.model_results.get_nowait()
            except queue.Empty:
                return
            if self.model_task != "move" or item["epoch"] != self.model_epoch:
                continue        # запрос отменён: откат, новая партия, смена режима
            self.model_task = ""
            if item["error"]:
                if self.model_attempt < MODEL_MOVE_ATTEMPTS:
                    self.model_attempt += 1
                    self.set_message("модель вернула ошибку — повторяю запрос (%d/%d)" %
                                     (self.model_attempt, MODEL_MOVE_ATTEMPTS), "info")
                    self.start_model_move(retry=True)
                    continue
                #: быстрые повторы не помогли: не бросаем ход, а ждём минуту
                #: и спрашиваем снова — круг за кругом, пока ход не отменят
                self.model_retry_cycle += 1
                self.model_retry_at = time.monotonic() + MODEL_RETRY_PAUSE_S
                self.model_retry_fen = item["fen"]
                self.model_refused = (item["fen"], "модель не сыграла: " + item["error"])
                self.set_message("%s — повторяю через %d с (круг %d)"
                                 % (self.model_refused[1], int(MODEL_RETRY_PAUSE_S),
                                    self.model_retry_cycle), "warn")
                continue
            if item["fen"] != self.live().fen():
                self.set_message("модель ответила для другой позиции — ход пропущен",
                                 "info")
                continue
            try:
                move = self.live().resolve(item["uci"])
            except ValueError:
                self.model_refused = (item["fen"], "модель предложила невозможный ход")
                self.set_message(self.model_refused[1], "warn")
                continue
            self.model_last_seconds = item["seconds"]
            self.clear_model_retry()      # ход получен: круги ожидания больше не нужны
            self.apply_move(move, by_engine=True, think_seconds=item["seconds"])
            if self.both_machine() and not self.live().game_result():
                self.auto_move_after = time.monotonic() + 0.25

    def model_info_lines(self) -> list[tuple[str, str]]:
        """Строки панели о модели: имя с сервера, обдумывание, отказ."""
        if self.model_task == "move":
            name = llm.engine_name(self.model_think_model) or "модель"
            waited = time.monotonic() - self.model_think_start if self.model_think_start \
                else 0.0
            return [("%s думает: %.1f с · сервер %s · хода ждём без ограничения времени"
                     % (name, waited, server_tag(self.model_think_base)), "bold")]
        if self.model_retry_at:
            #: пауза между кругами попыток: видно, сколько ещё подождать
            left = max(0.0, self.model_retry_at - time.monotonic())
            return [("жду %.0f с и спрашиваю модель снова (круг %d)"
                     % (left, self.model_retry_cycle), "warn")]
        sides = [(who, color) for who, color in (("белые", rules.WHITE),
                                                 ("чёрные", rules.BLACK))
                 if self.side_is_model(color)]
        if sides:
            #: у сторон могут быть разные серверы и разные модели — показываем как есть
            line = " · ".join("%s: %s / %s" % (who, server_tag(self.llm_address(color)),
                                               llm.engine_name(self.model_for_side(color))
                                               or "модель не названа")
                              for who, color in sides)
            tail = (" · последний ход модель думала %.1f с" % self.model_last_seconds
                    if self.model_last_seconds else "")
            return [(line + tail, "muted")]
        if self.llm_model:
            tail = (" · последний ход модель думала %.1f с" % self.model_last_seconds
                    if self.model_last_seconds else "")
            return [("модель: %s · %s%s" % (llm.engine_name(self.llm_model),
                                            self.llm_address(), tail), "muted")]
        if self.llm_error:
            return [("модель недоступна: " + self.llm_error[:70], "warn")]
        return [("модель ещё не названа сервером — ждём ответ /models", "muted")]

    def think_label(self, ply: int) -> str:
        """Сколько машина думала над i-м полуходом ('' — ход человека или времени нет)."""
        if 0 <= ply < len(self.move_times) and self.move_times[ply] is not None:
            return ("%.1f" % self.move_times[ply]).replace(".", ",") + " с"
        return ""

    def toggle_auto_restart(self) -> None:
        """Включить или выключить перезапуск партии после её завершения."""
        self.auto_restart = not self.auto_restart
        self.settings["auto_restart"] = self.auto_restart
        save_settings(self.settings)
        if not self.auto_restart:
            self.restart_after = 0.0
            self.set_message("перезапуск после конца партии выключен", "info")
            return
        if self.mode == MODE_PLAY and self.live().game_result():
            self.arm_auto_restart()
            self.set_message("перезапуск включён: позиция уже окончена, партия начнётся "
                             "заново через %d с" % int(AUTO_RESTART_DELAY_SECONDS), "good")
        else:
            self.set_message("перезапуск включён: после конца партии игра начнётся заново",
                             "good")

    def toggle_sounds(self) -> None:
        """Включить или выключить звуки партии."""
        self.sounds.enabled = not self.sounds.enabled
        self.settings["sounds"] = self.sounds.enabled
        save_settings(self.settings)
        if not self.sounds.enabled:
            self.set_message("звуки партии выключены", "info")
            return
        note = "" if self.sounds.available else " · звуковое устройство молчит"
        self.set_message("звуки партии включены" + note, "good")
        self.sounds.play("move")     # пусть сразу слышно, что звук живой

    def arm_auto_restart(self) -> None:
        """Отложить старт новой партии: финальную позицию показываем не мгновенно."""
        self.restart_after = time.monotonic() + AUTO_RESTART_DELAY_SECONDS

    def maybe_auto_restart(self) -> None:
        """Начать партию заново, если конец показан и пауза вышла."""
        if not self.auto_restart or not self.restart_after or self.mode != MODE_PLAY:
            return
        if not self.at_live() or self.animation is not None or self.promotion is not None:
            return                      # человек листает историю — партию не трогаем
        if time.monotonic() < self.restart_after:
            return
        self.restart_after = 0.0
        finish = self._status_text(self.live()).lstrip("— ").strip()
        self.set_position(self.start.copy(), preserve_start=True)
        self.study_match = None
        self.set_message("партия начата заново: %s" % (finish or "позиция была окончена"),
                         "info")

    def maybe_engine_move(self) -> None:
        if not self.game_started or self.mode != MODE_PLAY or self.analyzing or self.engine_task or self.model_task:
            return
        if not self.at_live() or self.animation is not None or self.promotion is not None:
            return
        pos = self.live()
        if pos.game_result() or self.blocked:
            return
        if not self.engine_plays(pos.side_to_move()):
            return
        if self.refused[0] == pos.fen() or self.model_refused[0] == pos.fen():
            return   # движок или модель уже сказали, что этот ход не играют
        if time.monotonic() < self.auto_move_after:
            return
        if self.side_is_model(pos.side_to_move()):
            self.start_model_move()
            return
        client = self.ensure_engine()
        if client is None:
            return
        client.set_level(self.level_segment.value())
        if self.thinks_until_asked():
            self.start_open_thinking(client, pos.fen())
            return
        self.engine_think_start = time.monotonic()
        client.search(pos.fen(), movetime_ms=self.time_segment_value())
        self.arm_watchdog(self.time_segment_value())
        self.engine_task = "move"

    def search_basis(self, status) -> rules.Position | None:
        """Позиция, для которой движок ведёт этот поиск (скор относится к ней)."""
        if status is None or not status.search_fen:
            return None
        if status.search_fen == self.live().fen():
            return self.live()
        try:
            return rules.parse_fen(status.search_fen)
        except ValueError:
            return None

    def eval_applies(self) -> bool:
        """Относится ли сохранённая оценка к тому, что сейчас на доске.

        Соседнее полуградие этой же партии тоже допускается: пока движок не досчитал
        новую позицию, полоса держит последний скор — он про ту же игру, и менять
        знак из-за передачи хода нельзя.
        """
        if self.mode == MODE_EDIT or not self._last_eval_fen:
            return False
        if self._last_eval_fen == self.shown().fen():
            return True
        before = self.positions[self.view - 1].fen() if self.view > 0 else ""
        return self._last_eval_fen == before

    def poll_engine(self) -> None:
        client = self.engine
        if client is None:
            if self.engine_error:
                self.set_message(self.engine_error, "warn")
                self.engine_error = ""
            return
        status = client.poll()
        complaint = client.take_error()
        if complaint:
            if self.engine_task == "mark":
                # Расчёт ради знака не должен ронять ни анализ, ни партию: снимаем
                # только сам знак и его задачу.
                job, self.mark_job = self.mark_job, None
                self.engine_task = ""
                self.search_deadline = 0.0
                if job is not None:
                    if job["ply"] < len(self.mark_notes):
                        self.mark_notes[job["ply"]] = "движок не стал считать эту позицию"
                    self.mark_jobs = [item for item in self.mark_jobs
                                      if item["ply"] != job["ply"]]
                return
            # движок отверг позицию (или команду) — bestmove не придёт никогда.
            # Снимаем задачу и запоминаем позицию, чтобы автоход не запускал поиск заново.
            self.engine_task = ""
            self.search_deadline = 0.0
            if self.analyzing:
                self.analyzing = False
            self.refused = (self.live().fen(), complaint)
            self.set_message(complaint, "warn")
            return
        basis = self.search_basis(status)
        if status.lines and basis is not None:
            # Stockfish всегда говорит от имени стороны, которой ходит в позиции поиска.
            # Знак поправляем один раз — по позиции этого поиска, а не по текущей доске:
            # иначе строки завершившегося поиска начали бы «переворачиваться» при передаче
            # хода, и полоса оценки запрыгала бы от плюса к минусу.
            sign = 1 if basis.side_to_move() == rules.WHITE else -1
            centipawns = status.lines[0].centipawns()
            self._last_eval_cp = None if centipawns is None else sign * centipawns
            mate = status.lines[0].score_mate
            self._last_eval_mate = None if mate is None else sign * mate
            self._last_eval_fen = basis.fen()
            self._last_eval_side = basis.side_to_move()
            self._last_eval_line = status.lines[0]
            self._note_snapshot(basis, status.lines,
                                strong=bool(self.engine and
                                            self.engine.level.key == engine.FULL_LEVEL_KEY))
        if status.best and self.engine_task:
            task = self.engine_task
            self.engine_task = ""
            if task == "mark":
                # расчёт ради знака закончен: оформляем все знаки, для которых данных
                # уже достаточно, и отпускаем движка на его настоящий ход
                self.mark_job = None
                self.search_deadline = 0.0
                self._finish_mark_jobs()
            elif task == "advice":
                # расчёт ради стрелок закончен: его строки сняты выше, а ход человеку
                # мы не навязываем — стрелки лишь показывают лучший ход
                self.search_deadline = 0.0
            else:
                move = None
                if basis is None or basis.fen() != self.live().fen():
                    self.set_message("движок ответил для другой позиции — результат пропущен",
                                     "info")
                else:
                    try:
                        move = basis.resolve(status.best)
                    except ValueError:
                        self.set_message("движок предложил невозможный ход " + status.best,
                                         "warn")
                if task in ("move", "hint"):
                    self.search_deadline = 0.0
                if task == "hint" and move is not None:
                    self.hint_squares = (move.from_, move.to)
                    self.set_message("подсказка: " + self.live().san(move), "good")
                elif task == "move" and move is not None:
                    seconds = (time.monotonic() - self.engine_think_start
                               if self.engine_think_start else None)
                    self.engine_think_start = 0.0
                    self.apply_move(move, by_engine=True, think_seconds=seconds)
                    if self.both_machine():
                        self.auto_move_after = time.monotonic() + 0.45
            if self.both_machine() and not self.live().game_result():
                self.auto_move_after = time.monotonic() + 0.25

    # ------------------------------------------------------------------
    # события мыши/клавиатуры
    # ------------------------------------------------------------------
    def set_message(self, text: str, kind: str = "info") -> None:
        self.message = (text, kind)

    def widget_at(self, pixel: tuple[int, int]):
        for field in (self.fen_field, self.llm_field):
            if field is not None and field.contains(pixel):
                return field
        for icon in self.icons:
            if icon.contains(pixel):
                return icon
        for check in self.checks:
            if check.contains(pixel):
                return check
        for segmented in self.segmenteds:
            if segmented.rect.collidepoint(pixel):
                return segmented
        for button in self.buttons:
            if button.contains(pixel):
                return button
        return None

    def on_mouse_down(self, pixel: tuple[int, int], button: int) -> None:
        #: Windows/SDL дописывают к прокрутке колеса нажатия кнопок 4 и 5 точно в
        #: точку под курсором (боковые кнопки — шестью и седьмой). Окно отвечает на
        #: колесо событием MOUSEWHEEL, а эти нажатия кликами не считаются: иначе
        #: прокрутка ставила бы щётку на поле, брала этюды из списка и жалала кнопки
        if button not in (1, 2, 3):
            return
        if self.promotion is not None:
            for item in self.promotion["buttons"]:
                if item.rect.collidepoint(pixel):
                    self.apply_move(item.move)
                    self.promotion = None
                    return
            self.promotion = None
            self.set_message("превращение отменено", "warn")
            self.clear_selection()
            return

        if self.study_line_open and self.board_frame(self.board_view()).collidepoint(pixel):
            self.study_line_open = False
            self.set_message("решение этюда скрыто", "info")
            return
        if self.study_open and self.study_mouse_down(pixel):
            return
        if self.study_closed_rect is not None:
            #: нажим, пришедший сразу после того, как список этюдов закрыли кликом, —
            #: второй клик двойного нажатия: он не принадлежит ни доске, ни панели
            closed, self.study_closed_rect = self.study_closed_rect, None
            if closed.collidepoint(pixel):
                return

        #: в скринсейвере панели нет: клики принадлежат доске, а не её кнопкам
        widget = None if self.board_fullscreen else self.widget_at(pixel)
        if widget is not None:
            self.fen_field.active = widget is self.fen_field
            if self.llm_field is not None:
                self.llm_field.active = widget is self.llm_field
            if isinstance(widget, graphics.Button):
                self.act(widget.action)
            elif isinstance(widget, graphics.Segmented):
                index = widget.hit_index(pixel)
                if index is not None:
                    widget.selected = index
                    self.on_segmented(widget)
            elif isinstance(widget, graphics.Checkbox):
                self.act(widget.action)
            elif isinstance(widget, graphics.IconButton):
                self.act(widget.action)
            return

        view = self.board_view()
        sq = view.square_at(pixel)
        if sq is None:
            self.fen_field.active = False
            if self.llm_field is not None:
                self.llm_field.active = False
            self.clear_selection()
            return

        pos = self.shown()
        if self.mode == MODE_EDIT:
            if button == 3:
                self.edit_clear(sq)              # правая кнопка — убрать фигуру
                return
            if button == 2:
                self.pick_brush(sq)              # колесо/средняя кнопка — взять фигуру в щётку
                return
            if pos.piece(sq) and self.brush != BRUSH_ERASE:
                self.drag = {"from": sq, "letter": pos.piece(sq), "pixel": pixel}
                return
            self.apply_edit_tool(sq)             # пустая клетка или щётка «стереть»
            return

        if button != 1:
            # правая или средняя кнопка в игре ничего не делают — только снимают выделение
            self.clear_selection()
            return
        letter = pos.piece(sq)
        if self.selected is not None and self.selected != sq and sq in self.choices:
            # короткий путь: выбранная фигура уже знает этот ход
            if self.try_move(self.selected, sq):
                return
        if letter and self.human_plays(rules.color_of(letter)):
            self.select_square(sq)
            if self.selected is not None:
                self.drag = {"from": self.selected, "letter": letter, "pixel": pixel}
            return
        self.clear_selection()

    def on_mouse_up(self, pixel: tuple[int, int], button: int = 1) -> None:
        #: отпускать перетаскивание вправе только левая кнопка: иначе отпускание
        #: колеса или боковой кнопки уронило бы фигуру там, где её не несли
        if button != 1:
            return
        if self.drag is None:
            return
        drag, self.drag = self.drag, None
        view = self.board_view()
        sq = view.square_at(pixel)
        if self.mode == MODE_EDIT:
            if sq is not None:
                if sq == drag["from"]:
                    # отпустили на той же клетке — это клик, применяем выбранный инструмент
                    self.apply_edit_tool(sq)
                elif self.brush == BRUSH_ERASE:
                    self.edit_clear(drag["from"])
                else:
                    self.edit_move(drag["from"], sq)
            return
        if sq is None or sq == drag["from"]:
            return
        if not self.try_move(drag["from"], sq):
            #: неудачное место для фигуры — сухое «бум»; на свою фигуру бросок
            #: молчит: это не попытка сходить, а просто новый кандидат под курсором
            piece_letter = self.shown().piece(sq)
            if not (piece_letter and rules.color_of(piece_letter)
                    == rules.color_of(drag["letter"])):
                self.sounds.play("illegal")

    def on_segmented(self, widget: graphics.Segmented) -> None:
        if widget is self.level_segment:
            self.settings["level"] = widget.value()
            if self.engine is not None:
                self.engine.set_level(widget.value())
            self.set_message("уровень: " + widget.options[widget.selected][1], "info")
            if self.analyzing:
                self._start_analysis()
        elif widget is self.time_segment:
            self.settings["movetime_ms"] = self.time_segment_value()
            save_settings(self.settings)
            if self.engine is not None:
                self.engine.set_movetime(self.settings["movetime_ms"])
            if self.analyzing:
                self._start_analysis()
            elif self.engine_task == "move":
                # сменили время посреди расчёта: незавершённый поиск снимаем,
                # новый начнётся сам на следующем кадре — уже по новому варианту
                self.cancel_engine_search()
            self.set_message("время на ход: " +
                             ("без ограничения — движок сыграет по кнопке"
                              if self.thinks_until_asked()
                              else widget.options[widget.selected][1]), "info")
        elif widget is self.threads_segment:
            value = int(widget.value())
            self.settings["threads"] = value
            save_settings(self.settings)
            if self.engine is not None:
                self.engine.set_threads(value)
            self.set_message("ресурс: " + widget.options[widget.selected][1], "info")
            if self.analyzing:
                self._start_analysis()
        elif widget is self.hash_segment:
            value = int(widget.value())
            self.settings["hash_mb"] = value
            save_settings(self.settings)
            if self.engine is not None:
                self.engine.set_hash(value)
            self.set_message("ресурс: " + widget.options[widget.selected][1], "info")
            if self.analyzing:
                self._start_analysis()
        elif widget in self.role_segments.values():
            #: ряд «кто играет»: цвет берём из того ряда, по которому кликнули
            color = next(c for c, seg in self.role_segments.items() if seg is widget)
            self.set_role(color, widget.value())
        elif widget is self.edit_side_segment:
            self.edit_white = widget.value() == "white"
            self._after_edit()
            self.set_message("первыми ходят " + ("белые" if self.edit_white else "чёрные"), "info")

    # ------------------------------------------------------------------
    # этюды: база, список поверх доски и сверка партии с решением
    # ------------------------------------------------------------------
    def ensure_study_pool(self) -> list[studies.Study]:
        """База этюдов грузится один раз и не мешает запуску окна."""
        if self.study_pool is None:
            try:
                self.study_pool = studies.load_studies()
            except Exception as exc:
                self.study_error = str(exc)
                self.study_pool = []
        return self.study_pool

    def study_parts(self) -> dict:
        """Геометрия модального списка: он занимает рамку доски целиком."""
        frame = self.board_frame(self.board_view())
        inner = frame.inflate(-24, -24)
        title_h = self.assets.font(15, bold=True).get_linesize() + 4
        field = pygame.Rect(inner.x, inner.y + title_h, inner.width, 28)
        wish = pygame.Rect(inner.x, field.bottom + 6, inner.width, 26)
        top = wish.bottom + 10
        row_h = STUDY_ROW_HEIGHT
        rows = max(1, (inner.bottom - 44 - top) // row_h)
        return {"frame": frame, "inner": inner, "title_h": title_h, "field": field,
                "wish": wish, "rows": pygame.Rect(inner.x, top, inner.width, rows * row_h),
                "row_height": row_h, "row_count": rows,
                "prev": pygame.Rect(inner.right - 156, inner.bottom - 22, 72, 20),
                "next": pygame.Rect(inner.right - 78, inner.bottom - 22, 72, 20),
                "hint": pygame.Rect(inner.x, inner.bottom - 20, inner.width - 168, 18)}

    def study_hint_text(self, width: int) -> str:
        """Подпись под списком этюдов: самый подробный вариант, который умещается."""
        font = self.assets.font(13, bold=True)
        for text in STUDY_HINTS:
            if graphics.text_size(font, text)[0] <= width:
                return text
        return STUDY_HINTS[-1]

    def open_studies(self) -> None:
        """Список этюдов поверх доски (кнопка «Этюды…» или клавиша S)."""
        if self.study_open:
            self.close_studies("список этюдов закрыт")
            return
        pool = self.ensure_study_pool()
        if not pool:
            self.set_message("база этюдов недоступна: "
                             + (self.study_error or "нет файла " + studies.INDEX_FILE.name),
                             "warn")
            return
        self.promotion = None
        self.drag = None
        self.clear_selection()
        self.fen_field.active = False
        parts = self.study_parts()
        self.study_field = graphics.TextField(parts["field"], placeholder=STUDY_SEARCH_HINT,
                                              assets=self.assets)
        self.study_wish = graphics.Segmented(parts["wish"], studies.WISH_OPTIONS, 0, "study_wish")
        self.study_wish.set_value(self.study_wish_key)
        self.study_prev = graphics.Button(parts["prev"], "◀ назад", "study_prev")
        self.study_next = graphics.Button(parts["next"], "вперёд ▶", "study_next")
        self.study_open = True
        self.study_line_open = False
        self.study_cursor = 0
        self._study_refresh()
        self.set_message("этюдов в базе: %d — выберите этюд (Esc — закрыть)" % len(pool), "info")

    def close_studies(self, note: str = "") -> None:
        self.study_open = False
        self.study_field = None
        self.study_wish = None
        self.study_prev = None
        self.study_next = None
        self.study_rows = []
        self.study_window = []
        if note:
            self.set_message(note, "info")

    def _study_refresh(self) -> None:
        """Пересчитать отбор, страницу и прямоугольники строк списка."""
        if not self.study_open:
            return
        wish = self.study_wish.value() if self.study_wish is not None else "any"
        self.study_wish_key = wish
        text = self.study_field.value if self.study_field is not None else ""
        self.study_items = studies.filter_studies(self.ensure_study_pool(), text=text, wish=wish)
        parts = self.study_parts()
        size = parts["row_count"]
        total = len(self.study_items)
        self.study_pages = (total + size - 1) // size
        self.study_cursor = max(0, min(self.study_cursor, max(0, total - 1)))
        self.study_first = min((self.study_cursor // size) * size, max(0, total - size))
        self.study_window = self.study_items[self.study_first:self.study_first + size]
        rows = parts["rows"]
        self.study_rows = [(pygame.Rect(rows.x, rows.y + offset * parts["row_height"],
                                        rows.width, parts["row_height"] - 3),
                            self.study_first + offset)
                           for offset in range(len(self.study_window))]

    def study_page_step(self, delta: int) -> None:
        """Страница вперёд/назад: курсор перескакивает на строку вниз или вверх."""
        if not self.study_open or not self.study_items:
            return
        size = self.study_parts()["row_count"]
        self.study_cursor = max(0, min(self.study_cursor + delta * size,
                                       len(self.study_items) - 1))
        self._study_refresh()

    def study_mouse_down(self, pixel: tuple[int, int]) -> bool:
        """Клик внутри списка этюдов. True, если клик принадлежал списку."""
        parts = self.study_parts()
        if not parts["frame"].collidepoint(pixel):
            return False
        if not parts["inner"].collidepoint(pixel):
            return True                       # поля рамки: просто игнорируем
        if self.study_field is not None and self.study_field.contains(pixel):
            self.study_field.active = True
            return True
        if self.study_wish is not None:
            index = self.study_wish.hit_index(pixel)
            if index is not None:
                self.study_wish.selected = index
                self._study_refresh()
                return True
        for widget, delta in ((self.study_prev, -1), (self.study_next, +1)):
            if widget is not None and widget.contains(pixel):
                self.study_page_step(delta)
                return True
        for rect, item_index in self.study_rows:
            if rect.collidepoint(pixel):
                self.study_cursor = item_index
                self.choose_study(self.study_items[item_index])
                #: если список закрылся именно этим нажатием, следующий нажим в ту
                #: же рамку — второй клик двойного нажатия, а не клик по доске
                if not self.study_open:
                    self.study_closed_rect = parts["frame"]
                return True
        return True

    def study_key(self, event) -> bool:
        """Клавиши модального списка этюдов."""
        if not self.study_open:
            return False
        if event.key == pygame.K_ESCAPE:
            self.close_studies("список этюдов закрыт")
            return True
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if 0 <= self.study_cursor < len(self.study_items):
                self.choose_study(self.study_items[self.study_cursor])
            return True
        if event.key in (pygame.K_UP, pygame.K_DOWN):
            step = -1 if event.key == pygame.K_UP else 1
            self.study_cursor = max(0, min(self.study_cursor + step,
                                           max(0, len(self.study_items) - 1)))
            self._study_refresh()
            return True
        if event.key in (pygame.K_PAGEUP, pygame.K_PAGEDOWN):
            self.study_page_step(-1 if event.key == pygame.K_PAGEUP else 1)
            return True
        if self.study_field is not None and self.study_field.key_event(event):
            self._study_refresh()             # поиск отсеивает список на каждом символе
            return True
        return True

    def choose_study(self, study: studies.Study) -> None:
        """Взять этюд из списка: в расстановке — в редактор, в игре — новую партию."""
        try:
            position = rules.parse_fen(study.fen)
        except ValueError as exc:
            self.set_message("этюд не загружается: " + str(exc), "warn")
            return
        self.close_studies()
        self.active_study = study
        self.study_match = None
        self.study_note = ""
        self.promotion = None
        self.hint_squares = ()
        self.clear_selection()
        note = study.card() + " · решают " + ("белые" if study.solver_white else "чёрные")
        if self.mode == MODE_EDIT:
            self.edit_board = list(position.board)
            self.edit_white = position.white_to_move
            self.edit_castling = set(position.castling)
            self._refresh_legality()
            self._sync_fen_field()
            self._build_panel()
            self.set_message("этюд в расстановке: " + note + " — нажмите «Играть эту позицию»",
                             "good")
            return
        self.set_position(position)
        #: этюд решают тем цветом, что указан в нём, второй отдаём движку
        self.set_roles(ROLE_HUMAN if study.solver_white else ROLE_ENGINE,
                       ROLE_ENGINE if study.solver_white else ROLE_HUMAN)
        self._build_panel()                   # чтобы появилась строка кнопок этюда
        self.announce_engine_state("этюд взят: вы играете за %s · %s"
                                   % ("белых" if study.solver_white else "чёрных", note))

    def clear_study(self) -> None:
        """Снять этюд и вернуться к обычной партии."""
        self.active_study = None
        self.study_match = None
        self.study_note = ""
        self.study_line_open = False
        self.hint_squares = ()
        self._build_panel()
        self.set_message("этюд снят: обычная партия", "info")

    def study_show_next(self) -> None:
        """Подсветить следующий полуход решения (сам ход не играем)."""
        study = self.active_study
        if study is None:
            self.set_message("этюд не взят", "info")
            return
        if not self.at_live():
            self.set_message("вернитесь к последнему ходу (кнопка «позже >»)", "warn")
            return
        san = studies.expected_san(study, self.sans)
        if not san:
            self.set_message("решение этюда уже сыграно целиком", "good")
            return
        move = studies.expected_move(study, self.sans)
        if move is None:
            self.set_message("дальше по решению этюда ход невозможен: вы свернули с линии",
                             "warn")
            return
        self.hint_squares = (move.from_, move.to)
        self.set_message("следующий ход решения этюда: %s (клетки подсвечены)" % san, "info")

    def study_show_solution(self) -> None:
        """Показать решение этюда поверх доски."""
        if self.active_study is None:
            self.set_message("этюд не взят", "info")
            return
        self.study_line_open = not self.study_line_open
        if self.study_line_open:
            self.study_open = False
        self.set_message("решение этюда показано (Esc или клик по доске — скрыть)", "info")

    def _study_progress(self) -> None:
        """Сверить сыгранные полуходы с решением этюда и сообщить об изменении."""
        study = self.active_study
        if study is None or self.mode != MODE_PLAY:
            self.study_match = None
            self.study_note = ""
            return
        match = studies.match_line(study, self.sans)
        before = self.study_match
        self.study_match = match
        self.study_note = study.brief() + " · " + match.short()
        if self.sans and (before is None or before.matched != match.matched
                          or before.diverged != match.diverged):
            self.set_message(match.phrase(), "warn" if match.diverged else "good")

    def act(self, action: str) -> None:
        if action == "analyze":
            self.toggle_analysis()
        elif action == "engine_move":
            self.engine_move_now()
        elif action == "stop":
            if not self.game_started:
                self.game_started = True
                if self.analyzing:
                    self.analyzing = False
                    self._stop_analysis_search()
                self.auto_move_after = time.monotonic()
                self.set_message("партия начата", "good")
            else:
                self.game_started = False
                self.engine_stop()
                self.cancel_model_move()
                self.analyzing = False
                if self.engine is not None:
                    self.engine.status = engine.EngineStatus()
                self.set_message("партия остановлена", "info")
        elif action == "hint":
            self.show_hint()
        elif action == "marks":
            self.toggle_marks()
        elif action == "arrows":
            self.toggle_arrows()
        elif action == "fullscreen":
            if self.mode == MODE_PLAY:
                self.toggle_fullscreen()
            else:
                self.set_message("поле на весь экран доступно в режиме партии", "warn")
        elif action == "auto_restart":
            self.toggle_auto_restart()
        elif action == "sounds":
            self.toggle_sounds()
        elif action == "llm_models":
            self.on_llm_button()
        elif action == "model_pick_white":
            self.cycle_model(rules.WHITE)
        elif action == "model_pick_black":
            self.cycle_model(rules.BLACK)
        elif action == "server_pick_white":
            self.cycle_server(rules.WHITE)
        elif action == "server_pick_black":
            self.cycle_server(rules.BLACK)
        elif action == "apply_llm_url":
            self.apply_llm_url()
        elif action == "new":
            self.set_position(self.start.copy(), preserve_start=True)
            self.set_message("новая партия из текущей позиции", "info")
        elif action == "undo":
            self.undo()
        elif action == "flip":
            self.flipped = not self.flipped
        elif action == "mode_edit":
            self.enter_edit()
        elif action == "edit_play":
            self.enter_play()
        elif action == "edit_start":
            self.edit_start_position()
        elif action == "edit_clear":
            self.edit_clear_board()
        elif action == "edit_mirror":
            self.edit_mirror()
        elif action == "load_fen":
            self.load_fen()
        elif action == "copy_fen":
            self.copy_to_clipboard(self.current_fen())
        elif action == "copy_pgn":
            self.copy_to_clipboard(self.pgn_text())
        elif action == "study_open":
            self.open_studies()
        elif action == "study_hint":
            self.study_show_next()
        elif action == "study_line":
            self.study_show_solution()
        elif action == "study_off":
            self.clear_study()
        elif action == "prev":
            self.jump(-1)
        elif action == "next":
            self.jump(+1)
        elif action.startswith("brush:"):
            tool = action[6:]
            self.brush = tool
            if tool in BRUSH_TOOLS:
                self.set_message("инструмент: " + TOOL_LABELS[tool], "info")
            else:
                self.edit_color = rules.color_of(tool)
                self.set_message("щётка: %s (%s)" % (
                    graphics.KIND_LETTER[rules.kind_of(tool)],
                    "белая" if rules.color_of(tool) == rules.WHITE else "чёрная"), "info")
            self._after_edit()
        elif action.startswith("castle:"):
            tag = action[7:]
            if tag in self.edit_castling:
                self.edit_castling.discard(tag)
            else:
                self.edit_castling.add(tag)
            self._after_edit()

    #: клавиши-переключатели режима: удержание такой клавиши не должно менять режим
    #: несколько раз подряд. Стрелки сюда не входят: их держат, чтобы листать историю.
    ONE_SHOT_KEYS = (pygame.K_ESCAPE, pygame.K_SPACE, pygame.K_F11,
                     pygame.K_m, pygame.K_b, pygame.K_f, pygame.K_a)

    def hotkey_repeat(self, event, repeat: bool) -> bool:
        """Этот отклик — автоповтор удержания, а не новое нажатие переключателя.

        Пока клавишу держат, клавиатура досылает KEYDOWN сама (`pygame.key.set_repeat`),
        и переключатели режима от этого успевали развернуть поле и тут же вернуть его
        обратно. Автоповтор видно по тому, что клавишу ещё не отпустили (KEYUP учтён
        в главном цикле). В расстановке буквы палитры (среди них есть B) выбирают
        фигуру, а не режим — их оставляем как есть.
        """
        if not repeat or event.key not in self.ONE_SHOT_KEYS:
            return False
        return not (self.mode == MODE_EDIT and event.key in self.EDIT_KEY_KINDS)

    def on_key(self, event, repeat: bool = False) -> None:
        mods = event.mod
        ctrl = bool(mods & (pygame.KCTRL_MASK if hasattr(pygame, "KCTRL_MASK") else 0))
        if (self.llm_field is not None and self.llm_field.active
                and event.key not in (pygame.K_ESCAPE,)):
            #: набор адреса сервера: Enter применяет, Ctrl+V вставляет,
            #: стрелки не доходят до игры (↓ иначе отменяла бы ход прямо в поле)
            if event.key == pygame.K_v and ctrl:
                text = self.paste_from_clipboard()
                if text:
                    self.llm_field.set_value(text)
                return
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.apply_llm_url()
                self.llm_field.active = False
                return
            if self.llm_field.key_event(event):
                return
            if event.key in (pygame.K_UP, pygame.K_DOWN):
                return
        if self.fen_field.active and event.key not in (pygame.K_ESCAPE,):
            if event.key == pygame.K_v and ctrl:
                text = self.paste_from_clipboard()
                if text:
                    self.fen_field.set_value(text)
                    self.load_fen(text)
                return
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.load_fen()
                self.fen_field.active = False
                return
            if self.fen_field.key_event(event):
                return
            if event.key in (pygame.K_UP, pygame.K_DOWN):
                #: вниз/вверх внутри поля FEN не должны доходить до игры:
                #: иначе ↓ отменила бы ход прямо во время набора позиции
                return
        if self.promotion is not None:
            table = {pygame.K_q: 0, pygame.K_r: 1, pygame.K_b: 2, pygame.K_n: 3}
            if event.key in table and table[event.key] < len(self.promotion["options"]):
                self.apply_move(self.promotion["options"][table[event.key]])
                self.promotion = None
                return
            if event.key == pygame.K_ESCAPE:
                self.promotion = None
                self.clear_selection()
                return
            return
        if self.study_line_open:
            if event.key in (pygame.K_ESCAPE, pygame.K_SPACE, pygame.K_RETURN,
                             pygame.K_s):
                self.study_line_open = False
                self.set_message("решение этюда скрыто", "info")
            return
        if self.study_key(event):
            return
        if ctrl and event.key == pygame.K_v:
            text = self.paste_from_clipboard()
            if text:
                self.fen_field.set_value(text)
                self.load_fen(text)
            return
        #: удержание клавиши-переключателя даёт один отклик, а не несколько щелчков
        if self.hotkey_repeat(event, repeat):
            return
        if event.key == pygame.K_ESCAPE:
            if self.board_fullscreen:
                #: Esc сворачивает скринсейвер: поле возвращается в окно с панелью, как F11
                self.toggle_fullscreen()
                return
            self.clear_selection()
            self.fen_field.active = False
            if self.llm_field is not None:
                self.llm_field.active = False
        elif event.key == pygame.K_SPACE:
            self.toggle_analysis()
        elif event.key in (pygame.K_u, pygame.K_DOWN):
            #: стрелка вниз делает то же, что `U`: отмена одного или двух полуходов.
            #: В модальном списке этюдов ↓ не доходит досюда — она там двигает выбор
            self.undo()
        elif event.key == pygame.K_f:
            self.flipped = not self.flipped
        elif event.key == pygame.K_s and not ctrl:
            self.open_studies()
        elif event.key == pygame.K_m and self.mode == MODE_PLAY:
            self.toggle_marks()
        elif event.key == pygame.K_b and self.mode == MODE_PLAY:
            self.toggle_arrows()
        elif event.key == pygame.K_F11 and self.mode == MODE_PLAY:
            #: режим скринсейвера: поле на весь экран, панель и подписи скрыты
            self.toggle_fullscreen()
        elif event.key == pygame.K_a and self.mode == MODE_PLAY and not ctrl:
            self.toggle_auto_restart()
        elif event.key == pygame.K_e:
            if self.mode == MODE_PLAY:
                self.enter_edit()
            else:
                self.act("edit_play")
        elif event.key in (pygame.K_LEFT, pygame.K_RIGHT):
            self.jump(-1 if event.key == pygame.K_LEFT else 1)
        elif event.key in (pygame.K_DELETE, pygame.K_BACKSPACE) and self.mode == MODE_EDIT:
            view = self.board_view()
            sq = view.square_at(pygame.mouse.get_pos())
            if sq is not None:
                self.edit_clear(sq)
        elif self.mode == MODE_EDIT and not ctrl:
            self.pick_tool_from_key(event)

    #: клавиши выбора фигуры (Shift — чёрные) и инструментов в режиме расстановки
    EDIT_KEY_KINDS = {pygame.K_k: "K", pygame.K_q: "Q", pygame.K_r: "R",
                      pygame.K_b: "B", pygame.K_n: "N", pygame.K_p: "P"}
    EDIT_KEY_TOOLS = {pygame.K_d: BRUSH_ERASE, pygame.K_c: BRUSH_COLOR, pygame.K_v: BRUSH_PICK}

    def pick_tool_from_key(self, event: pygame.event.Event) -> None:
        """Клавиши палитры: K Q R B N P — фигура (Shift — чёрные), D/C/V — инструменты."""
        if event.key in self.EDIT_KEY_KINDS:
            kind = self.EDIT_KEY_KINDS[event.key]
            letter = kind if not (event.mod & pygame.KMOD_SHIFT) else kind.lower()
            self.act("brush:" + letter)
        elif event.key in self.EDIT_KEY_TOOLS:
            self.act("brush:" + self.EDIT_KEY_TOOLS[event.key])

    # ------------------------------------------------------------------
    # анимация и обновление кадра
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # размер поля: обычный из настроек и развёрнутый на весь экран
    # ------------------------------------------------------------------
    def window_size(self) -> tuple[int, int]:
        """Фактический размер окна: в полноэкранном режиме он равен размеру экрана."""
        surface = pygame.display.get_surface()
        return surface.get_size() if surface is not None else (WINDOW_W, WINDOW_H)

    def fullscreen_cell(self) -> int:
        """Клетка, при которой поле вместе с рамкой заполняет окно по высоте."""
        return self.cell_for_height(self.window_size()[1])

    @staticmethod
    def cell_for_height(height: int) -> int:
        """Клетка для окна такой высоты.

        Рамка выступает за клеточное поле на `cell // 3`, поэтому нужная высота —
        восемь клеток плюс этот выступ; у нижнего края оставляем полосу, в которой
        стоит строка состояния с последним ходом.
        """
        limit = height - 2 * MARGIN - FULLSCREEN_NOTE_BAND
        cell = max(1, int(limit * 3 / 25))
        while cell > 1 and 8 * cell + cell // 3 > limit:
            cell -= 1
        return max(24, cell)

    def warm_pieces(self, cell: int) -> None:
        """Спрайты фигур нужного размера готовим сразу, а не при первой отрисовке."""
        for kind in rules.PIECE_KINDS:
            for color in (rules.WHITE, rules.BLACK):
                self.assets.piece(kind, color, cell)

    def board_cell(self) -> int:
        """Размер клетки: развёрнутый на весь экран или обычный из настроек."""
        return self.fullscreen_cell() if self.board_fullscreen else int(self.settings["cell"])

    def desktop_mode(self) -> tuple[int, int]:
        """Разрешение экрана, на котором работаем; (0, 0) — узнать не удалось.

        `pygame.display.Info()` при открытом окне возвращает размер самого окна, а нужен
        размер экрана: `get_desktop_sizes()` даёт его независимо от окна. Первым в списке
        идёт основной экран — окно у нас создаётся именно на нём.
        """
        try:
            sizes = pygame.display.get_desktop_sizes()
        except (AttributeError, pygame.error):
            sizes = ()
        if sizes:
            return (int(sizes[0][0]), int(sizes[0][1]))
        if pygame.display.get_surface() is None:   # окна ещё нет: Info() покажет экран
            info = pygame.display.Info()
            return (info.current_w, info.current_h)
        return (0, 0)

    def sync_window_fullscreen(self) -> None:
        """Окно следует за режимом поля: в скринсейвере оно растянуто на весь экран.

        Режим берём «поверх рабочего стола»: окно ставим ровно в разрешение экрана,
        и тогда pygame переводит его в полноэкранный вид без смены видеорежима
        монитора. `pygame.display.toggle_fullscreen()` при окне другого размера
        просит у монитора новое разрешение — пока драйвер и монитор договариваются,
        экран гаснет на секунду. Отказ тоже не ошибка: поле развёрнуто внутри окна.
        """
        if self.window_fullscreen == self.board_fullscreen:
            return
        self.desktop_size = self.desktop_mode()   # разрешение могли сменить: снимаем заново
        desktop_known = self.desktop_size[0] > 0 and self.desktop_size[1] > 0
        try:
            if self.board_fullscreen and desktop_known:
                self.screen = pygame.display.set_mode(self.desktop_size,
                                                      pygame.FULLSCREEN | pygame.NOFRAME)
            elif self.board_fullscreen:
                pygame.display.toggle_fullscreen()   # разрешение неизвестно — прежний способ
            else:
                self.unmaximize_window()   # развернутое окно не принимает новый размер
                self.screen = pygame.display.set_mode((WINDOW_W, WINDOW_H))
        except pygame.error:
            self.set_message("полноэкранный режим недоступен: поле развёрнуто внутри окна",
                             "warn")
            return
        pygame.display.set_caption(WINDOW_TITLE)   # смена размера окна подпись сбрасывает
        # WINDOWMAXIMIZED может прийти уже после set_mode; игнорируем его как
        # запоздалый отклик смены режима, иначе возврат немедленно развернётся снова.
        self.fullscreen_transition_until = time.monotonic() + 0.35
        self.window_fullscreen = self.board_fullscreen
        if not self.board_fullscreen:
            self.allow_maximize_button()   # pygame пересобрал стили — возвращаем кнопку
        surface = pygame.display.get_surface()
        if surface is not None:
            self.screen = surface

    def window_handle(self) -> int:
        """Дескриптор окна Windows по его заголовку; 0 — не Windows или окно не нашлось."""
        if sys.platform != "win32":
            return 0
        try:
            return int(ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE))
        except (AttributeError, OSError):
            return 0

    def allow_maximize_button(self) -> None:
        """Делает кнопку «развернуть» в заголовке окна рабочей.

        Окно у нас фиксированного размера без рамки перетаскивания, и Windows из-за
        этого держит кнопку серой. Приставляем стилю окна WS_MAXIMIZEBOX: кнопка
        становится рабочей, растянуть окно мышью по-прежнему нельзя. Нажатие приходит
        событием `WINDOWMAXIMIZED`, и мы разворачиваем поле как по F11.
        """
        hwnd = self.window_handle()
        if not hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            if style & WS_MAXIMIZEBOX:
                return
            user32.SetWindowLongW(hwnd, GWL_STYLE, style | WS_MAXIMIZEBOX)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                                SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_FRAMECHANGED)
        except (AttributeError, OSError):
            pass

    def unmaximize_window(self) -> None:
        """Снимает с окна состояние «развернуто», чтобы вернулся его обычный размер."""
        hwnd = self.window_handle()
        if not hwnd:
            return
        try:
            ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
        except (AttributeError, OSError):
            pass

    def on_window_maximized(self) -> None:
        """Не даём системному maximize прятать панель.

        Полноэкранный режим включается только явным F11/галкой. Windows может
        прислать WINDOWMAXIMIZED при возврате фокуса или после смены SDL-режима;
        превращать такое событие в F11 было причиной повторного исчезновения панели.
        """
        self.unmaximize_window()
        if self.board_fullscreen:
            self.board_fullscreen = False
            self.settings["fullscreen_board"] = False
            save_settings(self.settings)
            # Оставляем старое состояние window_fullscreen, чтобы sync реально
            # вернул SDL-поверхность к обычным 1240x830.
            self.sync_window_fullscreen()
            self.cell = int(self.settings["cell"])
            self._build_panel()

    def toggle_fullscreen(self) -> None:
        """Развернуть игровое поле на весь экран (режим скринсейвера) или вернуть вид с панелью."""
        now = pygame.time.get_ticks()
        if now - self.fullscreen_switch_at < FULLSCREEN_DEBOUNCE_MS:
            #: двойной отклик одного нажатия (или двойной клик по галке): режим уже
            #: переключили, второй раз он щёлкнул бы туда-обратно и моргнул экраном
            return
        self.fullscreen_switch_at = now
        self.board_fullscreen = not self.board_fullscreen
        self.settings["fullscreen_board"] = self.board_fullscreen
        save_settings(self.settings)
        self.sync_window_fullscreen()
        self.cell = self.board_cell()
        self.clear_selection()
        self.drag = None
        self.animation = None
        self.promotion = None
        self.hint_squares = ()
        self.mark_chip = None
        self._build_panel()
        self.set_message("скринсейвер: поле на весь экран, панель скрыта · F11 или Esc — вернуть"
                         if self.board_fullscreen else "обычный вид: панель и подписи на месте",
                         "info")

    #: насколько рамка доски выступает за клеточное поле (как inflate в draw_field)
    def frame_overhang(self) -> int:
        return (self.cell // 3 + 1) // 2

    def board_frame(self, view: graphics.BoardView) -> pygame.Rect:
        """прямоугольник рамки, которая рисуется вокруг клеточного поля"""
        return view.rect.inflate(self.cell // 3, self.cell // 3)

    def header_bottom(self) -> int:
        """нижний край подписей над доской: заголовок и строка с ФЕН"""
        heights = (self.assets.font(15, bold=True).get_height(),
                   self.assets.font(13).get_height())
        return MARGIN + max(heights)

    def player_label_band(self) -> int:
        """полоса подписи «кто играет» у края доски: строка имени плюс зазор до рамки"""
        return self.assets.font(13, bold=True).get_linesize() + 6

    def plain_frame_bottom(self) -> int:
        """нижний край рамки доски, если ряда взятых фигур сверху ещё нет"""
        overhang = self.frame_overhang()
        top = max(MARGIN + 26, self.header_bottom() + 6 + self.player_label_band() + overhang)
        return top + 8 * self.cell + overhang

    def notes_block_height(self) -> int:
        """сколько места под доской забирают строка состояния и подсказка клавиш"""
        hot_lines = 2 * self.assets.font(14, bold=True).get_linesize()
        return 8 + 20 + 6 + hot_lines

    def tray_height(self) -> int:
        """высота ряда взятых фигур; 0 — если два ряда вместе с подписями не влезают"""
        if self.board_fullscreen:
            return 0          # в скринсейвере поле заняло весь экран, рядов нет
        wanted = max(graphics.TRAY_MIN_HEIGHT,
                     int(round(self.cell * graphics.TRAY_HEIGHT_RATIO)))
        #: верхняя полоса имени уже учтена в plain_frame_bottom, вычитаем нижнюю
        spare = (WINDOW_H - MARGIN) - (self.plain_frame_bottom()
                                       + self.player_label_band()
                                       + self.notes_block_height())
        height = min(wanted, (spare - 12) // 2)
        #: тоньше минимума ряд не читается: лучше совсем без рядов, как при крупной клетке
        return height if height >= graphics.TRAY_MIN_HEIGHT else 0

    def tray_block(self) -> int:
        """насколько доска уезжает вниз из-за верхнего ряда (0, если рядов нет)"""
        height = self.tray_height()
        return 0 if height <= 0 else height + 6

    def board_view(self) -> graphics.BoardView:
        """доска опускается настолько, чтобы её рамка не накрыла подписи сверху и ряд взятых фигур"""
        if self.board_fullscreen:
            #: поле стоит по центру окна: по горизонтали оно влезает целиком,
            #: по высоте — вместе с выступом рамки, оставляя полосу под строку состояния
            width, height = self.window_size()
            center = (height - FULLSCREEN_NOTE_BAND) // 2
            return graphics.BoardView(origin=((width - 8 * self.cell) // 2,
                                             center - 4 * self.cell),
                                      cell=self.cell, flipped=self.flipped)
        top = max(MARGIN + 26,
                  self.header_bottom() + 6 + self.tray_block() + self.player_label_band()
                  + self.frame_overhang())
        return graphics.BoardView(origin=(MARGIN + 6, top),
                                  cell=self.cell, flipped=self.flipped)

    def tray_right(self, view: graphics.BoardView, frame: pygame.Rect) -> int:
        """Правый край ряда взятых фигур.

        Цифра оценки над полосой и подпись «оценка» под ней шире самой полосы и
        свисают влево за её левый край — ряд обязан остановиться до них.
        """
        bar = self.eval_bar_rect(view)
        caption = self.assets.font(12, bold=True).size(graphics.EVAL_CAPTION)[0]
        spill = max((caption - bar.width) // 2, graphics.EVAL_LABEL_EXTRA // 2) + 6
        return max(frame.left + self.cell, bar.left - spill)

    def captured_tray_rects(self, view: graphics.BoardView
                            ) -> tuple[pygame.Rect | None, pygame.Rect | None]:
        """ряды взятых фигур: верхний — над подписью верха, нижний — под подписью низа"""
        height = self.tray_height()
        if height <= 0:
            return None, None
        frame = self.board_frame(view)
        width = self.tray_right(view, frame) - frame.left
        band = self.player_label_band()
        return (pygame.Rect(frame.left, self.header_bottom() + 6, width, height),
                pygame.Rect(frame.left, frame.bottom + band + 4, width, height))

    def notes_base(self, view: graphics.BoardView) -> int:
        """от чего отсчитываем строку состояния и подсказку клавиш: от нижнего ряда фигур"""
        _, bottom = self.captured_tray_rects(view)
        if bottom is not None:
            return bottom.bottom
        #: рядов нет — под доской всё равно остаётся полоса подписи игрока
        return self.board_frame(view).bottom + self.player_label_band()

    def update(self) -> None:
        if self.panel_dirty:
            #: сервер назвал модели — пересобираем панель, но только когда эти
            #: имена где-то подписаны: строки выбора модели есть у сторон-моделей.
            #: если человек в это время печатает FEN, его текст и курсор сохраняем
            self.panel_dirty = False
            if self.mode == MODE_PLAY and self.uses_model():
                field = self.fen_field
                typed = field.value if field is not None else ""
                was_active = bool(field.active) if field is not None else False
                self._build_panel()
                if was_active and typed and self.fen_field is not None:
                    self.fen_field.set_value(typed)
                    self.fen_field.active = True
        try:
            result = self.model_settings_results.get_nowait()
        except queue.Empty:
            result = None
        if result is not None:
            variants = result.get("variants", {})
            profiles = [item for item in self.settings.get("llm_profiles", [])
                        if isinstance(item, dict) and str(item.get("url", "")).strip()]
            for variant in (1, 2):
                item = variants.get(str(variant), {})
                url = llm.normalize_base(item.get("base_url"))
                key = str(item.get("api_key") or "")
                model = str(item.get("model") or "")
                self.settings["llm_variant%d_url" % variant] = url
                self.settings["llm_variant%d_key" % variant] = key
                self.settings["llm_variant%d_model" % variant] = model
                if url:
                    profiles = [p for p in profiles if llm.normalize_base(p.get("url")) != url]
                    profiles.insert(0, {"url": url, "key": key})
                    self.llm_models_by_server.pop(url, None)
            self.settings["llm_profiles"] = profiles[:20]
            save_settings(self.settings)
            self.llm_error = ""
            self._build_panel()
            self.ensure_side_models()
            self.set_message("настройки двух вариантов сохранены", "good")
        if self.pending_action == "model_move" and self.llm_model:
            #: сервер назвал модель — отложенный ход модели стартует сам
            self.pending_action = ""
            self.start_model_move()
        if self.engine is not None and self.pending_action and \
                self.pending_action != "model_move":
            action, self.pending_action = self.pending_action, ""
            if action == "analyze":
                self._start_analysis()
            elif action == "move":
                self.engine_move_now()
            elif action == "hint":
                self.show_hint()
        if self.animation is not None:
            elapsed = pygame.time.get_ticks() - self.animation["start"]
            if elapsed >= self.animation["duration"]:
                self.animation = None
        self.poll_engine()
        self.poll_model()
        self.retry_model_move()
        self.tick_marks()
        self.tick_arrows()
        self.maybe_engine_move()
        self.maybe_auto_restart()
        if self.engine_task and self.search_deadline and time.monotonic() > self.search_deadline:
            self.engine_task = ""
            self.engine_stop()
            self.set_message("движок не ответил за отведённое время — поиск прерван", "warn")
        self._study_progress()

    def arm_watchdog(self, movetime_ms: int) -> None:
        """Сколько ждать bestmove перед принудительной остановкой поиска."""
        self.search_deadline = time.monotonic() + movetime_ms / 1000.0 + 15.0

    # ------------------------------------------------------------------
    # отрисовка
    # ------------------------------------------------------------------
    def _build_promotion_buttons(self) -> None:
        view = self.board_view()
        side = self.promotion["side"]
        width, height = 62, 74
        total = width * len(self.promotion["options"]) + 12
        left = view.rect.centerx - total // 2
        top = view.rect.centery - height // 2
        buttons = []
        for index, move in enumerate(self.promotion["options"]):
            rect = pygame.Rect(left + index * (width + 4), top, width, height)
            item = graphics.IconButton(rect, "promo",
                                       rules.KIND_NAMES[rules.kind_of(move.promo or "Q")],
                                       self.assets.piece(move.promo or "Q", side, 44))
            item.move = move  # type: ignore[attr-defined]
            buttons.append(item)
        self.promotion["buttons"] = buttons

    def draw_board(self, view: graphics.BoardView) -> None:
        pos = self.shown()
        self.renderer.draw_field(self.screen, view, self.theme)
        last = None
        if self.mode == MODE_PLAY and self.view > 0:
            move = self.moves[self.view - 1]
            last = (move.from_, move.to)
        check_square = None
        if pos.in_check():
            check_square = pos.king_square(pos.side_to_move())
        targets = [sq for sq in self.choices if not pos.piece(sq) or sq != self.selected]
        capturing = [sq for sq in self.choices if pos.piece(sq)]
        self.renderer.paint_overlay(self.screen, view, self.theme,
                                    selected=self.selected,
                                    targets=targets, capturing=capturing,
                                    last_move=last, check_square=check_square,
                                    hint=self.hint_squares)
        skip: set[int] = set()
        if self.animation:
            skip.add(self.animation["to"])
        if self.drag is not None:
            skip.add(self.drag["from"])
        self.renderer.draw_pieces(self.screen, view, pos, hide=None, skip=skip)
        if self.animation:
            progress = min(1.0, (pygame.time.get_ticks() - self.animation["start"])
                           / self.animation["duration"])
            self.renderer.draw_animation(self.screen, view, self.animation["letter"],
                                         self.animation["from"], self.animation["to"], progress)
        if self.drag:
            self.renderer.draw_drag(self.screen, view, self.drag["letter"],
                                    pygame.mouse.get_pos())
        # стрелки лучших посчитанных ходов — тонким слоем поверх фигур
        self.board_arrows = []
        if (self.arrows_on and self.mode == MODE_PLAY and not self.animation
                and self.drag is None):
            pairs = self.arrow_moves(pos)
            if pairs:
                self.board_arrows = self.renderer.draw_best_arrows(
                    self.screen, view, self.theme, pairs)
        # знак оценки хода — маленьким ярлыком у клетки, куда сходила фигура
        self.mark_chip = None
        if last is not None and self.marks_on and not self.animation:
            glyph = self.mark_glyph(self.view - 1)
            if glyph:
                self.mark_chip = self.renderer.draw_move_mark(
                    self.screen, view, self.theme, last[1], glyph, self.mark_color(glyph))
        if self.mode == MODE_EDIT:
            self.draw_edit_cursor(view)
        if self.promotion is not None:
            self.draw_promotion()

    def draw_edit_cursor(self, view: graphics.BoardView) -> None:
        """Подсветка клетки под курсором в режиме расстановки."""
        pixel = pygame.mouse.get_pos()
        sq = view.square_at(pixel)
        if sq is None or self.drag is not None:
            return
        x, y = view.pixel_of(sq)
        pygame.draw.rect(self.screen, self.theme.accent, (x + 2, y + 2, self.cell - 4, self.cell - 4),
                         2, 4)
        tool = self.brush
        if tool and tool not in BRUSH_TOOLS:
            sprite = self.assets.piece(rules.kind_of(tool), rules.color_of(tool),
                                       int(self.cell * 0.7))
            cx, cy = view.center_of(sq)
            self.screen.blit(sprite, (cx - sprite.get_width() // 2, cy - sprite.get_height() // 2))
        elif tool == BRUSH_ERASE:
            # перечёркнутая клетка — щётка «стереть»
            inset = max(10, self.cell // 6)
            pygame.draw.line(self.screen, self.theme.warning, (x + inset, y + inset),
                             (x + self.cell - inset, y + self.cell - inset), 3)
            pygame.draw.line(self.screen, self.theme.warning, (x + self.cell - inset, y + inset),
                             (x + inset, y + self.cell - inset), 3)
        elif tool == BRUSH_COLOR:
            pygame.draw.circle(self.screen, self.theme.warning,
                               (x + self.cell // 2, y + self.cell // 2), max(8, self.cell // 3), 3)

    def draw_promotion(self) -> None:
        view = self.board_view()
        buttons = self.promotion.get("buttons") or []
        if not buttons:
            return
        left = min(item.rect.left for item in buttons) - 8
        top = min(item.rect.top for item in buttons) - 26
        width = sum(item.rect.width for item in buttons) + 4 * (len(buttons) - 1) + 16
        rect = pygame.Rect(left, top, width, buttons[0].rect.height + 40)
        pygame.draw.rect(self.screen, self.theme.panel, rect, border_radius=8)
        pygame.draw.rect(self.screen, self.theme.panel_line, rect, 1, 8)
        font = self.assets.font(13, bold=True)
        graphics.draw_text(self.screen, font, "Чем превратить пешку?",
                           (rect.x + 10, rect.y + 6), self.theme.text)
        for item in buttons:
            item.draw(self.screen, self.assets, self.theme)

    def draw_panel(self) -> None:
        theme = self.theme
        for section in self.sections:
            section.draw(self.screen, self.assets, theme)
        for button in self.buttons:
            if button.action == "analyze":
                button.active = self.analyzing
            if button.action == "llm_models":
                button.label = "настройка моделей"
                button.rect.width = min(button.rect.width, 180)
            if button.action == "stop":
                button.label = "Стоп" if self.game_started else "Старт"
                button.danger = self.game_started
            button.draw(self.screen, self.assets, theme)
        for widget in self.segmenteds:
            widget.draw(self.screen, self.assets, theme)
        for check in self.checks:
            #: галка живёт состоянием режима: переключатели не пересобирают панель,
            #: и подпись обязана обновляться каждый кадр — так видит и клик мышью,
            #: и клавишу A; панель после F11 пересобирается, но галка не полагается на это
            if check.action == "marks":
                check.checked = self.marks_on
            elif check.action == "arrows":
                check.checked = self.arrows_on
            elif check.action == "auto_restart":
                check.checked = self.auto_restart
            elif check.action == "sounds":
                check.checked = self.sounds.enabled
            elif check.action == "fullscreen":
                check.checked = self.board_fullscreen
            check.draw(self.screen, self.assets, theme)
        for icon in self.icons:
            icon.draw(self.screen, self.assets, theme)
        self.fen_field.draw(self.screen, self.assets, theme)
        if self.llm_field is not None:
            self.llm_field.draw(self.screen, self.assets, theme)

        engine_status = self.engine.status if self.engine is not None else None
        lines = self.engine_info_lines(engine_status)
        if self.active_study is not None:
            # последняя строка панели остаётся за этюдом
            lines = lines[:max(0, len(self.info_rows) - 1)]
        font = self.assets.font(14, bold=True)
        for index, (rect, _) in enumerate(self.info_rows):
            if index < len(lines):
                text, style = lines[index]
                color = {"muted": theme.text, "warn": theme.warning}.get(style, theme.text)
                graphics.draw_text(self.screen, font,
                                   text, (rect.x, rect.y), color, rect.width)
        self.draw_movelist()
        self.draw_setup_note()
        self.draw_study_note()

    def score_phrase(self, line, sign: int) -> str:
        """Оценка одной строкой в глазах белых: плюс — перевес белых, минус — чёрных.

        Stockfish выдаёт скор в зависимости от того, какой стороне ходить, поэтому
        знак поправляется на месте: и полоса оценки, и эта строка не меняют смысл
        при передаче хода.
        """
        return engine.score_phrase(line, rules.WHITE if sign > 0 else rules.BLACK)

    def engine_info_lines(self, status) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        level = engine.level_by_key(self.level_segment.value())
        threads = (self.engine.threads if self.engine is not None
                   else int(self.settings.get("threads", 0)))
        hash_mb = (self.engine.hash_mb if self.engine is not None
                   else int(self.settings.get("hash_mb", 0)))
        head = ("уровень: %s · %s · движок: %s · таблицы %d МБ" %
                (level.label, self.move_time_label(),
                 threads_label(threads), hash_mb))
        room = self.info_rows[0][0].width if self.info_rows else 0
        if room and self.assets.font(14, bold=True).size(head)[0] > room:
            # строка шире панели: делим пополам, чтобы не терялся хвост про потоки и таблицы
            head = "уровень: %s · %s" % (level.label, self.move_time_label())
            out.append((head, "muted"))
            out.append(("движок: %s · таблицы %d МБ" %
                        (threads_label(threads), hash_mb), "muted"))
        else:
            out.append((head, "muted"))
        if self.engine is None and self.engine_starting:
            out.append(("движок запускается...", "muted"))
        elif self.engine is None:
            out.append((("движок недоступен: " + self.engine_error[:60], "warn")
                        if self.engine_error else ("движок не запущен", "muted")))
        elif status is None:
            out.append((self.engine.engine_name(), "muted"))
        else:
            name = self.engine.engine_name()
            if status.thinking:
                head = "%s думает: глубина %d · %s узлов · %s nps" % (
                    name, status.depth, "{:,}".format(status.nodes).replace(",", " "),
                    "{:,}".format(status.nps).replace(",", " "))
            else:
                head = name
            out.append((head, "bold" if status.thinking else "muted"))
            basis = self.search_basis(status)
            if status.lines and basis is not None:
                sign = 1 if basis.side_to_move() == rules.WHITE else -1
                eval_text = self.score_phrase(status.lines[0], sign)
                fresh = basis.fen() == self.live().fen()
                move_text = ""
                if fresh:
                    try:
                        move_text = "  лучший: " + engine.san_pv(basis, status.lines[0].pv, 1)
                    except Exception:
                        move_text = ""
                out.append((eval_text + move_text, "bold"))
                if fresh:
                    for line in status.lines[1:3]:
                        try:
                            out.append(("линия %d: %s" % (line.multipv,
                                                            engine.san_pv(basis, line.pv, 6)),
                                        "muted"))
                        except Exception:
                            continue
            elif self.eval_applies() and self._last_eval_line is not None:
                # новый поиск ещё не дал скор: держим последнюю известную оценку,
                # ту же самую, что показывает полоса
                out.append((engine.score_phrase(self._last_eval_line, self._last_eval_side),
                            "bold"))
            elif status.thinking:
                out.append(("оценка появится после первой глубины", "muted"))
        if self.marks_on and self.mode == MODE_PLAY:
            note = self.mark_status()
            last = len(self.sans) - 1
            glyph = self.mark_glyph(last)
            if glyph:
                note += " · %s %s" % (self.sans[last], self.mark_note(last) or glyph)
            out.append((note, "muted"))
        if self.uses_model() and self.mode == MODE_PLAY:
            out.extend(self.model_info_lines())
        return out

    def draw_movelist(self) -> None:
        if self.movelist_height <= 0:      # в расстановке списка ходов нет
            return
        font = self.assets.font(13)
        font_bold = self.assets.font(13, bold=True)
        pairs: list[tuple] = []
        for index in range(0, len(self.sans), 2):
            number = index // 2 + 1
            left = self.sans[index]
            if index == self.view - 1:
                left = "«" + left + "»"
            right = ""
            if index + 1 < len(self.sans):
                right = self.sans[index + 1]
                if index + 1 == self.view - 1:
                    right = "«" + right + "»"
            #: время обдумывания хода машиной (Stockfish или моделью); у хода
            #: человека его нет — в списке он стоит без скобок
            pairs.append((number, left, self.mark_glyph(index), self.think_label(index),
                          right, self.mark_glyph(index + 1) if right else "",
                          self.think_label(index + 1) if right else ""))
        x = self.panel.x
        rows = max(1, self.movelist_height // 18)
        if not pairs:
            graphics.draw_text(self.screen, font_bold, "ходов пока нет", (x, self.movelist_top),
                               self.theme.text, self.panel.width)
            return
        # окно списка следует за текущим просмотром: отмеченный ход остаётся виден
        current = max(0, (self.view - 1) // 2)
        start = max(0, min(current - rows // 2, len(pairs) - rows))
        shown = pairs[start:start + rows]
        for row, item in enumerate(shown):
            bold = "«" in item[1] or "«" in item[4]
            self.draw_move_row(item, x, self.movelist_top + row * 18,
                               font_bold if bold else font)
        if len(pairs) > rows and self.movelist_height >= rows * 18 + 20:
            graphics.draw_text(self.screen, self.assets.font(13, bold=True),
                               "ходы %d-%d из %d" % (start + 1, start + len(shown), len(pairs)),
                               (x, self.movelist_top + rows * 18 + 2), self.theme.text,
                               self.panel.width)

    def mark_glyph(self, ply: int) -> str:
        """Знак i-го полухода (пусто, если знака ещё нет)."""
        if 0 <= ply < len(self.move_marks):
            return self.move_marks[ply]
        return ""

    def mark_color(self, glyph: str) -> tuple[int, int, int]:
        """Цвет знака: удачные ходы — акцентом, сомнительные и ошибки — предупреждением."""
        if glyph in engine.MARK_GOOD_GLYPHS:
            return self.theme.accent
        if glyph in engine.MARK_ORDER:
            return self.theme.warning
        return self.theme.text

    def draw_move_row(self, item: tuple, x: int, y: int, font) -> None:
        """Строка списка ходов: ход, его знак и время обдумывания — разными цветами."""
        number, left, glyph_left, time_left, right, glyph_right, time_right = item
        cx = x
        limit = max(1, self.panel.width)

        def put(text: str, color) -> None:
            nonlocal cx
            if not text or cx - x >= self.panel.width:
                return
            cx += graphics.draw_text(self.screen, font, text, (cx, y), color,
                                     max(1, limit - (cx - x)))

        put("%d. %s" % (number, left), self.theme.text)
        if glyph_left:
            # знак отделяем пробелом: «Rg1 ?» читается отдельной отметкой, а не хвостом хода
            put(" " + glyph_left, self.mark_color(glyph_left))
        put((" (%s)" % time_left) if time_left else "", self.theme.text_muted)
        put((" " + right) if right else "", self.theme.text)
        if glyph_right:
            put(" " + glyph_right, self.mark_color(glyph_right))
        put((" (%s)" % time_right) if time_right else "", self.theme.text_muted)

    def draw_setup_note(self) -> None:
        if self.mode != MODE_EDIT:
            return
        font = self.assets.font(13, bold=True)
        problems = getattr(self, "soft_problems", [])
        hard = self.blocked
        x = self.panel.x
        if hard:
            graphics.draw_text(self.screen, self.assets.font(13, bold=True),
                               "нельзя играть: " + hard[0], (x, self.setup_note_top),
                               self.theme.warning, self.panel.width)
        elif problems:
            graphics.draw_text(self.screen, font, "замечания: " + "; ".join(problems[:2]),
                               (x, self.setup_note_top), self.theme.text, self.panel.width)
        else:
            graphics.draw_text(self.screen, font, "позиция корректна — можно играть",
                               (x, self.setup_note_top), self.theme.accent, self.panel.width)
        graphics.draw_text_block(self.screen, self.assets.font(13, bold=True), SETUP_HINT,
                                 (x, self.setup_note_top + 20), self.theme.text,
                                 self.panel.width, self.setup_hint_lines)

    def draw_study_browser(self) -> None:
        """Модальный список этюдов поверх доски."""
        if not self.study_open:
            return
        theme = self.theme
        parts = self.study_parts()
        graphics.rounded_rect(self.screen, parts["frame"], theme.panel)
        pygame.draw.rect(self.screen, theme.panel_line, parts["frame"], 1, 6)
        title_font = self.assets.font(15, bold=True)
        small = self.assets.font(13, bold=True)
        page = (self.study_first // max(1, parts["row_count"])) + 1
        info = "%d этюдов · страница %d/%d" % (len(self.study_items), page, max(1, self.study_pages))
        info_width = graphics.text_size(small, info)[0]
        graphics.draw_text(self.screen, title_font, "Этюды: выберите позицию для решения",
                           (parts["inner"].x, parts["inner"].y), theme.text,
                           parts["inner"].width - info_width - 16)
        graphics.draw_text(self.screen, small, info, (parts["inner"].right - info_width,
                                                      parts["inner"].y + 3), theme.text_muted)
        if self.study_field is not None:
            self.study_field.draw(self.screen, self.assets, theme)
        if self.study_wish is not None:
            self.study_wish.draw(self.screen, self.assets, theme)
        rows_font = self.assets.font(14, bold=True)
        note_font = self.assets.font(13, bold=True)
        left_width = int(parts["rows"].width * 0.62)
        for rect, item_index in self.study_rows:
            study = self.study_items[item_index]
            chosen = item_index == self.study_cursor
            if chosen:
                graphics.rounded_rect(self.screen, rect, theme.hover)
            label = study.row_label()
            if self.active_study is not None and study.number == self.active_study.number:
                label = "✓ " + label
            graphics.draw_text(self.screen, rows_font, label, (rect.x + 8, rect.y + 3),
                               theme.accent if chosen else theme.text, left_width - 14)
            note = study.row_note()
            note_width = graphics.text_size(note_font, note)[0]
            graphics.draw_text(self.screen, note_font, note,
                               (rect.right - note_width - 10, rect.y + 4), theme.text_muted,
                               rect.width - left_width - 14)
        graphics.draw_text(self.screen, small, self.study_hint_text(parts["hint"].width),
                           (parts["hint"].x, parts["hint"].y), theme.text_muted,
                           parts["hint"].width)
        for widget in (self.study_prev, self.study_next):
            if widget is not None:
                widget.enabled = bool(self.study_items)
                widget.draw(self.screen, self.assets, theme)

    def draw_study_solution(self) -> None:
        """Решение взятого этюда поверх доски."""
        study = self.active_study
        if study is None or not self.study_line_open:
            return
        theme = self.theme
        frame = self.board_frame(self.board_view())
        graphics.rounded_rect(self.screen, frame, theme.panel)
        pygame.draw.rect(self.screen, theme.panel_line, frame, 1, 6)
        inner = frame.inflate(-24, -24)
        graphics.draw_text(self.screen, self.assets.font(15, bold=True),
                           "Решение этюда №%d · %s" % (study.number, study.wish_phrase()),
                           (inner.x, inner.y), theme.text, inner.width)
        graphics.draw_text(self.screen, self.assets.font(13, bold=True), study.card(),
                           (inner.x, inner.y + 24), theme.text_muted, inner.width)
        graphics.draw_text_block(self.screen, self.assets.font(15, bold=True),
                                 study.solution_phrase(60), (inner.x, inner.y + 52),
                                 theme.text, inner.width, 12)
        graphics.draw_text(self.screen, self.assets.font(13, bold=True),
                           "Esc или клик по доске — скрыть · " + study.fen,
                           (inner.x, inner.bottom - 20), theme.text_muted, inner.width)

    def draw_study_note(self) -> None:
        """Строка об активном этюде и о том, как идёт решение."""
        if self.active_study is None or not self.study_note or not self.info_rows:
            return
        rect = self.info_rows[-1][0]
        graphics.draw_text(self.screen, self.assets.font(13, bold=True), self.study_note,
                           (rect.x, rect.y), self.theme.accent, rect.width)

    def eval_bar_rect(self, view: graphics.BoardView) -> pygame.Rect:
        """полоса оценки: не задевает подписи сверху и рамку доски вокруг"""
        frame = self.board_frame(view)
        label = self.assets.font(13, bold=True).get_height() + 5   # цифра над полосой
        top = max(frame.top + 20, self.header_bottom() + label + 6)
        bottom = max(top + 40, frame.bottom - 2)
        return pygame.Rect(frame.right + 8, top, 16, bottom - top)

    def draw_eval_bar(self, view: graphics.BoardView) -> None:
        rect = self.eval_bar_rect(view)
        cp = self._last_eval_cp
        mate = self._last_eval_mate
        if not self.eval_applies():
            # оценка относится к другой позиции: полоса нейтральна, пока движок
            # не досчитает эту
            cp = None
            mate = None
        graphics.draw_eval_bar(self.screen, rect, self.theme, cp, self.assets,
                               flipped=self.flipped, mate=mate)

    def draw_player_labels(self, view: graphics.BoardView) -> None:
        """Подписать, кто играет за цвета у верхнего и нижнего края доски."""
        if self.mode != MODE_PLAY:
            return
        frame = self.board_frame(view)
        # В отличие от рядов взятых фигур, подписи относятся к краям доски:
        # при обычной ориентации сверху чёрные, снизу белые; при перевороте наоборот.
        upper, lower = ((rules.WHITE, rules.BLACK) if self.flipped
                        else (rules.BLACK, rules.WHITE))
        font = self.assets.font(13, bold=True)
        band = self.player_label_band()
        # Подписи стоят в своих полосах: верхняя — между верхним рядом взятых
        # фигур и рамкой доски, нижняя — между рамкой и нижним рядом.
        for y, color in ((frame.top - band + 2, upper),
                         (frame.bottom + 4, lower)):
            name = self.player_name(color)
            graphics.draw_text(self.screen, font, name,
                               (frame.left, max(0, y)), self.theme.text,
                               frame.width)

    def draw_captured_trays(self, view: graphics.BoardView) -> None:
        """Ряды взятых фигур у верхнего и нижнего края доски и перевес в пешках.

        У своего края человек видит фигуры, взятые им самим (его трофеи), у чужого края —
        взятые соперником; число с плюсом стоит в ряду взявшей стороны, рядом с её трофеями,
        и только когда у этой стороны материал лучше. В режиме расстановки рядов нет — партии
        ещё нет, а значит и взятий; место под них всё равно остаётся, чтобы доска не прыгала
        при смене режима.
        """
        top, bottom = self.captured_tray_rects(view)
        self.captured_rects = (top, bottom)
        if top is None or self.mode != MODE_PLAY:
            return
        white_lost, black_lost = self.captured_kinds()
        pos = self.shown()
        upper, lower = self.tray_colors()
        for rect, color in ((top, upper), (bottom, lower)):
            pieces = white_lost if color == rules.WHITE else black_lost
            taken_by = rules.BLACK if color == rules.WHITE else rules.WHITE
            graphics.draw_captured_tray(self.screen, rect, self.assets, self.theme,
                                        pieces, color, pos.material_balance(taken_by))

    def draw_fullscreen_note(self) -> None:
        """Строка состояния в скринсейвере: что произошло и как вернуть обычный вид."""
        theme = self.theme
        width, height = self.window_size()
        hint = "F11 или Esc — вернуть панель"
        hint_font = self.assets.font(13, bold=True)
        hint_width = hint_font.size(hint)[0]
        line_font = self.assets.font(14, bold=True)
        line_width = max(160, width - 2 * MARGIN - hint_width - 14)
        #: строка прижата к нижнему краю: над ней рамка поля и подпись под полосой оценки
        y = height - line_font.get_linesize() - 4
        graphics.draw_status_line(self.screen, pygame.Rect(MARGIN, y, line_width, 20),
                                  self.assets, theme, self.message[0], self.message[1])
        graphics.draw_text(self.screen, hint_font, hint,
                           (width - MARGIN - hint_width, y), theme.text_muted)

    def draw(self) -> None:
        theme = self.theme
        self.screen.fill(theme.background)
        view = self.board_view()
        if not self.board_fullscreen:
            title_font = self.assets.font(15, bold=True)
            mode_text = ("режим расстановки" if self.mode == MODE_EDIT
                         else self.control_label())
            graphics.draw_text(self.screen, title_font, "Шахматы · " + mode_text,
                               (MARGIN, MARGIN), theme.text, TITLE_WIDTH)
            fen_left = MARGIN + TITLE_WIDTH + 10
            fen_width = max(200, self.eval_bar_rect(view).x - 14 - fen_left)
            graphics.draw_text(self.screen, self.assets.font(13, bold=True),
                               "ход: " + ("белые" if self.shown().white_to_move else "чёрные") +
                               "   FEN: " + self.current_fen(),
                               (fen_left, MARGIN + 2), theme.text, fen_width)
        self.draw_player_labels(view)
        self.draw_board(view)
        self.draw_captured_trays(view)
        self.draw_eval_bar(view)
        if self.board_fullscreen:
            #: шапка, панель и подсказки клавиш скрыты: на экране только поле и одна строка
            self.draw_fullscreen_note()
        else:
            notes = self.notes_base(view)
            graphics.draw_status_line(self.screen, pygame.Rect(MARGIN, notes + 8,
                                                               view.rect.width, 20), self.assets,
                                      theme, self.message[0], self.message[1])
            graphics.draw_text_block(self.screen, self.assets.font(14, bold=True), HOTKEYS,
                                     (MARGIN, notes + 34), theme.text,
                                     view.rect.width, 2)
            self.draw_panel()
        self.draw_study_browser()
        self.draw_study_solution()
        pygame.display.flip()

    # ------------------------------------------------------------------
    # главный цикл
    # ------------------------------------------------------------------
    def run(self) -> int:
        if self.board_fullscreen:
            self.sync_window_fullscreen()      # сохранённый скринсейвер восстанавливаем
            self.cell = self.board_cell()      # поле берём под новый размер окна
        self.ensure_engine()
        while self.running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.running = False
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    self.on_mouse_down(event.pos, event.button)
                elif event.type == pygame.MOUSEBUTTONUP:
                    self.on_mouse_up(event.pos, event.button)
                elif event.type == pygame.MOUSEMOTION:
                    for button in self.buttons:
                        button.hovered = button.contains(event.pos)
                    for icon in self.icons:
                        icon.hovered = icon.contains(event.pos)
                    for widget in (self.study_prev, self.study_next):
                        if widget is not None:
                            widget.hovered = widget.contains(event.pos)
                elif event.type == pygame.MOUSEWHEEL:
                    if self.study_open:
                        self.study_page_step(1 if event.y < 0 else -1)
                elif event.type == pygame.WINDOWMAXIMIZED:
                    #: «развернуть» в заголовке окна разворачивает поле, как F11
                    self.on_window_maximized()
                elif event.type == pygame.KEYUP:
                    self.keys_held.discard(event.key)
                elif event.type == pygame.WINDOWFOCUSLOST:
                    #: окно перестало быть активным, KEYUP могли не дослать — сбрасываем учёт
                    self.keys_held.clear()
                elif event.type == pygame.KEYDOWN:
                    #: удержание клавиши клавиатура досылает сама: помечаем такой отклик
                    repeat = event.key in self.keys_held
                    self.keys_held.add(event.key)
                    self.on_key(event, repeat)
            self.update()
            self.draw()
            self.clock.tick(60)
        self.shutdown()
        return 0

    def shutdown(self) -> None:
        self.settings["level"] = self.level_segment.value()
        self.settings["movetime_ms"] = self.time_segment_value()
        self.settings["role_white"] = self.role(rules.WHITE)
        self.settings["role_black"] = self.role(rules.BLACK)
        self.settings["theme"] = self.theme.key
        self.settings["cell"] = self.cell
        save_settings(self.settings)
        if self.engine is not None:
            self.engine.quit()
        pygame.quit()


def main() -> int:
    if sys.version_info < (3, 10):
        print("нужен Python 3.10 или новее")
        return 1
    return App(load_settings()).run()


if __name__ == "__main__":
    raise SystemExit(main())
