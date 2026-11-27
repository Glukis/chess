# -*- coding: utf-8 -*-
"""sounds.py — короткие звуки шахматной партии, окно синтезирует их само.

В проекте нет ни звуковых файлов, ни внешней сборки: каждый эффект — глухой стук
деревянной фигуры, звонкого колокольчика шаха, нисходящего финального аккорда —
собран из синусов и коротких шумовых всплесков прямо здесь. Окно проигрывает их
микшером pygame, когда звуковое устройство отзывается; без устройства (или на
служебном драйвере) банк молчит, но сыгранные звуки считает — партия от этого
не ломается.

Звуки (имена — ключи словарей):
  move       — фигура тихо встала на клетку;
  capture    — взятие: тот же стук, но ниже и весомее;
  check      — шах: короткий звонкий колокольчик;
  promotion  — превращение: щелчок, повышающийся тоном;
  end        — конец партии: три нисходящие ноты;
  illegal    — невозможный ход: сухое низкое «бум».

Какой звук относится к сыгранному ходу — решает `move_sound()`: конец партии
важнее шаха, шах важнее превращения, превращение важнее взятия.

Банк `SoundBank` умеет два режима: с живым микшером он синтезирует спрайт звука
при первом обращении и играет его, а без микшера лишь запоминает, какой звук
просили (`last` и счётчики `played`) — так проверку можно гонять и без звука.
"""

from __future__ import annotations

import array
import math
import random

import pygame

#: частота синтеза по умолчанию, когда частота микшера неизвестна
SYNTH_RATE = 22050
#: общая громкость: пики звуков держим заметно ниже полного шкала, чтобы не хрипело
PEAK = 0.55
FULL = 32000

TWO_PI = 2.0 * math.pi


def _clip(value: float) -> int:
    limit = FULL * PEAK
    if value > limit:
        return int(limit)
    if value < -limit:
        return -int(limit)
    return int(round(value))


def _envelope(t: float, decay: float, attack: float = 0.002) -> float:
    """Экспоненциальный хвост с крутым фронтом в пару миллисекунд."""
    ramp = min(1.0, t / attack) if attack > 0.0 else 1.0
    return ramp * math.exp(-t / decay)


def _glide(t: float, start: float, stop: float, glide: float) -> float:
    """Синус с тонущей частотой: стук дерева, где тон сразу уходит вниз.

    Мгновенная частота f(t)=stop+(start-stop)*exp(-t/glide); фаза — её интеграл,
    поэтому тон ложится ровно, без щелчков на стыках.
    """
    phase = TWO_PI * (stop * t + (start - stop) * glide * (1.0 - math.exp(-t / glide)))
    return math.sin(phase)


def _new(rate: int, seconds: float) -> array.array:
    return array.array("h", [0]) * int(rate * seconds)


def _add(buffer: array.array, offset: int, rate: int, seconds: float,
         wave) -> None:
    """Наложить один голос на буфер с начала offset; значения с суммой и клипом."""
    count = int(rate * seconds)
    for i in range(count):
        index = offset + i
        if index >= len(buffer):
            break
        buffer[index] = _clip(buffer[index] + wave(i / rate))


def _move(rate: int) -> array.array:
    """Тихий стук: короткий шумовой щелчок плюс тон, уходящий вниз."""
    total = 0.075
    out = _new(rate, total)

    def voice(t: float) -> float:
        knock = _glide(t, 1150.0, 320.0, 0.006) * _envelope(t, 0.022)
        tick = random.Random(11).uniform(-1.0, 1.0) * _envelope(t, 0.004)
        return 21000.0 * knock * 0.45 + 18000.0 * tick * 0.25
    _add(out, 0, rate, total, voice)
    return out


def _capture(rate: int) -> array.array:
    """Взятие: тот же удар, но ниже, длиннее и с гулким телом."""
    total = 0.13
    out = _new(rate, total)

    def voice(t: float) -> float:
        knock = _glide(t, 900.0, 250.0, 0.008) * _envelope(t, 0.040)
        body = math.sin(TWO_PI * 190.0 * t) * _envelope(t, 0.050)
        crash = random.Random(5).uniform(-1.0, 1.0) * _envelope(t, 0.012)
        return 20000.0 * knock * 0.45 + 14000.0 * body * 0.32 + 16000.0 * crash * 0.35
    _add(out, 0, rate, total, voice)
    return out


def _check(rate: int) -> array.array:
    """Шах: колокольчик — два частичных тона, верхний гаснет быстрее."""
    total = 0.42
    out = _new(rate, total)

    def voice(t: float) -> float:
        bell = math.sin(TWO_PI * 1046.5 * t) * _envelope(t, 0.10)
        shine = math.sin(TWO_PI * 2093.0 * t) * _envelope(t, 0.05)
        hum = math.sin(TWO_PI * 523.3 * t) * _envelope(t, 0.14)
        return 18000.0 * bell * 0.42 + 8000.0 * shine * 0.30 + 6000.0 * hum * 0.22
    _add(out, 0, rate, total, voice)
    return out


def _promotion(rate: int) -> array.array:
    """Превращение: щелчок, всходящий тоном — фигура «вырастает»."""
    step = 0.11
    out = _new(rate, 2 * step)

    def voice_low(t: float) -> float:
        return 16500.0 * math.sin(TWO_PI * 880.0 * t) * _envelope(t, 0.045) * 0.45

    def voice_high(t: float) -> float:
        return 16000.0 * math.sin(TWO_PI * 1318.5 * t) * _envelope(t, 0.06) * 0.42

    _add(out, 0, rate, step, voice_low)
    _add(out, int(rate * step), rate, step, voice_high)
    return out


def _end(rate: int) -> array.array:
    """Конец партии: три ноты вниз — ля, ми, ля октавой ниже."""
    out = _new(rate, 0.62)
    notes = ((440.0, 0.00), (329.6, 0.15), (220.0, 0.31))
    for freq, offset in notes:
        def voice(t: float, freq: float = freq) -> float:
            return 15500.0 * math.sin(TWO_PI * freq * t) * _envelope(t, 0.11) * 0.42
        _add(out, int(rate * offset), rate, 0.30, voice)
    return out


def _illegal(rate: int) -> array.array:
    """Невозможный ход: сухое низкое «бум» с хрипотцой."""
    total = 0.11
    out = _new(rate, total)

    def voice(t: float) -> float:
        body = _glide(t, 150.0, 118.0, 0.05) * _envelope(t, 0.045)
        rasp = math.sin(TWO_PI * 300.0 * t) * 0.35 * _envelope(t, 0.020)
        return (18000.0 * body + 6000.0 * rasp) * 0.42
    _add(out, 0, rate, total, voice)
    return out


_BUILDERS = {
    "move": _move,
    "capture": _capture,
    "check": _check,
    "promotion": _promotion,
    "end": _end,
    "illegal": _illegal,
}

#: имена всех звуков — тот же порядок, что и в панели подсказок
NAMES = tuple(_BUILDERS)


def synth(name: str, rate: int = SYNTH_RATE) -> array.array:
    """Синтезировать звук `name` монофоническим потоком int16 на частоте `rate`."""
    builder = _BUILDERS.get(name)
    if builder is None:
        raise KeyError("неизвестный звук: " + str(name))
    return builder(int(rate))


def move_sound(move, pos_after) -> str:
    """Имя звука для сыгранного хода.

    Порядок важности: конец партии перекрывает шах, шах — превращение,
    превращение — взятие: пользователь должен слышать главное событие хода.
    """
    if pos_after.game_result():
        return "end"
    if pos_after.in_check():
        return "check"
    if getattr(move, "promo", ""):
        return "promotion"
    if move.captured:
        return "capture"
    return "move"


class SoundBank:
    """Звуки партии: синтезирует и играет микшером; без звука только считает."""

    NAMES = NAMES

    def __init__(self, enabled: bool = True) -> None:
        #: переключатель «звуки партии»: выключенный банк молчит и ничего не считает
        self.enabled = bool(enabled)
        #: жив ли микшер; False — звуки лишь записываются в счётчики
        self.available = False
        #: последний запрошенный звук (проверки смотрят на него)
        self.last = ""
        #: сколько раз просили каждый звук
        self.played: dict[str, int] = {}
        self._spec: tuple[int, int, int] | None = None
        self._sprites: dict[str, pygame.mixer.Sound] = {}
        self._open_mixer()

    # ------------------------------------------------------------------
    def _open_mixer(self) -> None:
        spec = None
        try:
            if pygame.mixer.get_init() is None:
                pygame.mixer.init(SYNTH_RATE, -16, 2, 512)
            spec = pygame.mixer.get_init()
        except Exception:       # noqa: BLE001 — аудио капризно: нет звука, и ладно
            spec = None
        if not spec:
            return
        driver = ""
        try:
            driver = (pygame.mixer.get_driver() or "").lower()
        except (AttributeError, pygame.error):
            driver = ""
        if driver == "dummy":
            #: служебный аудиодрайвер не играет, а SDL_mixer на нём не только молчит,
            #: но и падает; в этом режиме банк только считает запрошенные звуки
            return
        freq, width, channels = int(spec[0]), abs(int(spec[1])), int(spec[2])
        if width != 16:
            #: синтез говорит шестнадцатибитными семплами; экзотические форматы
            #: микшера не берём — пусть партия идёт без звука, но ровно
            return
        self._spec = (freq, channels if channels > 0 else 1, width)
        self.available = True

    def _build(self, name: str) -> pygame.mixer.Sound | None:
        assert self._spec is not None
        freq, channels, _width = self._spec
        mono = synth(name, freq)
        if channels > 1:
            stereo = array.array("h")
            pad = [0] * (channels - 1)
            for value in mono:
                stereo.append(value)
                stereo.extend(pad)
            mono = stereo
        try:
            return pygame.mixer.Sound(buffer=mono.tobytes())
        except pygame.error:
            self.available = False
            return None

    # ------------------------------------------------------------------
    def play(self, name: str) -> None:
        """Сыграть звук `name`; выключенный или неизвестный звук — не звук."""
        if not self.enabled or name not in self.NAMES:
            return
        self.last = name
        self.played[name] = self.played.get(name, 0) + 1
        if not self.available:
            return
        sprite = self._sprites.get(name)
        if sprite is None:
            sprite = self._build(name)
            if sprite is None:
                return
            self._sprites[name] = sprite
        try:
            sprite.play()
        except pygame.error:
            self.available = False

    def reset(self) -> None:
        """Забыть счётчики — проверки считают каждый сценарий с нуля."""
        self.played.clear()
        self.last = ""
