#!/usr/bin/env python3
"""Гармоническая функция времени: самостоятельный первый слой музыкальной модели.

Гармония здесь не следствие нот, а функция времени H(t): в каждый момент части известен аккорд
(буквенное обозначение и ступень), локальная тоника, аккордовые звуки, бас, вводный тон и его цель,
септима аккорда, функция (T, S, D, побочные D/x и S/x), границы фраз и каденции.
Все остальные слои строятся от неё: аккомпанемент и бас выводятся из H(t) алгоритмически (realize),
мелодические фразы ставятся на неё и проверяются против неё (classify), оркестровка только
отображает голоса. Модуль без зависимостей, его же использует verify_music.py.
"""
import math
import re
from dataclasses import dataclass, field

LETTER = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
MAJOR = (0, 2, 4, 5, 7, 9, 11)
QUALITY = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "m7": (0, 3, 7, 10), "maj7": (0, 4, 7, 11),
           "m7b5": (0, 3, 6, 10), "dim": (0, 3, 6), "dim7": (0, 3, 6, 9)}
TRIAD = {"": "maj", "7": "maj", "maj7": "maj", "m": "min", "m7": "min", "m7b5": "dim", "dim": "dim", "dim7": "dim"}
NUMERALS = ("vii", "iii", "ii", "iv", "vi", "v", "i")
DEGREE = {"i": 0, "ii": 1, "iii": 2, "iv": 3, "v": 4, "vi": 5, "vii": 6}
BASE_FUNCTION = {0: "T", 1: "S", 2: "T", 3: "S", 4: "D", 5: "T", 6: "D"}
PC_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
PC_SHARP = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
EPS = 1e-6


def parse_pc(text):
    """Имя ступени (Bb, F#, C) в класс высоты 0..11 и остаток строки."""
    pc = LETTER[text[0]]
    i = 1
    while i < len(text) and text[i] in "#b" and not (text[i] == "b" and text[i:].startswith("b5")):
        pc += 1 if text[i] == "#" else -1
        i += 1
    return pc % 12, text[i:]


def pc_name(pc, key_pc=10):
    sharp_keys = {7, 2, 9, 4, 11}
    return (PC_SHARP if key_pc in sharp_keys else PC_NAMES)[pc % 12]


LETTERS = "CDEFGAB"
LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def spell(letter_idx, pc):
    """Имя звука pc на ступени-букве letter_idx (C=0 … B=6) с нужным знаком."""
    letter = LETTERS[letter_idx % 7]
    diff = (pc - LETTER_PC[letter] + 6) % 12 - 6
    return letter + {0: "", 1: "#", 2: "##", -1: "b", -2: "bb"}[diff]


def chord_spelling(ch, pc):
    """Написание звука по буквам аккорда (терция D7 это F#, а не Gb); цель вводного на букву выше."""
    rl = LETTERS.index(ch.symbol[0])
    for k, x in enumerate(ch.tones):
        if x == pc:
            return spell(rl + 2 * k, pc)
    if ch.leading is not None and pc == ch.target:
        return spell(LETTERS.index(chord_spelling(ch, ch.leading)[0]) + 1, pc)
    return pc_name(pc, ch.tonic)


def parse_symbol(sym):
    """Буквенное обозначение (Bb, Gm, F7, Bb/D, Am7b5, Cm7) в корень, качество, звуки и бас."""
    head, _, bass = sym.partition("/")
    root, qual = parse_pc(head)
    if qual not in QUALITY:
        raise ValueError(f"неизвестное качество аккорда: {sym}")
    tones = tuple((root + i) % 12 for i in QUALITY[qual])
    bass_pc = parse_pc(bass)[0] if bass else root
    if bass_pc not in tones:
        raise ValueError(f"бас {bass} не звук аккорда {sym}")
    return root, qual, tones, bass_pc


def parse_roman(roman, tonic):
    """Ступень (I, vi, ii7, V7, I6, viiø7, V7/vi) в корень, трезвучие, септиму, обращение, функцию."""
    main, _, sec = roman.partition("/")
    local = tonic
    if sec:
        local = (tonic + MAJOR[DEGREE[sec.lower()]]) % 12
    low = main.lower()
    num = next(n for n in NUMERALS if low.startswith(n))
    rest = main[len(num):]
    upper = main[:len(num)].isupper()
    deg = DEGREE[num]
    root = (local + MAJOR[deg]) % 12
    if "ø" in rest or "°" in rest:
        triad = "dim"
    else:
        triad = "maj" if upper else "min"
    fig = "".join(ch for ch in rest if ch.isdigit())
    seventh = fig in ("7", "65", "43", "42")
    inversion = {"": 0, "7": 0, "6": 1, "65": 1, "64": 2, "43": 2, "42": 3}[fig]
    if sec:
        function = ("D/" if deg in (4, 6) else "S/") + sec
    else:
        function = BASE_FUNCTION[deg]
    return {"root": root, "triad": triad, "seventh": seventh, "inversion": inversion, "function": function,
            "local_tonic": local}


@dataclass
class Chord:
    """Один отрезок гармонической функции времени."""
    start: float
    dur: float
    symbol: str
    roman: str
    key: str
    tonic: int
    root: int
    quality: str
    tones: tuple
    bass: int
    function: str
    local_tonic: int
    phrase: int = 0
    cadence: str = ""
    label: str = ""
    seventh: object = None
    leading: object = None
    target: object = None
    fermata: bool = False

    @property
    def end(self):
        return self.start + self.dur

    @property
    def is_dominant(self):
        return self.function.startswith("D")

    @property
    def inversion(self):
        return self.tones.index(self.bass)

    def has(self, pitch):
        return pitch % 12 in self.tones

    def role(self, pitch):
        """Роль звука в аккорде: 1, 3, 5, 7 или None."""
        pc = pitch % 12
        if pc not in self.tones:
            return None
        return (1, 3, 5, 7)[self.tones.index(pc)]

    def describe(self):
        return f"{self.symbol} ({self.roman}, {self.function})"


def make_chord(key, symbol, roman, start, dur, function=None, label="", cadence="", fermata=False):
    tonic = parse_pc(key)[0]
    root, qual, tones, bass = parse_symbol(symbol)
    rn = parse_roman(roman, tonic)
    fn = function or rn["function"]
    seventh = tones[3] if len(tones) == 4 else None
    leading = target = None
    if fn.startswith("D"):
        if TRIAD[qual] == "maj":
            leading, target = (root + 4) % 12, (root + 5) % 12
        else:
            leading, target = root, (root + 1) % 12
    return Chord(start, dur, symbol, roman, key, tonic, root, qual, tones, bass, fn, rn["local_tonic"],
                 cadence=cadence, label=label or roman, seventh=seventh, leading=leading, target=target,
                 fermata=fermata)


def roman_matches(ch):
    """Ступень согласована с буквенным обозначением: корень, качество трезвучия, септима, обращение."""
    rn = parse_roman(ch.roman, ch.tonic)
    problems = []
    if rn["root"] != ch.root:
        problems.append(f"корень ступени {pc_name(rn['root'])} не равен корню {ch.symbol}")
    if rn["triad"] != TRIAD[ch.quality]:
        problems.append(f"качество ступени {rn['triad']} не равно {TRIAD[ch.quality]} у {ch.symbol}")
    if rn["seventh"] != (ch.seventh is not None):
        problems.append(f"септима ступени {ch.roman} не совпадает с {ch.symbol}")
    if rn["inversion"] != ch.inversion:
        problems.append(f"обращение ступени {ch.roman} не совпадает с басом {ch.symbol}")
    return problems


class Timeline:
    """H(t): последовательность аккордов без пропусков и наложений, фразы и каденции."""

    def __init__(self, key, chords):
        self.key = key
        self.tonic = parse_pc(key)[0]
        self.chords = chords
        phrase = 0
        for ch in chords:
            ch.phrase = phrase
            if ch.cadence:
                phrase += 1

    @property
    def start(self):
        return self.chords[0].start

    @property
    def end(self):
        return self.chords[-1].end

    def at(self, t):
        for ch in self.chords:
            if ch.start - EPS <= t < ch.end - EPS:
                return ch
        return None

    def over(self, s, e):
        return [ch for ch in self.chords if ch.start < e - EPS and ch.end > s + EPS]

    def index(self, ch):
        return self.chords.index(ch)

    def next(self, ch):
        i = self.index(ch)
        return self.chords[i + 1] if i + 1 < len(self.chords) else None

    def prev(self, ch):
        i = self.index(ch)
        return self.chords[i - 1] if i else None

    def phrases(self):
        out = {}
        for ch in self.chords:
            out.setdefault(ch.phrase, []).append(ch)
        return [out[k] for k in sorted(out)]

    def table(self):
        rows = []
        for ch in self.chords:
            nm = lambda x: chord_spelling(ch, x)  # noqa: E731
            lt = f"{nm(ch.leading)}→{nm(ch.target)}" if ch.leading is not None else ""
            sv = nm(ch.seventh) if ch.seventh is not None else ""
            rows.append((ch.start, ch.dur, ch.symbol, ch.label, ch.function,
                         " ".join(nm(x) for x in ch.tones), nm(ch.bass), lt, sv,
                         ch.phrase + 1, ch.cadence))
        return rows


def plan(key, rows, start=0.0):
    """Гармонический план: строки (буквенное, ступень, доли[, опции]) подряд от start."""
    t = start
    chords = []
    for row in rows:
        sym, roman, beats = row[:3]
        opts = row[3] if len(row) > 3 else {}
        chords.append(make_chord(key, sym, roman, t, beats, **opts))
        t += beats
    return Timeline(key, chords)


# Метрика 4/4: сильная доля такта 3, третья доля 2, вторая и четвёртая 1, доли между ними 0.
def weight(t):
    pos = t % 4.0
    if abs(pos) < EPS or abs(pos - 4.0) < EPS:
        return 3
    if abs(pos - 2.0) < EPS:
        return 2
    if abs(pos - round(pos)) < EPS:
        return 1
    return 0


def is_step(a, b):
    return 1 <= abs(a - b) <= 2


def is_leap(a, b):
    return abs(a - b) >= 3


CONNECT = 1.01  # пауза больше доли разрывает мелодическую связь двух нот одного голоса


def neighbours(line, i):
    s, d, x = line[i][:3]
    prev = line[i - 1] if i and s - (line[i - 1][0] + line[i - 1][1]) <= CONNECT else None
    nxt = line[i + 1] if i + 1 < len(line) and line[i + 1][0] - (s + d) <= CONNECT else None
    return prev, nxt


def consonant(tl, note):
    ch = tl.at(note[0])
    return ch is not None and ch.has(note[2])


def classify(tl, line, i, role="line"):
    """Функция каждого звука голоса относительно H(t).

    Возвращает список (аккорд, ярлык) по всем аккордам, над которыми звучит нота. Ярлык: аккордовый
    звук (1, 3, 5, 7) или тип неаккордового звука: проходящий, вспомогательный, задержание,
    задержание вверх (ретардация), апподжиатура, камбиата (уход скачком), неполная вспомогательная,
    предъём, органный пункт. None означает необъяснённый диссонанс, это ошибка."""
    s, d, x = line[i][:3]
    prev, nxt = neighbours(line, i)
    out = []
    segs = tl.over(s, s + d - 0.05) or tl.over(s, s + d)
    for k, ch in enumerate(segs):
        r = ch.role(x)
        if r is not None:
            out.append((ch, str(r)))
            continue
        label = None
        if role == "pedal":
            first, last = tl.at(s), tl.at(min(s + d, tl.end) - 0.01)
            if first and last and first.has(x) and last.has(x):
                label = "органный пункт"
            out.append((ch, label))
            continue
        if k == 0 and ch.start <= s + EPS:
            label = _onset_dissonance(tl, ch, line[i], prev, nxt)
        else:
            # нота тянется через смену гармонии: только задержание (приготовлено в предыдущем аккорде,
            # разрешается шагом вниз в аккордовый звук внутри этого аккорда)
            before = segs[k - 1] if k else tl.prev(ch)
            prepared = before is not None and before.has(x)
            if prepared and nxt is not None and nxt[0] < ch.end - EPS and 1 <= x - nxt[2] <= 2 and ch.has(nxt[2]):
                label = "задержание"
            elif prepared and nxt is not None and nxt[0] < ch.end - EPS and nxt[2] - x == 1 and ch.has(nxt[2]):
                label = "задержание вверх"
        out.append((ch, label))
    return out


def _onset_dissonance(tl, ch, note, prev, nxt):
    s, d, x = note[:3]
    nxt_ok = nxt is not None and consonant(tl, nxt)
    prev_ok = prev is not None and (consonant(tl, prev) or (tl.at(s) is not None and tl.at(s).has(prev[2])))
    same_chord_next = nxt is not None and tl.at(nxt[0]) is ch
    if prev is not None and nxt is not None:
        if prev_ok and nxt_ok and is_step(prev[2], x) and is_step(x, nxt[2]) and (x - prev[2]) * (nxt[2] - x) > 0:
            return "проходящий"
        if prev_ok and nxt_ok and is_step(prev[2], x) and nxt[2] == prev[2]:
            return "вспомогательный"
    if prev is not None and prev[2] == x and abs(prev[0] + prev[1] - s) < 0.1 and tl.at(prev[0]) is not ch \
            and tl.at(prev[0]) is not None and tl.at(prev[0]).has(x) and nxt is not None and same_chord_next \
            and ch.has(nxt[2]) and weight(s) >= 1:
        if 1 <= x - nxt[2] <= 2:
            return "задержание"
        if nxt[2] - x == 1:
            return "задержание вверх"
    if nxt is not None and same_chord_next and ch.has(nxt[2]) and is_step(x, nxt[2]) and weight(s) >= max(1, weight(nxt[0])):
        return "апподжиатура"
    if prev is not None and prev_ok and nxt_ok and is_step(prev[2], x) and is_leap(x, nxt[2]) \
            and (x - prev[2]) * (nxt[2] - x) < 0 and weight(s) < weight(prev[0]) and weight(s) <= 1:
        return "камбиата (уход скачком)"
    if prev is not None and prev_ok and nxt_ok and is_leap(prev[2], x) and is_step(x, nxt[2]) \
            and (x - prev[2]) * (nxt[2] - x) < 0 and weight(s) <= 1 and weight(s) < weight(nxt[0]):
        return "неполная вспомогательная"
    if nxt is not None and nxt[2] == x and abs(ch.end - nxt[0]) < 0.1 and tl.at(nxt[0]) is not None \
            and tl.at(nxt[0]).has(x) and weight(s) <= 1 and d <= 1.0 + EPS:
        return "предъём"
    return None


# ---------------------------------------------------------------- вывод аккомпанемента из H(t)

def _sounding(notes, t):
    cur = None
    for s, d, x in notes:
        if s <= t + EPS and t < s + d - EPS:
            cur = x
    return cur


def candidates(ch, ranges, nvoices, prev=None, window=9, with_bass=True, avoid=frozenset(), have=frozenset(), pac_top=False):
    """Все расположения аккорда ch: бас это бас H(t), верхние голоса только аккордовые звуки."""
    out = []
    lo_b, hi_b = ranges[0]
    basses = [p for p in range(lo_b, hi_b + 1) if (p % 12 == ch.bass if with_bass else p % 12 in ch.tones)]
    pools = []
    for lo, hi in ranges[1:]:
        pools.append([p for p in range(lo, hi + 1) if p % 12 in ch.tones])
    need = {ch.root, ch.tones[1]} | ({ch.seventh} if ch.seventh is not None else set())
    if nvoices >= 4 and ch.seventh is None:
        need.add(ch.tones[2])
    if nvoices <= 2:
        need = {ch.tones[1]} | ({ch.seventh} if ch.seventh is not None else set())
        need = set(list(need)[:nvoices])
    need -= set(avoid) | set(have)

    def rec(i, acc):
        if i == nvoices:
            out.append(tuple(acc))
            return
        for p in pools[i - 1]:
            if p <= acc[-1]:
                continue
            if i >= 2 and p - acc[-1] > 12:
                continue
            if prev is not None and abs(p - prev[i]) > window:
                continue
            rec(i + 1, acc + [p])

    for b in basses:
        if prev is not None and abs(b - prev[0]) > (12 if with_bass else window):
            continue
        rec(1, [b])
    good = []
    for v in out:
        pcs = [p % 12 for p in v]
        if set(pcs) & set(avoid):
            continue
        if pac_top and ch.cadence == "PAC" and pcs[-1] != ch.tonic:
            continue
        if not need <= set(pcs):
            continue
        if ch.leading is not None and pcs.count(ch.leading) > 1:
            continue
        if ch.seventh is not None and pcs.count(ch.seventh) > 1:
            continue
        good.append(v)
    return good


def transition_ok(a, b, ca, cb, onsets, externals, with_bass=True):
    """Голосоведение двух соседних расположений и против уже написанных голосов (externals)."""
    n = len(a)
    for i in range(n):
        if i + 1 < n and (b[i] >= b[i + 1] or b[i + 1] < a[i] or b[i] > a[i + 1]):
            return False
    for i in range(n):
        for j in range(i + 1, n):
            if a[i] != b[i] and a[j] != b[j]:
                if abs(a[j] - a[i]) % 12 == abs(b[j] - b[i]) % 12 and abs(b[j] - b[i]) % 12 in (0, 7):
                    return False
    same = (ca.root, ca.quality) == (cb.root, cb.quality)
    for i in range(n):
        if not same and ca.leading is not None and a[i] % 12 == ca.leading and cb.has(ca.target):
            if b[i] - a[i] != 1:
                return False
        if not same and ca.seventh is not None and a[i] % 12 == ca.seventh:
            if not (1 <= a[i] - b[i] <= 2 and cb.has(b[i])):
                return False
        if cb.seventh is not None and b[i] % 12 == cb.seventh and not cb.is_dominant and not same:
            if not (a[i] == b[i] or is_step(a[i], b[i])):
                return False
    # скрытые квинты и октавы между басом и верхним голосом при скачке верхнего
    if with_bass and (b[0] - a[0]) * (b[-1] - a[-1]) > 0 and (b[-1] - b[0]) % 12 in (0, 7) and abs(b[-1] - a[-1]) > 2:
        return False
    for i in range(n):
        t = onsets[i]
        tp = t - (cb.start - ca.start)
        for ext in externals:
            ep, e1 = _sounding(ext, tp + 0.06), _sounding(ext, t + 0.06)
            if ep is not None and e1 is not None and ep != e1 and a[i] != b[i]                     and abs(a[i] - ep) % 12 == abs(b[i] - e1) % 12 and abs(b[i] - e1) % 12 in (0, 7):
                return False
            e0 = _sounding(ext, t - 0.06)
            if e1 is None:
                continue
            if b[i] % 12 == e1 % 12 and ((cb.leading is not None and e1 % 12 == cb.leading) or
                                         (cb.seventh is not None and e1 % 12 == cb.seventh)):
                return False
            if e0 is not None and e0 != e1 and a[i] != b[i]:
                if abs(a[i] - e0) % 12 == abs(b[i] - e1) % 12 and abs(b[i] - e1) % 12 in (0, 7):
                    return False
    return True


def transition_why(a, b, ca, cb, onsets, externals, with_bass=True):
    """Голосоведение двух соседних расположений и против уже написанных голосов (externals)."""
    n = len(a)
    for i in range(n):
        if i + 1 < n and (b[i] >= b[i + 1] or b[i + 1] < a[i] or b[i] > a[i + 1]):
            return "r1"
    for i in range(n):
        for j in range(i + 1, n):
            if a[i] != b[i] and a[j] != b[j]:
                if (a[j] - a[i]) % 12 == (b[j] - b[i]) % 12 and (b[j] - b[i]) % 12 in (0, 7):
                    return "r2"
    same = (ca.root, ca.quality) == (cb.root, cb.quality)
    for i in range(n):
        if not same and ca.leading is not None and a[i] % 12 == ca.leading and cb.has(ca.target):
            if b[i] - a[i] != 1:
                return "r3"
        if not same and ca.seventh is not None and a[i] % 12 == ca.seventh:
            if not (1 <= a[i] - b[i] <= 2 and cb.has(b[i])):
                return "r4"
        if cb.seventh is not None and b[i] % 12 == cb.seventh and not cb.is_dominant and not same:
            if not (a[i] == b[i] or is_step(a[i], b[i])):
                return "r5"
    # скрытые квинты и октавы между басом и верхним голосом при скачке верхнего
    if with_bass and (b[0] - a[0]) * (b[-1] - a[-1]) > 0 and (b[-1] - b[0]) % 12 in (0, 7) and abs(b[-1] - a[-1]) > 2:
        return "r6"
    for i in range(n):
        t = onsets[i]
        for ext in externals:
            e0, e1 = _sounding(ext, t - 0.06), _sounding(ext, t + 0.06)
            if e1 is None:
                continue
            if b[i] % 12 == e1 % 12 and ((cb.leading is not None and e1 % 12 == cb.leading) or
                                         (cb.seventh is not None and e1 % 12 == cb.seventh)):
                return "r7"
            if e0 is not None and e0 != e1 and a[i] != b[i]:
                if abs(a[i] - e0) % 12 == abs(b[i] - e1) % 12 and abs(b[i] - e1) % 12 in (0, 7):
                    return "r8"
    return None


def _through_bad(p, b, c0, cm, c1, offsets, externals):
    """Параллели «через акцент»: аккорд cm слабее соседних, сравниваем c0 и c1."""
    if weight(cm.start) >= min(weight(c0.start), weight(c1.start)):
        return False
    n = len(b)
    for i in range(n):
        for j in range(i + 1, n):
            if p[i] != b[i] and p[j] != b[j] and abs(p[j] - p[i]) % 12 == abs(b[j] - b[i]) % 12 \
                    and abs(b[j] - b[i]) % 12 in (0, 7):
                return True
        t0, t1 = c0.start + offsets[i] + 0.06, c1.start + offsets[i] + 0.06
        for ext in externals:
            e0, e1 = _sounding(ext, t0), _sounding(ext, t1)
            if e0 is not None and e1 is not None and e0 != e1 and p[i] != b[i] \
                    and abs(p[i] - e0) % 12 == abs(b[i] - e1) % 12 and abs(b[i] - e1) % 12 in (0, 7):
                return True
    return False


def realize(chords, ranges, offsets, externals=(), start=None, fixed=None, beam=150, with_bass=True, pac_top=False):
    """Расположения для последовательности аккордов H(t): поиск по лучу с жёсткими правилами.

    ranges: диапазон каждого голоса (бас первым), offsets: сдвиг атаки голоса от начала аккорда
    (фигурация), externals: уже написанные голоса части (мелодии), fixed: {номер аккорда: расположение}."""
    n = len(ranges)

    def avoid(ch):
        tend = {x for x in (ch.leading, ch.seventh) if x is not None}
        out = set()
        for ext in externals:
            for s, d, x in ext:
                if s < ch.end - 0.06 and s + d > ch.start + 0.06 and x % 12 in tend:
                    out.add(x % 12)
        return frozenset(out)

    def have(ch):
        return frozenset(x % 12 for ext in externals for s, d, x in ext if s <= ch.start + 0.06 < s + d)
    states = [(0.0, [v]) for v in ([start] if start else candidates(chords[0], ranges, n, with_bass=with_bass,
                                                                     avoid=avoid(chords[0]), have=have(chords[0]), pac_top=pac_top))]
    if not states:
        raise ValueError(f"нет расположения для {chords[0].describe()} в {chords[0].start}")
    if fixed and 0 in fixed:
        states = [(0.0, [fixed[0]])]
    for k in range(1, len(chords)):
        ca, cb = chords[k - 1], chords[k]
        prev_states = states
        nxt = []
        for cost, path in states:
            a = path[-1]
            cands = [fixed[k]] if fixed and k in fixed else candidates(cb, ranges, n, a, with_bass=with_bass, avoid=avoid(cb), have=have(cb), pac_top=pac_top)
            for b in cands:
                onsets = [cb.start + o for o in offsets]
                if not transition_ok(a, b, ca, cb, onsets, externals, with_bass):
                    continue
                c = cost
                if k >= 2 and _through_bad(path[-2], b, chords[k - 2], ca, cb, offsets, externals):
                    c += 60 + sum(abs(x - y) for x, y in zip(a, b))
                pcs = [p % 12 for p in b]
                if cb.seventh is None and pcs.count(cb.tones[1]) > 1:
                    c += 3
                c += 0.5 * abs(b[-1] - a[-1])
                nxt.append((c, path + [b]))
        nxt.sort(key=lambda z: z[0])
        seen, states = set(), []
        for c, path in nxt:
            if path[-1] in seen:
                continue
            seen.add(path[-1])
            states.append((c, path))
            if len(states) >= beam:
                break
        if not states:
            why = {}
            for cost, path in []:
                pass
            a0 = min(prev_states, key=lambda z: z[0])[1][-1]
            for b in candidates(cb, ranges, n, a0, with_bass=with_bass, avoid=avoid(cb), have=have(cb), pac_top=pac_top):
                r = transition_why(a0, b, ca, cb, [cb.start + o for o in offsets], externals, with_bass)
                why[r] = why.get(r, 0) + 1
            raise ValueError(f"нет расположения для {cb.describe()} в {cb.start}: из {a0} {why}")
    return min(states, key=lambda z: z[0])[1]


FIT_CHOICES = (0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)


def fit_rhythm(tl, pitches, start, total, base, prev=None, choices=FIT_CHOICES, role="melody", against=()):
    """Ритм мелодической фразы как функция H(t): высоты заданы, длительности ищутся так, чтобы каждый звук
    был аккордовым или правильно обращённым неаккордовым (classify), а ритм был ближе всего к base."""
    n = len(pitches)
    scale = total / float(sum(base))
    pref = [b * scale for b in base]
    end = start + total
    ctx = [prev] if prev else []
    best = [None, 1e18]

    def ok(line, i):
        return all(lbl is not None for _c, lbl in classify(tl, line, i, role))

    def build(durs):
        out, t = [], start
        for k, d in enumerate(durs):
            out.append((t, d, pitches[k]))
            t += d
        return ctx + out

    def rec(i, t, durs, cost):
        if cost >= best[1]:
            return
        if i == n:
            line = build(durs)
            if ok(line, len(ctx) + n - 1) and not tendency_errors(tl, line):
                ev = [(s, s + d, x) for s, d, x in line]
                if not any(pair_parallels(ev, a) for a in against):
                    best[0], best[1] = list(durs), cost
            return
        rem = n - i - 1
        for d in sorted(choices, key=lambda c: abs(math.log(c / pref[i]))):
            if t + d + 0.5 * rem > end + EPS:
                continue
            if rem == 0 and abs(t + d - end) > EPS:
                continue
            d2 = durs + [d]
            if i > 0 or ctx:
                line = build(d2)
                if not ok(line, len(line) - 2):
                    continue
            rec(i + 1, t + d, d2, cost + abs(math.log(d / pref[i])))

    rec(0, start, [], 0.0)
    if best[0] is None:
        raise ValueError(f"нет ритма для фразы {pitches} на H(t) с {start} длиной {total}")
    return best[0]



def sounding_at(ev, t, with_end=False):
    cur = None
    for s, e, x in ev:
        if s <= t + EPS and t < e - 0.05:
            cur = (x, e)
    if with_end:
        return cur
    return cur[0] if cur else None


def pair_parallels(ea, eb):
    """Квинты и октавы двух голосов (ev = (старт, конец, высота)): соседние вертикали и через акцентную,
    параллельные и встречные. Возвращает [(t0, t1, 'октавы'|'квинты', как)]."""
    times = sorted({s for s, _e, _x in ea} | {s for s, _e, _x in eb})
    sl, ends = [], []
    for t in times:
        ra, rb = sounding_at(ea, t, True), sounding_at(eb, t, True)
        sl.append((t, ra[0] if ra else None, rb[0] if rb else None))
        ends.append(min(ra[1] if ra else t, rb[1] if rb else t))
    out = []
    for k in range(len(sl) - 1):
        for j in (k + 1, k + 2):
            if j >= len(sl):
                continue
            t0, a0, b0 = sl[k]
            t1, a1, b1 = sl[j]
            if None in (a0, b0, a1, b1) or a0 == a1 or b0 == b1:
                continue
            if t1 - ends[k] > CONNECT:
                continue
            if j == k + 2:
                tm, am, bm = sl[k + 1]
                if None in (am, bm) or weight(tm) >= min(weight(t0), weight(t1)):
                    continue
            i0, i1 = abs(a0 - b0) % 12, abs(a1 - b1) % 12
            if i0 == i1 and i0 in (0, 7):
                how = "через акцент" if j == k + 2 else ("встречные" if (a1 - a0) * (b1 - b0) < 0 else "параллельные")
                out.append((t0, t1, "октавы/унисоны" if i0 == 0 else "квинты", how))
    return out


def tendency_errors(tl, line):
    """Вводные тона и септимы одного голоса на сменах аккорда (то же правило, что в проверке (г))."""
    errs = []
    for ca, cb in zip(tl.chords, tl.chords[1:]):
        if (ca.root, ca.quality) == (cb.root, cb.quality):
            continue
        inside = [i for i, (s, d, x) in enumerate(line) if s < cb.start - EPS and s + d > ca.start + EPS]
        if not inside:
            continue
        i = inside[-1]
        s, d, x = line[i][:3]
        if cb.start - (s + d) > CONNECT:
            continue
        nxt = line[i + 1] if i + 1 < len(line) and line[i + 1][0] - (s + d) <= CONNECT else None
        if ca.leading is not None and x % 12 == ca.leading and cb.has(ca.target):
            if nxt is None or nxt[2] - x != 1:
                errs.append((cb.start, "вводный"))
        if ca.seventh is not None and x % 12 == ca.seventh:
            if nxt is None or not (1 <= x - nxt[2] <= 2 and cb.has(nxt[2]) and nxt[0] < cb.end):
                errs.append((cb.start, "септима"))
    return errs
