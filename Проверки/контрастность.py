# -*- coding: utf-8 -*-
"""контрастность.py — служебная проверка: читаемость приглушённого текста в темах.

Считает контраст (WCAG) между цветом текста и фоном, на котором он рисуется.

Запуск:  cd chess-py; py -X utf8 Проверки\контрастность.py
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import graphics  # noqa: E402


def luminance(rgb: tuple[int, int, int]) -> float:
    def part(value: int) -> float:
        v = value / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (part(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def main() -> int:
    worst = 99.0
    print("тема      текст/фон                        контраст  нужно ≥ 4.5")
    for key, theme in graphics.THEMES.items():
        pairs = (("обычный на окне", theme.text, theme.background),
                 ("тихий на окне", theme.text_muted, theme.background),
                 ("тихий на панели", theme.text_muted, theme.panel),
                 ("тихий на кнопке", theme.text_muted, theme.button),
                 ("подпись кнопки", theme.button_text, theme.button))
        for name, fg, bg in pairs:
            value = ratio(fg, bg)
            worst = min(worst, value)
            flag = "" if value >= 4.5 else "   <- мало"
            print("%-9s %-26s %6.2f %s%s" % (theme.key, name, value,
                                             "%s" % (bg,), flag))
    print("худший контраст: %.2f" % worst)
    return 0 if worst >= 4.5 else 1


if __name__ == "__main__":
    raise SystemExit(main())
