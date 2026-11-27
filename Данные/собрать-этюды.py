# -*- coding: utf-8 -*-
"""Данные\\собрать-этюды.py — собрать локальную базу этюдов из PGN-файлов arves.org.

Что происходит по шагам:
  1. если есть папка `этюды-сырьё` с отдельными файлами конкурсов — склеить их в один
     `этюды.pgn`, добавив каждой записи тег Source (из какого файла этюд);
  2. пропустить записи через отбор из studies.py: оба короля, обычные фигуры, позиция
     по силам обычному Stockfish, решение играется ход за ходом, итог заявлен;
  3. записать годные этюды в `этюды.jsonl` и напечатать отчёт.

Запуск из папки chess-py:
  py -X utf8 Данные\\собрать-этюды.py            собрать из папки этюды-сырьё
  py -X utf8 Данные\\собрать-этюды.py --скачать   сначала скачать файлы по списку источники.txt
  py -X utf8 Данные\\собрать-этюды.py --слить     склеить сырьё и удалить папку этюды-сырьё
"""

from __future__ import annotations

import pathlib
import sys
import time
import urllib.request

DATA_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = DATA_DIR.parent
sys.path.insert(0, str(PROJECT_DIR))

import studies                                            # noqa: E402

RAW_DIR = DATA_DIR / "этюды-сырьё"


def download_raw() -> int:
    """Скачать файлы конкурсов по списку из источники.txt в папку этюды-сырьё."""
    urls = [line.strip() for line in (DATA_DIR / "источники.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and line.strip().startswith("http")]
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    ok, failed = 0, 0
    for url in urls:
        target = RAW_DIR / pathlib.Path(url).name
        if target.exists() and target.stat().st_size > 1000:
            ok += 1
            continue
        request = urllib.request.Request(url, headers={"User-Agent": "chess-py (личная обучающая программа)"})
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                target.write_bytes(response.read())
            ok += 1
        except Exception as exc:                          # noqa: BLE001 — сеть бывает разной
            failed += 1
            print("сбой %s: %s" % (url, exc))
        time.sleep(0.35)
    print("скачано файлов: %d, сбоев: %d" % (ok, failed))
    return failed


def merge_raw(*, remove_raw: bool = False) -> int:
    """Склеить отдельные PGN конкурсов в один файл с тегом Source."""
    files = sorted(RAW_DIR.glob("*.pgn")) if RAW_DIR.is_dir() else []
    if not files:
        print("нет папки %s — нечего склеивать" % RAW_DIR)
        return 1
    out: list[str] = []
    records = 0
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for tags, movetext in studies.iter_pgn_records(text):
            tags["Source"] = path.name
            header = "".join('[%s "%s"]\n' % (name, value) for name, value in tags.items())
            out.append(header + movetext + "\n\n")
            records += 1
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    studies.RAW_PGN_FILE.write_text("\n".join(out), encoding="utf-8")
    print("склеено файлов %d, записей %d -> %s (%d байт)"
          % (len(files), records, studies.RAW_PGN_FILE.name, studies.RAW_PGN_FILE.stat().st_size))
    if remove_raw:
        for path in files:
            path.unlink()
        RAW_DIR.rmdir()
        print("папка этюды-сырьё удалена: исходный список в источники.txt, один файл этюды.pgn собран")
    return 0


def build() -> int:
    if not studies.RAW_PGN_FILE.exists():
        print("нет %s: сначала скачайте и склейте исходники" % studies.RAW_PGN_FILE)
        return 1
    text = studies.RAW_PGN_FILE.read_text(encoding="utf-8", errors="replace")
    found, skipped = studies.build_studies(text)
    studies.save_index(found)
    print("записей в PGN: %d" % (len(found) + len(skipped)))
    print("этюдов отобрано: %d -> %s (%d байт)"
          % (len(found), studies.INDEX_FILE.name, studies.INDEX_FILE.stat().st_size))
    counts: dict[str, int] = {}
    for source, reason in skipped:
        key = reason.split("(")[0].strip()
        counts[key] = counts.get(key, 0) + 1
    print("отброшено: %d" % len(skipped))
    for reason, amount in sorted(counts.items(), key=lambda item: -item[1]):
        print("  %-52s %d" % (reason, amount))
    print()
    studies.report()
    return 0


def main(argv: list[str]) -> int:
    if "--скачать" in argv:
        if download_raw():
            print("часть файлов не скачалась — продолжайте с тем, что есть")
    if RAW_DIR.is_dir():
        if merge_raw(remove_raw="--слить" in argv):
            return 1
    return build()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
