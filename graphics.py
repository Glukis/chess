# -*- coding: utf-8 -*-
"""graphics.py — графический движок шахматного интерфейса (pygame).

Здесь рисуется всё: доска, фигуры, полоса оценки, кнопки, поле ввода FEN.
Фигуры не берутся из картинок и не зависят от шрифтов с шахматными глифами —
они описаны геометрией (полигоны, плавные кривые, эллипсы) и рисуются в 4 раза
больше нужного размера, а затем уменьшаются smoothscale: так кромки получаются
сглаженными.

Структура модуля:
  Theme / THEMES      — цветовые темы доски и интерфейса;
  PIECES              — геометрия фигур (отрисовка в квадрате 0..1);
  Assets              — кэш спрайтов фигур, шрифтов, текста;
  BoardRenderer       — клетки, координаты, подсветки, анимация хода, стрелки лучших ходов;
  Button / Segmented / Checkbox / TextField / MenuRow — виджеты панели.

Все размеры нормализованы (0..1) и масштабируются под размер клетки, поэтому
доску можно менять хоть на 40, хоть на 120 пикселей без правок геометрии.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Sequence

import pygame

import rules

SUPERSAMPLE = 4          # во сколько раз рисуем фигуру больше для сглаживания
OUTLINE_RATIO = 0.045    # толщина внешнего контура фигуры относительно клетки
DETAIL_RATIO = 0.020     # толщина внутренних разделительных линий
CURVE_SEGMENTS = 18      # сколько отрезков приходится на один изгиб


# ---------------------------------------------------------------------------
# Темы
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    light: tuple[int, int, int]
    dark: tuple[int, int, int]
    board_border: tuple[int, int, int]
    background: tuple[int, int, int]
    panel: tuple[int, int, int]
    panel_line: tuple[int, int, int]
    text: tuple[int, int, int]
    text_muted: tuple[int, int, int]
    accent: tuple[int, int, int]
    selection: tuple[int, int, int]
    legal_dot: tuple[int, int, int]
    capture_ring: tuple[int, int, int]
    last_move: tuple[int, int, int]
    check: tuple[int, int, int]
    hover: tuple[int, int, int]
    button: tuple[int, int, int]
    button_text: tuple[int, int, int]
    button_active: tuple[int, int, int]
    warning: tuple[int, int, int]
    piece_white: tuple[int, int, int]
    piece_black: tuple[int, int, int]
    piece_outline: tuple[int, int, int]
    piece_shade: tuple[int, int, int]
    eval_white: tuple[int, int, int]
    eval_black: tuple[int, int, int]
    #: цвет подписей координат на доске; None — общий текст темы (theme.text)
    board_text: tuple[int, int, int] | None = None


THEMES: dict[str, Theme] = {
    "classic": Theme(
        key="classic", name="Клубная",
        light=(237, 226, 200), dark=(176, 146, 105), board_border=(120, 96, 66),
        background=(246, 243, 236), panel=(255, 255, 255), panel_line=(214, 208, 196),
        text=(38, 34, 30), text_muted=(70, 65, 58), accent=(46, 110, 92),
        selection=(244, 214, 122), legal_dot=(60, 130, 92), capture_ring=(198, 74, 60),
        last_move=(246, 216, 128), check=(214, 78, 66), hover=(228, 236, 232),
        button=(238, 236, 230), button_text=(42, 40, 36), button_active=(46, 110, 92),
        warning=(178, 66, 52),
        piece_white=(250, 248, 244), piece_black=(40, 38, 36),
        piece_outline=(38, 36, 34), piece_shade=(150, 144, 136),
        eval_white=(248, 246, 242), eval_black=(42, 40, 38)),
    "dark": Theme(
        key="dark", name="Тёмная",
        #: доска и фигуры — тёплая «клубная» расцветка поверх тёмного окна: кремовые
        #: и песочные клетки, затенённые фигуры как в «Клубной», а панель, текст и
        #: акценты остаются тёмными; координаты на светлой доске — тёмные
        light=(237, 226, 200), dark=(176, 146, 105), board_border=(120, 96, 66),
        background=(28, 32, 38), panel=(38, 44, 52), panel_line=(58, 66, 78),
        text=(226, 232, 240), text_muted=(200, 210, 222), accent=(86, 168, 214),
        selection=(244, 214, 122), legal_dot=(60, 130, 92), capture_ring=(198, 74, 60),
        last_move=(246, 216, 128), check=(214, 78, 66), hover=(52, 62, 74),
        button=(50, 58, 68), button_text=(226, 232, 240), button_active=(86, 168, 214),
        warning=(232, 120, 110),
        piece_white=(250, 248, 244), piece_black=(40, 38, 36),
        piece_outline=(38, 36, 34), piece_shade=(150, 144, 136),
        eval_white=(236, 240, 246), eval_black=(24, 28, 34),
        board_text=(38, 34, 30)),
    "green": Theme(
        key="green", name="Зелёная",
        light=(232, 235, 209), dark=(138, 175, 116), board_border=(96, 128, 82),
        background=(244, 246, 238), panel=(255, 255, 255), panel_line=(206, 214, 198),
        text=(34, 40, 32), text_muted=(54, 64, 52), accent=(52, 126, 78),
        selection=(250, 214, 118), legal_dot=(52, 126, 78), capture_ring=(204, 84, 68),
        last_move=(246, 214, 122), check=(212, 84, 70), hover=(226, 238, 224),
        button=(230, 236, 226), button_text=(38, 44, 36), button_active=(52, 126, 78),
        warning=(178, 70, 56),
        piece_white=(252, 250, 246), piece_black=(36, 40, 36),
        piece_outline=(34, 38, 34), piece_shade=(128, 142, 128),
        eval_white=(248, 248, 244), eval_black=(40, 44, 40)),
    "wood": Theme(
        key="wood", name="Дерево",
        light=(228, 196, 148), dark=(166, 122, 78), board_border=(110, 78, 46),
        background=(238, 224, 202), panel=(248, 238, 220), panel_line=(206, 184, 152),
        text=(56, 42, 28), text_muted=(72, 56, 38), accent=(122, 84, 44),
        selection=(250, 214, 122), legal_dot=(96, 122, 62), capture_ring=(190, 74, 56),
        last_move=(250, 214, 122), check=(206, 76, 58), hover=(238, 226, 202),
        button=(236, 222, 198), button_text=(58, 44, 30), button_active=(122, 84, 44),
        warning=(172, 62, 48),
        piece_white=(250, 240, 224), piece_black=(54, 40, 28),
        piece_outline=(46, 32, 22), piece_shade=(154, 132, 104),
        eval_white=(250, 240, 224), eval_black=(54, 40, 28)),
}


def theme_by_key(key: str) -> Theme:
    return THEMES.get(key, THEMES["classic"])


# ---------------------------------------------------------------------------
# Геометрия фигур (квадрат 0..1, y направлен вниз)
# ---------------------------------------------------------------------------

# Каждая фигура задаётся списком элементов:
#   ("poly", точки)                    — ломаный контур с острыми углами
#   ("spline", точки, натяжение)       — замкнутая плавная кривая через точки;
#                                       натяжение 0 даёт прямые углы, 1 — мягкие
#   ("circle", cx, cy, r)              — круг
#   ("ellipse", cx, cy, w, h)          — эллипс
#   ("line", x1, y1, x2, y2, ширина)   — внутренняя разделительная линия (поясок)
#   ("dot", cx, cy, r)                 — мелкая тёмная деталь: глаз, ноздря
#   ("mark", точки)                    — мелкая тёмная деталь произвольной формы
#   ("light", cx, cy, w, h)            — мягкий блик внутри фигуры
#   ("dark", cx, cy, w, h)             — мягкая внутренняя тень (под кольцом, под кровлей)
# Всё, кроме line/dot/mark/light/dark, входит в силуэт фигуры: именно он заполняется
# цветом с переходом света, обводится контуром и несёт блик с тенью.
Shape = tuple


def _hermite(p0: tuple[float, float], p1: tuple[float, float],
             p2: tuple[float, float], p3: tuple[float, float], tension: float,
             segments: int) -> list[tuple[float, float]]:
    """Точки одного отрезка кривой Кэтмулла—Рома: между p1 и p2, касательные по p0 и p3."""
    t1x = tension * (p2[0] - p0[0]) / 6.0
    t1y = tension * (p2[1] - p0[1]) / 6.0
    t2x = tension * (p3[0] - p1[0]) / 6.0
    t2y = tension * (p3[1] - p1[1]) / 6.0
    out: list[tuple[float, float]] = []
    for step in range(segments):
        t = step / segments
        t2 = t * t
        t3 = t2 * t
        h1 = 2 * t3 - 3 * t2 + 1
        h2 = -2 * t3 + 3 * t2
        h3 = t3 - 2 * t2 + t
        h4 = t3 - t2
        out.append((h1 * p1[0] + h2 * p2[0] + h3 * t1x + h4 * t2x,
                    h1 * p1[1] + h2 * p2[1] + h3 * t1y + h4 * t2y))
    return out


def _catmull(points: Sequence[tuple[float, float]], tension: float = 1.0,
             segments: int = CURVE_SEGMENTS) -> list[tuple[float, float]]:
    """Замкнутая кривая Кэтмулла—Рома (Catmull–Rom) через точки: плавный контур.

    Натяжение меньше единицы делает кривую ближе к ломаной — так можно сохранить
    острые детали (зубцы башни, крест короля) рядом с мягкими (тело, голова коня).
    """
    count = len(points)
    out: list[tuple[float, float]] = []
    for i in range(count):
        out.extend(_hermite(points[(i - 1) % count], points[i],
                            points[(i + 1) % count], points[(i + 2) % count],
                            tension, segments))
    return out


def _arc(points: Sequence[tuple[float, float]], tension: float = 1.0,
         segments: int = CURVE_SEGMENTS) -> list[tuple[float, float]]:
    """Незамкнутая плавная дуга через точки: соседние отрезки продолжают друг друга.

    В отличие от замкнутой кривой, конец дуги остаётся ровно в заданной точке,
    поэтому дугой можно собрать контур с острыми углами (ухо, клин рта, подошва).
    """
    pts = list(points)
    if len(pts) < 3:
        return pts
    out: list[tuple[float, float]] = []
    for i in range(len(pts) - 1):
        p1, p2 = pts[i], pts[i + 1]
        p0 = pts[i - 1] if i > 0 else (2 * p1[0] - p2[0], 2 * p1[1] - p2[1])
        p3 = (pts[i + 2] if i + 2 < len(pts)
              else (2 * p2[0] - p1[0], 2 * p2[1] - p1[1]))
        out.extend(_hermite(p0, p1, p2, p3, tension, segments))
    out.append(pts[-1])
    return out


def _chain(*parts: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Собрать один замкнутый контур из дуг: первая точка каждой дуги — конец предыдущей.

    Контур фигуры всегда одна линия: обводка получается одинаковой толщины по
    всему краю и без внутренних стыков, которые появились бы от отдельных кусков.
    """
    points = list(parts[0])
    for part in parts[1:]:
        points.extend(list(part)[1:])
    return points


def _compile(spec: Sequence[Shape]) -> list[Shape]:
    """Заменить spline на poly с заранее посчитанными точками изгиба."""
    result: list[Shape] = []
    for shape in spec:
        if shape[0] == "spline":
            tension = shape[2] if len(shape) > 2 else 1.0
            result.append(("poly", tuple(_catmull(shape[1], tension))))
        else:
            result.append(shape)
    return result


def _pedestal(width: float) -> list[Shape]:
    """Основание в три ступени: широкий низ, кольцо-воротник, верхняя ступень."""
    left, right = 0.5 - width / 2, 0.5 + width / 2
    return [
        ("spline", ((left - 0.055, 0.925), (right + 0.055, 0.925),
                    (right + 0.024, 0.872), (left + 0.024, 0.872)), 0.28),
        ("ellipse", 0.5, 0.862, width + 0.055, 0.072),
        ("spline", ((left + 0.012, 0.868), (right - 0.012, 0.868),
                    (right - 0.040, 0.802), (left + 0.040, 0.802)), 0.22),
    ]


def _knight() -> list[Shape]:
    """Конь по образцу: голова повёрнута влево, два острых уха с выемкой между ними,
    холка-грива одной выпуклостью справа, рот клином и плоская подошва.

    Контур собран дугами в одну замкнутую линию: уши, выемка между ушами, клин рта
    и подошва — части контура, а не отдельные фигуры, иначе обводка дала бы
    лишние линии внутри головы.
    """
    sole = (0.364, 0.926)                       # левый угол подошвы
    chest = _arc((sole, (0.372, 0.876), (0.379, 0.824), (0.395, 0.776),
                  (0.424, 0.730), (0.455, 0.676), (0.489, 0.631),
                  (0.517, 0.586), (0.517, 0.548)), 0.60)  # грудь и правая стенка рта
    mouth = _arc(((0.517, 0.548), (0.447, 0.570), (0.407, 0.592), (0.384, 0.612),
                  (0.368, 0.648), (0.352, 0.684), (0.342, 0.714),
                  (0.336, 0.740)), 0.60)        # клин рта: от щеки вниз и влево к губе
    chin = _arc(((0.336, 0.740), (0.296, 0.752), (0.244, 0.742), (0.208, 0.716),
                 (0.177, 0.686)), 0.55)         # нижняя челюсть с подбородком
    muzzle = _arc(((0.177, 0.686), (0.170, 0.660), (0.170, 0.628), (0.172, 0.596),
                   (0.181, 0.566), (0.197, 0.540)), 0.70)  # перед морды с ноздрёй
    face = _arc(((0.197, 0.540), (0.216, 0.510), (0.232, 0.480), (0.247, 0.448),
                 (0.263, 0.412), (0.271, 0.372), (0.280, 0.340),
                 (0.286, 0.308)), 0.65)        # профиль лица и лоб
    ear_front = _arc(((0.286, 0.308), (0.305, 0.285), (0.316, 0.262), (0.310, 0.232),
                      (0.302, 0.196), (0.300, 0.160),
                      (0.308, 0.132)), 0.50)   # наружный край переднего уха
    notch = _arc(((0.308, 0.132), (0.333, 0.172), (0.358, 0.210), (0.378, 0.242),
                  (0.395, 0.260)), 0.50)       # V-выемка между ушами
    ear_back = _arc(((0.395, 0.260), (0.413, 0.226), (0.436, 0.184),
                     (0.452, 0.150), (0.460, 0.137)), 0.45)  # внутреннее ухо
    crest = _arc(((0.460, 0.137), (0.472, 0.158), (0.488, 0.185), (0.503, 0.203),
                  (0.511, 0.213), (0.556, 0.218), (0.600, 0.226), (0.635, 0.237),
                  (0.674, 0.255), (0.713, 0.281), (0.752, 0.317), (0.790, 0.369),
                  (0.821, 0.422), (0.845, 0.475), (0.860, 0.519), (0.876, 0.590),
                  (0.884, 0.642), (0.886, 0.720), (0.891, 0.790), (0.891, 0.924)),
                 0.40)                         # холка-грива до подошвы
    eye = _catmull(((0.388, 0.328), (0.392, 0.356), (0.336, 0.392),
                    (0.330, 0.364)), 0.90)     # глаз-миндал смотрит вбок
    return [
        ("poly", tuple(_chain(chest, mouth, chin, muzzle, face,
                              ear_front, notch, ear_back, crest))),
        ("mark", tuple(eye)),
        ("line", 0.198, 0.614, 0.222, 0.588, 0.020),   # ноздря короткой косой черточкой
        ("line", 0.300, 0.690, 0.240, 0.726, 0.020),   # нижняя губа
        ("line", 0.478, 0.212, 0.488, 0.290, 0.026),   # грива, опущенная за ухом
        ("light", 0.270, 0.450, 0.180, 0.260),         # блик на щеке и лбу
        ("dark", 0.760, 0.500, 0.240, 0.500),          # тень вдоль холки
        ("dark", 0.580, 0.880, 0.360, 0.120),          # тень у подошвы
    ]


PIECE_SPECS: dict[str, list[Shape]] = {
    # Пешка: конус тела, воротник-кольцо и круглая голова.
    "P": _pedestal(0.52) + [
        ("spline", ((0.352, 0.815), (0.648, 0.815),
                    (0.596, 0.516), (0.404, 0.516)), 0.50),
        ("ellipse", 0.500, 0.510, 0.340, 0.100),
        ("spline", ((0.404, 0.514), (0.596, 0.514),
                    (0.570, 0.434), (0.430, 0.434)), 0.45),
        ("ellipse", 0.500, 0.340, 0.352, 0.356),
        ("dark", 0.500, 0.478, 0.340, 0.100),
        ("light", 0.424, 0.280, 0.190, 0.170),
    ],
    # Ладья: корпус, пояс с зубцами (три мерлона) и широкая подошва.
    "R": _pedestal(0.56) + [
        ("spline", ((0.338, 0.815), (0.662, 0.815),
                    (0.636, 0.538), (0.364, 0.538)), 0.42),
        ("spline", ((0.300, 0.548), (0.700, 0.548),
                    (0.686, 0.462), (0.314, 0.462)), 0.30),
        ("poly", ((0.288, 0.476), (0.288, 0.200), (0.402, 0.200), (0.402, 0.334),
                  (0.444, 0.334), (0.444, 0.200), (0.556, 0.200), (0.556, 0.334),
                  (0.598, 0.334), (0.598, 0.200), (0.712, 0.200), (0.712, 0.476))),
        ("line", 0.348, 0.650, 0.652, 0.650, 0.022),
        ("dark", 0.500, 0.456, 0.440, 0.085),
        ("light", 0.402, 0.302, 0.150, 0.220),
    ],
    # Конь: голова влево по образцу — два острых уха, холка-грива, клин рта.
    "N": _knight(),
    # Слон: широкий купол митры с диагональным порезом и шишечка на макушке.
    "B": _pedestal(0.52) + [
        ("spline", ((0.358, 0.815), (0.642, 0.815),
                    (0.600, 0.560), (0.400, 0.560)), 0.50),
        ("ellipse", 0.500, 0.552, 0.335, 0.090),
        ("spline", ((0.336, 0.560), (0.340, 0.430), (0.392, 0.302), (0.452, 0.240),
                    (0.500, 0.224), (0.548, 0.240), (0.608, 0.302), (0.660, 0.430),
                    (0.664, 0.560)), 0.90),
        ("circle", 0.500, 0.186, 0.058),
        ("line", 0.412, 0.474, 0.556, 0.306, 0.028),
        ("dark", 0.500, 0.540, 0.340, 0.085),
        ("light", 0.416, 0.366, 0.150, 0.200),
    ],
    # Ферзь: корона с пятью зубцами и шариками на них, лента короны, корпус.
    "Q": _pedestal(0.54) + [
        ("spline", ((0.338, 0.815), (0.662, 0.815),
                    (0.616, 0.552), (0.384, 0.552)), 0.50),
        ("ellipse", 0.500, 0.545, 0.335, 0.090),
        ("poly", ((0.292, 0.505), (0.292, 0.240), (0.348, 0.392), (0.402, 0.212),
                  (0.456, 0.372), (0.500, 0.182), (0.544, 0.372), (0.598, 0.212),
                  (0.652, 0.392), (0.708, 0.240), (0.708, 0.505))),
        ("spline", ((0.286, 0.505), (0.714, 0.505),
                    (0.702, 0.446), (0.298, 0.446)), 0.25),
        ("circle", 0.292, 0.228, 0.048),
        ("circle", 0.402, 0.200, 0.050),
        ("circle", 0.500, 0.172, 0.056),
        ("circle", 0.598, 0.200, 0.050),
        ("circle", 0.708, 0.228, 0.048),
        ("line", 0.356, 0.668, 0.644, 0.668, 0.022),
        ("dark", 0.500, 0.487, 0.430, 0.075),
        ("light", 0.404, 0.332, 0.140, 0.180),
    ],
    # Король: корона-чаша с ободом и крест на макушке.
    "K": _pedestal(0.54) + [
        ("spline", ((0.346, 0.815), (0.654, 0.815),
                    (0.608, 0.560), (0.392, 0.560)), 0.50),
        ("ellipse", 0.500, 0.552, 0.335, 0.090),
        ("spline", ((0.322, 0.528), (0.678, 0.528), (0.660, 0.420), (0.612, 0.366),
                    (0.388, 0.366), (0.340, 0.420)), 0.60),
        ("spline", ((0.330, 0.420), (0.670, 0.420),
                    (0.652, 0.372), (0.348, 0.372)), 0.25),
        ("poly", ((0.450, 0.378), (0.450, 0.212), (0.366, 0.212), (0.366, 0.122),
                  (0.450, 0.122), (0.450, 0.046), (0.550, 0.046), (0.550, 0.122),
                  (0.634, 0.122), (0.634, 0.212), (0.550, 0.212), (0.550, 0.378))),
        ("line", 0.352, 0.470, 0.648, 0.470, 0.022),
        ("line", 0.376, 0.668, 0.624, 0.668, 0.022),
        ("dark", 0.500, 0.502, 0.410, 0.075),
        ("light", 0.404, 0.272, 0.140, 0.200),
    ],
}
PIECES: dict[str, list[Shape]] = {kind: _compile(spec)
                                  for kind, spec in PIECE_SPECS.items()}

# Символ фигуры для подписей/палитры (ASCII-буква — не зависит от шрифтов).
KIND_LETTER = {"K": "К", "Q": "Ф", "R": "Л", "B": "С", "N": "Кн", "P": "П"}


def _scale_points(points: Iterable[tuple[float, float]], size: int) -> list[tuple[int, int]]:
    return [(int(round(x * size)), int(round(y * size))) for x, y in points]


# ---------------------------------------------------------------------------
# Свет и тень фигуры
# ---------------------------------------------------------------------------

WHITE_TONE = (255, 255, 255)
BLACK_TONE = (0, 0, 0)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


def _piece_palette(theme: Theme, color: int) -> dict[str, tuple[int, int, int]]:
    """Палитра одной фигуры: верх светлее низа, отдельный контур и детали.

    Белая фигура затемняется к низу собственным «серым» оттенком темы, чёрная —
    получает светлый контур, чтобы читаться и на светлой, и на тёмной клетке.
    """
    white_side = color == rules.WHITE
    base = theme.piece_white if white_side else theme.piece_black
    if white_side:
        return {
            "top": _mix(base, WHITE_TONE, 0.45),
            "bottom": _mix(base, theme.piece_shade, 0.62),
            "contour": theme.piece_outline,
            "detail": _mix(theme.piece_outline, base, 0.18),
            "glow": WHITE_TONE,
            "inner_shadow": _mix(base, theme.piece_shade, 0.90),
            "cast": _mix(theme.piece_shade, BLACK_TONE, 0.30),
        }
    return {
        "top": _mix(base, WHITE_TONE, 0.40),
        "bottom": _mix(base, BLACK_TONE, 0.22),
        "contour": _mix(base, theme.piece_shade, 0.82),
        "detail": _mix(base, theme.piece_shade, 0.55),
        "glow": _mix(base, WHITE_TONE, 0.80),
        "inner_shadow": _mix(base, BLACK_TONE, 0.60),
        "cast": _mix(theme.piece_shade, BLACK_TONE, 0.45),
    }


def _soft_blob(layer: pygame.Surface, cx: float, cy: float, w: float, h: float,
               tone: tuple[int, int, int], rings: int = 8, strength: int = 34) -> None:
    """Мягкое пятно (блик или тень) из колец: от широкого слабого к узкому сильному."""
    for index in range(rings):
        k = (index + 1) / rings
        ww = max(1, int(w * (1.0 - 0.62 * k)))
        hh = max(1, int(h * (1.0 - 0.62 * k)))
        alpha = max(4, int(strength * k * k))
        rect = pygame.Rect(int(cx - ww / 2), int(cy - hh / 2), ww, hh)
        pygame.draw.ellipse(layer, (tone[0], tone[1], tone[2], alpha), rect)


def _clip_to(layer: pygame.Surface, mask: pygame.Surface) -> pygame.Surface:
    """Оставить в слое только то, что попадает внутрь белой маски."""
    result = layer.copy()
    result.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return result


def _centroid(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Центр площади многоугольника (формула через векторные произведения рёбер)."""
    double_area = 0.0
    sum_x = 0.0
    sum_y = 0.0
    count = len(points)
    for i in range(count):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % count]
        cross = x1 * y2 - x2 * y1
        double_area += cross
        sum_x += (x1 + x2) * cross
        sum_y += (y1 + y2) * cross
    if abs(double_area) < 1e-9:
        return (sum(p[0] for p in points) / count, sum(p[1] for p in points) / count)
    return (sum_x / (3.0 * double_area), sum_y / (3.0 * double_area))


def _shrink(points: Sequence[tuple[float, float]], amount: float) -> list[tuple[float, float]]:
    """Сжать многоугольник к его центру: тело фигуры рисуется внутри контура.

    Точный параллельный сдвиг рёбер не нужен — достаточно средней «осадки», иначе
    тонкие детали (крест короля, зубцы башни) исчезнут совсем. Небольшой запас в
    обе стороны только полезен: контур остаётся одинаковой толщины по всему краю.
    """
    cx, cy = _centroid(points)
    mean_dist = sum(math.hypot(x - cx, y - cy) for x, y in points) / len(points)
    factor = 1.0 - amount / max(mean_dist, 1e-6)
    factor = max(0.0, min(factor, 1.0))
    return [(cx + (x - cx) * factor, cy + (y - cy) * factor) for x, y in points]


def draw_piece(surface: pygame.Surface, kind: str, color: int, theme: Theme) -> None:
    """Нарисовать фигуру на поверхности surface (сторона = размер клетки).

    Слои по порядку: падающая тень под основанием → залитый контур цветом обводки
    → тело (тот же силуэт, но с отступом от края, поэтому обводка получается
    одинаковой толщины и без «острых» наложений на углах) → блик и внутренние
    тени, обрезанные по телу → мелкие детали: глаз, ноздря, поясок, ступени.
    """
    shapes = PIECES.get(kind.upper())
    if not shapes:
        return
    size = surface.get_width()
    pal = _piece_palette(theme, color)
    inset = max(1.5, size * OUTLINE_RATIO)          # отступ тела от края контура
    detail_width = max(1, int(round(size * DETAIL_RATIO)))
    solid = (255, 255, 255, 255)

    def to_px(value: float) -> int:
        return int(round(value * size))

    def paint(layer: pygame.Surface, tone, spec: Shape, shrink: float = 0.0) -> None:
        """Залить один элемент фигуры; shrink освобождает место под контур."""
        name = spec[0]
        if name == "poly":
            points = spec[1]
            if shrink > 0.0:
                points = _shrink(points, shrink / size)
            pygame.draw.polygon(layer, tone, _scale_points(points, size))
        elif name == "circle":
            _, cx, cy, r = spec
            radius = to_px(r)
            pad = min(int(shrink), max(0, int(0.35 * radius)))
            pygame.draw.circle(layer, tone, (to_px(cx), to_px(cy)), max(1, radius - pad))
        elif name == "ellipse":
            _, cx, cy, w, h = spec
            width_px, height_px = to_px(w), to_px(h)
            pad = min(int(shrink), max(0, int(0.35 * min(width_px, height_px))))
            pygame.draw.ellipse(layer, tone,
                                pygame.Rect(to_px(cx - w / 2) + pad,
                                            to_px(cy - h / 2) + pad,
                                            max(1, width_px - 2 * pad),
                                            max(1, height_px - 2 * pad)))

    filled = [spec for spec in shapes if spec[0] in ("poly", "circle", "ellipse")]

    # 1) тень под основанием — фигура стоит на клетке, а не висит над ней
    cast = pygame.Surface((size, size), pygame.SRCALPHA)
    _soft_blob(cast, to_px(0.515), to_px(0.933), to_px(0.660), to_px(0.115),
               pal["cast"], rings=6, strength=24)
    surface.blit(cast, (0, 0))

    # 2) контур: залитый силуэт цветом обводки — наружу видна только кайма
    border = pygame.Surface((size, size), pygame.SRCALPHA)
    for spec in filled:
        paint(border, (pal["contour"][0], pal["contour"][1], pal["contour"][2], 255), spec)
    surface.blit(border, (0, 0))

    # 3) тело: тот же набор фигур с отступом, залитый переходом от светлого верха
    #    к более тёмному низу — фигура кажется объёмной, а не плоской
    inner = pygame.Surface((size, size), pygame.SRCALPHA)
    for spec in filled:
        paint(inner, solid, spec, shrink=inset)
    grad = pygame.Surface((size, size), pygame.SRCALPHA)
    for row in range(size):
        grad.fill(_mix(pal["top"], pal["bottom"], row / max(1, size - 1)),
                  (0, row, size, 1))
    body = inner.copy()
    body.blit(grad, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    surface.blit(body, (0, 0))

    # 4) блик и внутренние тени — вырезаются по телу, чтобы не лить на контур
    lit = pygame.Surface((size, size), pygame.SRCALPHA)
    shaded = pygame.Surface((size, size), pygame.SRCALPHA)
    for spec in shapes:
        name = spec[0]
        if name == "light":
            _, cx, cy, w, h = spec
            _soft_blob(lit, to_px(cx), to_px(cy), to_px(w), to_px(h),
                       pal["glow"], rings=9, strength=28)
        elif name == "dark":
            _, cx, cy, w, h = spec
            _soft_blob(shaded, to_px(cx), to_px(cy), to_px(w), to_px(h),
                       pal["inner_shadow"], rings=9, strength=24)
    surface.blit(_clip_to(lit, inner), (0, 0))
    surface.blit(_clip_to(shaded, inner), (0, 0))

    # 5) мелкие детали поверх всего
    for spec in shapes:
        name = spec[0]
        if name == "line":
            _, x1, y1, x2, y2, ratio = spec
            pygame.draw.line(surface, pal["detail"], (to_px(x1), to_px(y1)),
                             (to_px(x2), to_px(y2)), max(1, to_px(ratio)))
        elif name == "dot":
            _, cx, cy, r = spec
            pygame.draw.circle(surface, pal["detail"], (to_px(cx), to_px(cy)),
                               max(1, to_px(r)))
        elif name == "mark":
            pygame.draw.polygon(surface, pal["detail"], _scale_points(spec[1], size))


# ---------------------------------------------------------------------------
# Шрифты, спрайты, мелочи отрисовки
# ---------------------------------------------------------------------------

_FONT_CANDIDATES = ("segoeui", "arial", "tahoma", "dejavusans", "freesans")

#: самый мелкий шрифт в интерфейсе: меньше 12 px подписи читаются плохо
MIN_FONT = 12


class Assets:
    """Кэш спрайтов фигур и шрифтов (перерисовывается при смене размера/темы)."""

    def __init__(self, theme: Theme) -> None:
        self.theme = theme
        self._pieces: dict[tuple[str, int, int], pygame.Surface] = {}
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self.font_name = self._pick_font()

    def _pick_font(self) -> str:
        available = set(pygame.font.get_fonts())
        for name in _FONT_CANDIDATES:
            if name in available:
                return name
        return pygame.font.get_default_font()

    def font(self, size: int, bold: bool = False) -> pygame.font.Font:
        size = max(MIN_FONT, int(size))     # мельче 12 px подписи не рисуем нигде
        key = (size, bold)
        font = self._fonts.get(key)
        if font is None:
            font = pygame.font.SysFont(self.font_name, size, bold=bold)
            self._fonts[key] = font
        return font

    def piece(self, kind: str, color: int, size: int) -> pygame.Surface:
        """Готовый спрайт фигуры нужного размера (сглаженный)."""
        kind = kind.upper()
        key = (kind, color, size)
        cached = self._pieces.get(key)
        if cached is not None:
            return cached
        big = size * SUPERSAMPLE
        surface = pygame.Surface((big, big), pygame.SRCALPHA)
        draw_piece(surface, kind, color, self.theme)
        small = pygame.transform.smoothscale(surface, (size, size))
        self._pieces[key] = small
        return small

    def mini_piece(self, kind: str, color: int, size: int) -> pygame.Surface:
        return self.piece(kind, color, size)

    def clear_cache(self) -> None:
        self._pieces.clear()


def fit(font: pygame.font.Font, text: str, max_width: int) -> str:
    """укоротить строку до ширины max_width, поставив в конце многоточие"""
    if max_width <= 0 or not text or font.size(text)[0] <= max_width:
        return text
    tail = "…"
    while text and font.size(text + tail)[0] > max_width:
        text = text[:-1]
    return text + tail if text else tail


def draw_text(surf: pygame.Surface, font: pygame.font.Font, text: str, pos: tuple[int, int],
              color: tuple[int, int, int], max_width: int | None = None) -> int:
    """Нарисовать строку текста (обрезая по max_width) и вернуть её ширину."""
    if max_width is not None:
        text = fit(font, text, max_width)
    image = font.render(text, True, color)
    surf.blit(image, pos)
    return image.get_width()


def text_size(font: pygame.font.Font, text: str) -> tuple[int, int]:
    return font.size(text)


def wrap_lines(font: pygame.font.Font, text: str, max_width: int,
               max_lines: int = 3) -> list[str]:
    """разбить абзац на строки по ширине; последнюю оборвать многоточием"""
    words = text.split()
    lines: list[str] = []
    current = ""
    leftover: list[str] = []
    for index, word in enumerate(words):
        candidate = (current + " " + word).strip()
        if not current or font.size(candidate)[0] <= max_width:
            current = candidate
            continue
        lines.append(current)
        current = word
        if len(lines) >= max_lines:
            leftover = words[index:]
            current = ""
            break
    if current:
        lines.append(current)
    if leftover and lines:
        lines[-1] += "…"
    return lines


def draw_text_block(surf: pygame.Surface, font: pygame.font.Font, text: str,
                    pos: tuple[int, int], color: tuple[int, int, int],
                    max_width: int, max_lines: int = 2) -> int:
    """Нарисовать абзац с переносом по словам и вернуть занятую высоту."""
    line_height = font.get_linesize()
    y = pos[1]
    for line in wrap_lines(font, text, max_width, max_lines):
        draw_text(surf, font, line, (pos[0], y), color, max_width)
        y += line_height
    return y - pos[1]


def rounded_rect(surf: pygame.Surface, rect: pygame.Rect, color, radius: int = 6) -> None:
    pygame.draw.rect(surf, color, rect, border_radius=radius)


def caption_font(assets: Assets, size: int, label: str, max_width: int,
                 fallback_bold: bool = False) -> pygame.font.Font:
    """Полужирный шрифт, если подпись в него влезает, иначе обычный.

    Тонкие штрихи на 12-14 px сглаживаются так, что чёрная строка выглядит серой,
    поэтому подписи стараемся рисовать полужирным; но и обрезать слово не даём.
    """
    bold = assets.font(size, bold=True)
    if not label or bold.size(label)[0] <= max_width:
        return bold
    return assets.font(size, bold=fallback_bold)


# ---------------------------------------------------------------------------
# Отрисовка доски
# ---------------------------------------------------------------------------

#: сколько стрелок лучших ходов показывать: больше — уже каша на доске
ARROW_LIMIT = 3
#: прозрачность стрелки по рангу варианта: сильнейший — самый заметный
ARROW_ALPHA = (228, 155, 110)
#: насколько стрелка отступает от центров клеток: фигуры под стрелкой остаются видимыми
ARROW_INSET = 0.30
#: шаг «кисти», которой рисуется стержень стрелки (в пикселях)
ARROW_STEP = 2.5

#: высота ряда взятых фигур у края доски как доля размера клетки
TRAY_HEIGHT_RATIO = 0.40
#: ниже этого ряда рисовать уже нечего: подписи превратятся в кашу
TRAY_MIN_HEIGHT = 20
#: порядок взятых фигур в ряду — от тяжёлой к лёгкой
TRAY_ORDER = "QRBNP"
#: зазор между фигурками в ряду (в пикселях)
TRAY_GAP = 3
#: прозрачность подписи «×n», когда фигурок одного достоинства слишком много
TRAY_COUNT_ALPHA = 200


def tray_groups(pieces: Sequence[str]) -> list[tuple[str, int]]:
    """Взятые фигуры, собранные по достоинствам: [('Q', 1), ('P', 5), ...].

    Порядок — TRAY_ORDER (от тяжёлой к лёгкой); редкие достоинства, которых в
    порядке нет, идут в конце.
    """
    counts: dict[str, int] = {}
    for kind in pieces:
        kind = (kind or "").upper()
        if kind and kind != "K":
            counts[kind] = counts.get(kind, 0) + 1
    ordered = [(kind, counts.pop(kind)) for kind in TRAY_ORDER if kind in counts]
    ordered.extend(sorted(counts.items()))
    return ordered


def draw_captured_tray(surf: pygame.Surface, rect: pygame.Rect, assets: Assets,
                       theme: Theme, pieces: Sequence[str], color: int,
                       advantage: int = 0) -> None:
    """Ряд маленьких фигур, взятых у этого цвета, и число его перевеса в пешках.

    Ряд стоит у того края доски, где играет этот цвет: у своего края человек
    видит, что у него уже отобрали. `advantage` — перевес этого цвета в пешках;
    при нулевом или отрицательном перевесе числа рядом с рядом нет (его покажет
    ряд соперника).
    """
    groups = tray_groups(pieces)
    label = "+%d" % advantage if advantage > 0 else ""
    if not groups and not label:
        return
    if rect.height < TRAY_MIN_HEIGHT:
        return
    font = assets.font(max(MIN_FONT, int(rect.height * 0.60)), bold=True)
    number = (font.size(label)[0] + 10) if label else 0
    mini = max(14, rect.height - 2)
    step = mini + TRAY_GAP
    total = sum(count for _, count in groups)
    grouped = total * step > rect.width - number      # по одной фигурке не умещаются
    mid_y = rect.y + (rect.height - mini) // 2
    text_y = rect.y + (rect.height - font.get_height()) // 2
    x = rect.x
    if not grouped:
        for kind, count in groups:
            for _ in range(count):
                surf.blit(assets.mini_piece(kind, color, mini), (x, mid_y))
                x += step
    else:
        note_font = assets.font(max(MIN_FONT, int(rect.height * 0.52)), bold=True)
        for kind, count in groups:
            surf.blit(assets.mini_piece(kind, color, mini), (x, mid_y))
            x += mini
            if count > 1:
                image = note_font.render("×%d" % count, True, theme.text)
                image.set_alpha(TRAY_COUNT_ALPHA)
                surf.blit(image, (x + 1, rect.y + (rect.height - image.get_height()) // 2))
                x += image.get_width() + TRAY_GAP
    if label:
        draw_text(surf, font, label, (x + 8, text_y), theme.text)


@dataclass
class BoardView:
    """Геометрия доски на экране: origin учитывает поле координат."""
    origin: tuple[int, int]
    cell: int
    flipped: bool

    @property
    def size(self) -> int:
        return self.cell * 8

    @property
    def rect(self) -> pygame.Rect:
        x, y = self.origin
        return pygame.Rect(x, y, self.size, self.size)

    def square_at(self, pixel: tuple[int, int]) -> int | None:
        """Клетка под курсором (или None, если вне доски)."""
        x, y = pixel
        cell = self.cell
        fx = (x - self.origin[0]) // cell
        fy = (y - self.origin[1]) // cell
        if not (0 <= fx < 8 and 0 <= fy < 8):
            return None
        file_ = 7 - fx if self.flipped else fx
        rank = fy if self.flipped else 7 - fy
        return rules.sq_of(file_, rank)

    def pixel_of(self, sq: int) -> tuple[int, int]:
        """Верхний левый угол клетки на экране (белый низ, если не перевёрнуто)."""
        file_, rank = rules.file_of(sq), rules.rank_of(sq)
        fx = 7 - file_ if self.flipped else file_
        fy = rank if self.flipped else 7 - rank
        return self.origin[0] + fx * self.cell, self.origin[1] + fy * self.cell

    def center_of(self, sq: int) -> tuple[int, int]:
        x, y = self.pixel_of(sq)
        return x + self.cell // 2, y + self.cell // 2


@dataclass
class BoardArrow:
    """Нарисованная стрелка лучшего хода: куда она ведёт, её ранг и геометрия.

    `rank` — номер посчитанного варианта (0 — сильнейший), `rect` — габарит
    стрелки, `tip` — остриё. Нужно для проверок: по этим полям видно, что стрелка
    легла ровно на нужный ход и не улетела за доску.
    """
    from_square: int
    to_square: int
    rank: int
    rect: pygame.Rect
    tip: tuple[int, int]


class BoardRenderer:
    """Рисует клеточное поле, координаты и все подсветки."""

    def __init__(self, assets: Assets) -> None:
        self.assets = assets

    def draw_field(self, surf: pygame.Surface, view: BoardView, theme: Theme) -> None:
        cell = view.cell
        pygame.draw.rect(surf, theme.board_border,
                         view.rect.inflate(cell // 3, cell // 3), border_radius=4)
        for sq in range(64):
            file_, rank = rules.file_of(sq), rules.rank_of(sq)
            shade = theme.light if (file_ + rank) % 2 == 1 else theme.dark
            x, y = view.pixel_of(sq)
            pygame.draw.rect(surf, shade, (x, y, cell, cell))
        self.draw_labels(surf, view, theme)

    def draw_labels(self, surf: pygame.Surface, view: BoardView, theme: Theme) -> None:
        """Координаты внутри доски: ranks у левого края, files у нижнего.

        Цвет — базовый цвет подписей доски, смешанный с цветом клетки: буквы остаются
        видимыми и на светлой, и на тёмной клетке, но не перетягивают на себя внимание.
        Базу берём из `board_text` темы, а если она не задана — из общего текста: в
        тёмной теме общий цвет светлый, а доска может быть тёплой и светлой.
        """
        font = self.assets.font(max(11, int(view.cell * 0.20)))
        cell = view.cell
        text = theme.board_text if theme.board_text is not None else theme.text
        for sq in range(64):
            file_, rank = rules.file_of(sq), rules.rank_of(sq)
            x, y = view.pixel_of(sq)
            left_column = file_ == 0 if not view.flipped else file_ == 7
            bottom_row = rank == 0 if not view.flipped else rank == 7
            if not (left_column or bottom_row):
                continue
            square = theme.light if (file_ + rank) % 2 == 1 else theme.dark
            color = tuple((3 * t + s) // 4 for t, s in zip(text, square))
            if left_column:
                draw_text(surf, font, rules.RANKS[rank], (x + 4, y + 2), color)
            if bottom_row:
                text_ = rules.FILES[file_]
                draw_text(surf, font, text_,
                          (x + cell - font.size(text_)[0] - 4,
                           y + cell - font.get_height() - 2), color)

    def paint_overlay(self, surf: pygame.Surface, view: BoardView, theme: Theme,
                      selected: int | None = None, targets: Iterable[int] = (),
                      capturing: Iterable[int] = (), last_move: tuple[int, int] | None = None,
                      check_square: int | None = None, hint: Iterable[int] = ()) -> None:
        cell = view.cell
        if last_move:
            for sq in last_move:
                if sq < 0:
                    continue
                x, y = view.pixel_of(sq)
                pygame.draw.rect(surf, theme.last_move, (x, y, cell, cell), 0, 3)
        if selected is not None and selected >= 0:
            x, y = view.pixel_of(selected)
            pygame.draw.rect(surf, theme.selection, (x, y, cell, cell), 0, max(2, cell // 14))
        if check_square is not None and check_square >= 0:
            x, y = view.pixel_of(check_square)
            pygame.draw.rect(surf, theme.check, (x, y, cell, cell), 0, max(3, cell // 12))
        for sq in hint:
            if sq < 0:
                continue
            x, y = view.pixel_of(sq)
            pygame.draw.rect(surf, theme.accent, (x, y, cell, cell), 0, max(2, cell // 18))
        for sq in targets:
            cx, cy = view.center_of(sq)
            radius = max(4, int(cell * 0.13))
            pygame.draw.circle(surf, theme.legal_dot, (cx, cy), radius)
        for sq in capturing:
            x, y = view.pixel_of(sq)
            width = max(3, int(cell * 0.08))
            pygame.draw.rect(surf, theme.capture_ring, (x + 2, y + 2, cell - 4, cell - 4),
                             width, 4)

    def draw_pieces(self, surf: pygame.Surface, view: BoardView, position: rules.Position,
                    hide: int | None = None, skip: Iterable[int] = ()) -> None:
        skip = set(skip)
        size = int(view.cell * 0.90)
        for sq, letter in enumerate(position.board):
            if not letter or sq == hide or sq in skip:
                continue
            sprite = self.assets.piece(rules.kind_of(letter),
                                       rules.color_of(letter), size)
            cx, cy = view.center_of(sq)
            surf.blit(sprite, (cx - size // 2, cy - size // 2))

    def draw_piece_at(self, surf: pygame.Surface, kind: str, color: int,
                      center: tuple[int, int], cell: int, scale: float = 1.0) -> None:
        size = int(cell * 0.90 * scale)
        if size <= 0:
            return
        sprite = self.assets.piece(kind, color, size)
        surf.blit(sprite, (center[0] - size // 2, center[1] - size // 2))

    def draw_animation(self, surf: pygame.Surface, view: BoardView, letter: str,
                       from_sq: int, to_sq: int, progress: float) -> None:
        """Плавный ход: фигура летит из клетки в клетку (progress 0..1)."""
        kind, color = rules.kind_of(letter), rules.color_of(letter)
        ax, ay = view.center_of(from_sq)
        bx, by = view.center_of(to_sq)
        lift = math.sin(math.pi * progress) * view.cell * 0.22
        cx = int(ax + (bx - ax) * progress)
        cy = int(ay + (by - ay) * progress - lift)
        scale = 1.0 + 0.12 * math.sin(math.pi * progress)
        self.draw_piece_at(surf, kind, color, (cx, cy), view.cell, scale)

    def draw_drag(self, surf: pygame.Surface, view: BoardView, letter: str,
                  pixel: tuple[int, int]) -> None:
        self.draw_piece_at(surf, rules.kind_of(letter), rules.color_of(letter),
                           pixel, view.cell, 1.12)

    def draw_move_mark(self, surf: pygame.Surface, view: BoardView, theme: Theme,
                       square: int, glyph: str,
                       color: tuple[int, int, int]) -> pygame.Rect | None:
        """Ярлык оценки хода рядом с клеткой, куда сходила фигура (!! ! !? ?! ? ??).

        Ярлык встаёт в верхний правый угол клетки назначения: координатные подписи
        у доски занимают левый край и нижний ряд, фигуры держатся середины клетки,
        поэтому знак не спорит ни с чем. Фон ярлыка — цвет панели, рамка и сам знак
        цветом оценки: контраст цвета знака с таким фоном во всех темах не ниже 4.9.
        Прямоугольник ярлыка возвращается, чтобы проверка видела, где на доске знак.
        """
        if not glyph:
            return None
        cell = view.cell
        inset = max(2, cell // 20)
        pad = max(2, cell // 20)
        font = self.assets.font(max(MIN_FONT, int(cell * 0.28)), bold=True)
        text = fit(font, glyph, cell - 2 * (inset + pad))    # знак не вылезает за клетку
        tw, th = text_size(font, text)
        x, y = view.pixel_of(square)
        chip = pygame.Rect(x + cell - inset - (tw + 2 * pad), y + inset,
                           tw + 2 * pad, th + 2 * pad)
        radius = max(3, min(chip.width, chip.height) // 4)
        rounded_rect(surf, chip, theme.panel, radius)
        pygame.draw.rect(surf, color, chip, max(1, cell // 30), border_radius=radius)
        draw_text(surf, font, text, (chip.x + (chip.width - tw) // 2,
                                     chip.y + (chip.height - th) // 2), color)
        return chip

    def arrow_path(self, view: BoardView, from_sq: int, to_sq: int) -> list[tuple[float, float]]:
        """Точки стержня стрелки: прямо для всех ходов и дугой для коня.

        Стрелка начинается и заканчивается не в центрах клеток, а с отступом
        (ARROW_INSET): фигура, которая стоит на клетке назначения, не прячется под
        стрелкой. Для коня стержень — квадратичная кривая Безье, отогнутая вбок:
        прямая линия коня идёт через середину доски и теряется среди фигур.
        """
        cell = view.cell
        ax, ay = view.center_of(from_sq)
        bx, by = view.center_of(to_sq)
        dx, dy = bx - ax, by - ay
        span = math.hypot(dx, dy) or 1.0
        ux, uy = dx / span, dy / span
        gap = cell * ARROW_INSET
        start = (ax + ux * gap, ay + uy * gap)
        finish = (bx - ux * gap, by - uy * gap)
        files = abs(rules.file_of(from_sq) - rules.file_of(to_sq))
        ranks = abs(rules.rank_of(from_sq) - rules.rank_of(to_sq))
        if (files, ranks) not in ((1, 2), (2, 1)):
            return [start, finish]
        length = math.hypot(finish[0] - start[0], finish[1] - start[1])
        ctrl = ((start[0] + finish[0]) / 2.0 - uy * length * 0.34,
                (start[1] + finish[1]) / 2.0 + ux * length * 0.34)
        steps = max(14, int(length / ARROW_STEP))
        path: list[tuple[float, float]] = []
        for index in range(steps + 1):
            t = index / steps
            back = 1.0 - t
            path.append((back * back * start[0] + 2.0 * back * t * ctrl[0] + t * t * finish[0],
                         back * back * start[1] + 2.0 * back * t * ctrl[1] + t * t * finish[1]))
        return path

    def draw_best_arrows(self, surf: pygame.Surface, view: BoardView, theme: Theme,
                         moves: Sequence[tuple[int, int]]) -> list[BoardArrow]:
        """Стрелки лучших ходов поверх доски: первый ход посчитанных вариантов.

        Сильнейший вариант — самая заметная стрелка, следующие — прозрачнее: так на
        доске видны и сам выбор, и чередование идей. Стрелок не больше ARROW_LIMIT.
        Каждая рисуется на отдельном слое и затемняется целиком (set_alpha), поэтому
        стыки стержня с остриём не начинают просвечивать темнее. Остриё заканчивается
        до центра клетки назначения: фигура на ней и её ярлык знака оценки остаются
        видимыми. Список стрелок возвращается, чтобы проверка видела, куда они легли.
        """
        cell = view.cell
        pairs = list(moves)[:ARROW_LIMIT]
        arrows: list[BoardArrow] = []
        for index in range(len(pairs) - 1, -1, -1):   # слабейшие раньше: лучшая поверх них
            from_sq, to_sq = pairs[index]
            if from_sq == to_sq or not (0 <= from_sq < 64 and 0 <= to_sq < 64):
                continue
            width = max(4, int(cell * (0.115 if index == 0 else 0.08)))
            path = self.arrow_path(view, from_sq, to_sq)
            shaft, head, tip = self._arrow_shape(path, max(10, int(cell * 0.26)), width * 1.5)
            # путь посчитан в пикселях окна, а слой занимает ровно доску: рисуем со сдвигом
            ox, oy = view.rect.topleft
            layer = pygame.Surface(view.rect.size, pygame.SRCALPHA)
            self._stamp_polyline(layer, [(px - ox, py - oy) for px, py in shaft],
                                 width / 2.0, theme.accent)
            pygame.draw.polygon(layer, theme.accent,
                                [(px - ox, py - oy) for px, py in head])
            layer.set_alpha(ARROW_ALPHA[min(index, len(ARROW_ALPHA) - 1)])
            surf.blit(layer, view.rect.topleft)
            xs = [int(px) for px, _ in path + head]
            ys = [int(py) for _, py in path + head]
            box = pygame.Rect(min(xs), min(ys), max(xs) - min(xs) + 1,
                              max(ys) - min(ys) + 1).inflate(width + 2, width + 2)
            arrows.append(BoardArrow(from_sq, to_sq, index, box, tip))
        return sorted(arrows, key=lambda item: item.rank)

    @staticmethod
    def _arrow_shape(path: Sequence[tuple[float, float]], head_len: int,
                     half: float) -> tuple[list[tuple[float, float]],
                                           list[tuple[float, float]], tuple[int, int]]:
        """Разрезать путь стрелки на стержень и треугольное остриё.

        Стержень обрывается ровно там, где начинается остриё: стрелка не ныряет в
        центр клетки назначения и не перекрывает стоящую там фигуру.
        """
        total = 0.0
        for index in range(len(path) - 1, 0, -1):
            total += math.hypot(path[index][0] - path[index - 1][0],
                                path[index][1] - path[index - 1][1])
        cut = max(0.0, total - head_len)
        shaft: list[tuple[float, float]] = [path[0]]
        walked = 0.0
        for index in range(1, len(path)):
            dx = path[index][0] - path[index - 1][0]
            dy = path[index][1] - path[index - 1][1]
            step = math.hypot(dx, dy)
            if walked + step <= cut:
                shaft.append(path[index])
                walked += step
                continue
            ratio = (cut - walked) / step if step > 0 else 0.0
            shaft.append((path[index - 1][0] + dx * ratio, path[index - 1][1] + dy * ratio))
            break
        base = shaft[-1]
        end = path[-1]
        hx, hy = end[0] - base[0], end[1] - base[1]
        if math.hypot(hx, hy) < 1e-6 and len(path) > 1:
            hx, hy = path[-1][0] - path[-2][0], path[-1][1] - path[-2][1]
        norm = math.hypot(hx, hy) or 1.0
        ux, uy = hx / norm, hy / norm
        head = [(end[0], end[1]),
                (base[0] - uy * half, base[1] + ux * half),
                (base[0] + uy * half, base[1] - ux * half)]
        return shaft, head, (int(end[0]), int(end[1]))

    @staticmethod
    def _stamp_polyline(layer: pygame.Surface, points: Sequence[tuple[float, float]],
                        radius: float, color: tuple[int, int, int]) -> None:
        """Толстый стержень стрелки: кружки через каждые пару пикселей — без ступенек.

        Цвет пишется цельным (алфа 255), а вся стрелка затемняется слоем целиком уже
        после рисования: так перекрывающиеся кружки в местах стыков не становятся
        темнее остальных.
        """
        tint = (color[0], color[1], color[2], 255)
        dots = max(1, int(radius))
        if len(points) == 1:
            pygame.draw.circle(layer, tint, (int(points[0][0]), int(points[0][1])), dots)
            return
        for index in range(len(points) - 1):
            x0, y0 = points[index]
            x1, y1 = points[index + 1]
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / ARROW_STEP))
            for part in range(steps + 1):
                t = part / steps
                pygame.draw.circle(layer, tint,
                                   (int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t)), dots)


# ---------------------------------------------------------------------------
# Полоса оценки
# ---------------------------------------------------------------------------

#: подпись под полосой оценки; она шире самой полосы и свисает влево за её край,
#: поэтому рядом с полосой (например, ряду взятых фигур) нужно остановиться заранее
EVAL_CAPTION = "оценка"
#: насколько шире полосы бывает цифра оценки над ней (ограничение fit в draw_eval_bar)
EVAL_LABEL_EXTRA = 28


def draw_eval_bar(surf: pygame.Surface, rect: pygame.Rect, theme: Theme,
                  centipawns: int | None, assets: Assets, flipped: bool = False,
                  mate: int | None = None) -> None:
    """Вертикальная полоса оценки в глазах белых: плюс — перевес белых.

    Величина передаётся всегда от имени белых, а белая часть полосы занимает ту же
    сторону, что и белые фигуры на доске. Поэтому полоса не переворачивается, когда
    ход переходит от белых к чёрным: она меняется только вместе с позицией.
    """
    pygame.draw.rect(surf, theme.panel_line, rect, 1, 0, 0, 0, 0, 4)
    height = rect.height
    width = rect.width
    if centipawns is None:
        white_part = height // 2
    elif mate is not None:
        white_part = height if mate > 0 else 0
    else:
        value = max(-1200, min(1200, centipawns))
        fraction = 0.5 + value / 2400.0
        white_part = int(round(fraction * height))
        white_part = max(14, min(height - 14, white_part))
    if flipped:
        # Доска перевёрнута: белые фигуры вверху — белая часть полосы тоже вверху.
        white_rect = pygame.Rect(rect.x, rect.y, width, white_part)
        black_rect = pygame.Rect(rect.x, rect.y + white_part, width, height - white_part)
    else:
        white_rect = pygame.Rect(rect.x, rect.bottom - white_part, width, white_part)
        black_rect = pygame.Rect(rect.x, rect.y, width, height - white_part)
    pygame.draw.rect(surf, theme.eval_white, white_rect, 0, 0, 0, 0, 0, 3)
    pygame.draw.rect(surf, theme.eval_black, black_rect, 0, 0, 0, 0, 0, 3)
    font = assets.font(13, bold=True)
    if centipawns is None:
        label = "?"
    elif mate is not None:
        label = ("#%d" % abs(mate)) if mate > 0 else ("-%d" % abs(mate))
    else:
        label = ("%+.1f" % (centipawns / 100.0)).replace("+0.0", "0.0")
    image = font.render(fit(font, label, rect.width + EVAL_LABEL_EXTRA), True, theme.text)
    surf.blit(image, (rect.centerx - image.get_width() // 2, rect.y - image.get_height() - 5))
    caption = assets.font(12, bold=True)
    hint = caption.render(EVAL_CAPTION, True, theme.text)
    surf.blit(hint, (rect.centerx - hint.get_width() // 2, rect.bottom + 5))


# ---------------------------------------------------------------------------
# Виджеты панели
# ---------------------------------------------------------------------------

class Button:
    """Кнопка с подписью; может быть переключателем (on/off) и иметь подпись-подсказку."""

    def __init__(self, rect: pygame.Rect, label: str, action: str = "",
                 tooltip: str = "", toggle: bool = False, active: bool = False,
                 danger: bool = False) -> None:
        self.rect = rect
        self.label = label
        self.action = action or label
        self.tooltip = tooltip
        self.toggle = toggle
        self.active = active
        self.danger = danger
        self.enabled = True
        self.hovered = False

    def contains(self, pixel: tuple[int, int]) -> bool:
        return self.rect.collidepoint(pixel)

    def draw(self, surf: pygame.Surface, assets: Assets, theme: Theme) -> None:
        font = caption_font(assets, 14, self.label, self.rect.width - 12, self.active)
        if not self.enabled:
            color = theme.panel
            text_color = theme.text_muted
        elif self.active:
            color = theme.button_active
            text_color = (255, 255, 255) if theme.key != "light" else theme.panel
        elif self.danger:
            color = theme.warning
            text_color = (255, 255, 255)
        elif self.hovered:
            color = theme.hover
            text_color = theme.text
        else:
            color = theme.button
            text_color = theme.button_text
        pygame.draw.rect(surf, color, self.rect, border_radius=6)
        pygame.draw.rect(surf, theme.panel_line, self.rect, 1, 6)
        label = self.label
        while label and font.size(label)[0] > self.rect.width - 12:
            label = label[:-1]
        image = font.render(label, True, text_color)
        surf.blit(image, (self.rect.x + (self.rect.width - image.get_width()) // 2,
                          self.rect.y + (self.rect.height - image.get_height()) // 2))


class Segmented:
    """Горизонтальный переключатель из нескольких вариантов (уровень, тема, режим)."""

    def __init__(self, rect: pygame.Rect, options: Sequence[tuple[str, str]],
                 selected: int = 0, action: str = "") -> None:
        self.rect = rect
        self.options = list(options)
        self.selected = selected
        self.action = action

    def value(self) -> str:
        if 0 <= self.selected < len(self.options):
            return self.options[self.selected][0]
        return ""

    def set_value(self, value: str) -> None:
        for index, (key, _) in enumerate(self.options):
            if key == value:
                self.selected = index
                return
        self.selected = 0

    def _part_rect(self, index: int) -> pygame.Rect:
        width = self.rect.width // len(self.options)
        x = self.rect.x + index * width
        last = index == len(self.options) - 1
        w = self.rect.width - (x - self.rect.x) if last else width
        return pygame.Rect(x, self.rect.y, w, self.rect.height)

    def hit_index(self, pixel: tuple[int, int]) -> int | None:
        if not self.rect.collidepoint(pixel):
            return None
        for index in range(len(self.options)):
            if self._part_rect(index).collidepoint(pixel):
                return index
        return None

    def draw(self, surf: pygame.Surface, assets: Assets, theme: Theme) -> None:
        pygame.draw.rect(surf, theme.button, self.rect, border_radius=6)
        for index, (_, label) in enumerate(self.options):
            part = self._part_rect(index)
            if index == self.selected:
                pygame.draw.rect(surf, theme.button_active, part, border_radius=6)
            elif index:
                pygame.draw.line(surf, theme.panel_line, (part.left, part.top + 2),
                                 (part.left, part.bottom - 3))
            text_color = (255, 255, 255) if index == self.selected else theme.button_text
            label_font = caption_font(assets, 13, label, part.width - 8)
            label_text = label
            while label_text and label_font.size(label_text)[0] > part.width - 8:
                label_text = label_text[:-1]
            image = label_font.render(label_text, True, text_color)
            surf.blit(image, (part.x + (part.width - image.get_width()) // 2,
                              part.y + (part.height - image.get_height()) // 2))
        pygame.draw.rect(surf, theme.panel_line, self.rect, 1, 6)


class IconButton:
    """Кнопка с миниатюрой фигуры (палитра режима расстановки)."""

    def __init__(self, rect: pygame.Rect, action: str, label: str = "",
                 sprite: pygame.Surface | None = None, active: bool = False) -> None:
        self.rect = rect
        self.action = action
        self.label = label
        self.sprite = sprite
        self.active = active
        self.hovered = False

    def contains(self, pixel: tuple[int, int]) -> bool:
        return self.rect.collidepoint(pixel)

    def draw(self, surf: pygame.Surface, assets: Assets, theme: Theme) -> None:
        if self.active:
            base = theme.button_active
            text_color = (255, 255, 255)
        elif self.hovered:
            base = theme.hover
            text_color = theme.text
        else:
            base = theme.button
            text_color = theme.button_text
        pygame.draw.rect(surf, base, self.rect, border_radius=6)
        pygame.draw.rect(surf, theme.panel_line, self.rect, 1, 6)
        if self.sprite is not None:
            size = self.sprite.get_width()
            surf.blit(self.sprite, (self.rect.x + (self.rect.width - size) // 2,
                                    self.rect.y + 4))
        if self.label:
            font = caption_font(assets, 11, self.label, self.rect.width - 4)
            image = font.render(self.label, True, text_color)
            if self.sprite is None:
                # у кнопки инструмента нет миниатюры — ставим подпись по центру
                label_y = self.rect.y + (self.rect.height - image.get_height()) // 2
            else:
                label_y = self.rect.bottom - image.get_height() - 3
            surf.blit(image, (self.rect.x + (self.rect.width - image.get_width()) // 2, label_y))


class Checkbox:
    def __init__(self, rect: pygame.Rect, label: str, checked: bool = False,
                 action: str = "") -> None:
        self.rect = rect
        self.label = label
        self.checked = checked
        self.action = action

    def contains(self, pixel: tuple[int, int]) -> bool:
        return self.rect.collidepoint(pixel)

    def draw(self, surf: pygame.Surface, assets: Assets, theme: Theme) -> None:
        font = caption_font(assets, 13, self.label, self.rect.width - 30)
        box = pygame.Rect(self.rect.x, self.rect.y + 2, 16, 16)
        pygame.draw.rect(surf, theme.panel, box, 1, 3)
        if self.checked:
            pygame.draw.rect(surf, theme.accent, box, 0, 3)
            pygame.draw.lines(surf, (255, 255, 255), False,
                              [(box.x + 3, box.y + 8), (box.x + 7, box.y + 12),
                               (box.x + 13, box.y + 3)], 2)
        draw_text(surf, font, self.label, (box.right + 6, self.rect.y + 1), theme.text)


class TextField:
    """Однострочное поле ввода (FEN, нотация). Поддерживает клик, Backspace, Ctrl+V."""

    def __init__(self, rect: pygame.Rect, value: str = "", placeholder: str = "",
                 action: str = "", assets: "Assets | None" = None) -> None:
        self.rect = rect
        self.value = value
        self.placeholder = placeholder
        self.action = action
        self.assets = assets
        self.active = False
        self.caret = len(value)
        self.scroll = 0

    def contains(self, pixel: tuple[int, int]) -> bool:
        return self.rect.collidepoint(pixel)

    def set_value(self, value: str) -> None:
        self.value = value
        self.caret = len(value)
        self._fix_scroll()

    def _font(self) -> pygame.font.Font:
        if self.assets is not None:
            return self.assets.font(13)
        return pygame.font.Font(None, 13)

    def _fix_scroll(self) -> None:
        font = self._font()
        width = self.rect.width - 14
        while self.caret > self.scroll and font.size(self.value[self.scroll:self.caret])[0] > width:
            self.scroll += 1

    def type_char(self, char: str) -> None:
        if not char or ord(char) < 32:
            return
        self.value = self.value[:self.caret] + char + self.value[self.caret:]
        self.caret += 1
        self._fix_scroll()

    def backspace(self) -> None:
        if self.caret == 0:
            return
        self.value = self.value[:self.caret - 1] + self.value[self.caret:]
        self.caret -= 1
        self._fix_scroll()

    def delete(self) -> None:
        if self.caret >= len(self.value):
            return
        self.value = self.value[:self.caret] + self.value[self.caret + 1:]
        self._fix_scroll()

    def move_caret(self, delta: int) -> None:
        self.caret = max(0, min(len(self.value), self.caret + delta))
        self._fix_scroll()

    def key_event(self, event) -> bool:
        """Обработать событие KEYDOWN; True, если поле его приняло."""
        if event.key == pygame.K_BACKSPACE:
            self.backspace()
            return True
        if event.key == pygame.K_DELETE:
            self.delete()
            return True
        if event.key == pygame.K_LEFT:
            self.move_caret(-1)
            return True
        if event.key == pygame.K_RIGHT:
            self.move_caret(1)
            return True
        if event.key in (pygame.K_HOME, pygame.K_END):
            self.caret = 0 if event.key == pygame.K_HOME else len(self.value)
            self._fix_scroll()
            return True
        if event.unicode and event.unicode.isprintable():
            self.type_char(event.unicode)
            return True
        return False

    def draw(self, surf: pygame.Surface, assets: Assets, theme: Theme) -> None:
        font = assets.font(13)
        self._font_cached = font
        pygame.draw.rect(surf, theme.panel, self.rect, border_radius=5)
        pygame.draw.rect(surf, theme.accent if self.active else theme.panel_line,
                         self.rect, 1 if not self.active else 2, 5)
        inner = pygame.Rect(self.rect.x + 7, self.rect.y + 4, self.rect.width - 14,
                            self.rect.height - 8)
        visible = self.value[self.scroll:] or ("" if self.value else self.placeholder)
        color = theme.text if self.value else theme.text_muted
        draw_text(surf, font, visible, (inner.x, inner.y), color, inner.width)
        if self.active:
            caret_x = inner.x + font.size(self.value[self.scroll:self.caret])[0]
            caret_x = min(caret_x, inner.right)
            pygame.draw.line(surf, theme.text, (caret_x, inner.y + 1),
                             (caret_x, inner.bottom - 1), 1)


class Section:
    """Заголовок блока панели с опциональной линией-разделителем."""

    def __init__(self, rect: pygame.Rect, title: str) -> None:
        self.rect = rect
        self.title = title

    def draw(self, surf: pygame.Surface, assets: Assets, theme: Theme) -> None:
        font = assets.font(14, bold=True)
        draw_text(surf, font, self.title, (self.rect.x, self.rect.y), theme.text)
        line_y = self.rect.bottom + 2
        pygame.draw.line(surf, theme.panel_line, (self.rect.x, line_y),
                         (self.rect.right, line_y), 1)


def draw_status_line(surf: pygame.Surface, rect: pygame.Rect, assets: Assets, theme: Theme,
                     message: str, kind: str = "info") -> None:
    color = {"info": theme.text, "warn": theme.warning, "good": theme.accent}[kind]
    font = assets.font(14, bold=True)
    draw_text(surf, font, message, (rect.x, rect.y), color, rect.width)


def spinner_font(assets: Assets) -> pygame.font.Font:
    return assets.font(14, bold=True)
