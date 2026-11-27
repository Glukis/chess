# -*- coding: utf-8 -*-
"""Шахматы.pyw — запуск графического интерфейса двойным щелчком (без консоли).

Файл можно оставить в папке chess-py и открывать из проводника: он сам
добавляет свою папку в путь поиска модулей. Если что-то пошло не так (нет
pygame, не найден Stockfish), текст ошибки пишется в
«Проверки/ошибка-запуска.txt» и показывается маленьким окном, чтобы запуск
не закрывался молча.

Запуск из консоли (удобно для отладки):  py -X utf8 gui.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def report(text: str) -> None:
    """Сохранить аварию в файл и, если получится, показать её в окне."""
    folder = HERE / "Проверки"
    try:
        folder.mkdir(exist_ok=True)
        (folder / "ошибка-запуска.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("Шахматы не запустились", text[:1500])
        root.destroy()
    except Exception:
        print(text, file=sys.stderr)


def main() -> int:
    try:
        import gui
    except Exception:
        report(traceback.format_exc())
        return 1
    try:
        gui.main()
    except Exception:
        report(traceback.format_exc())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
