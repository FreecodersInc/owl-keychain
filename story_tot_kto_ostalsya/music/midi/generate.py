#!/usr/bin/env python3
"""Черновики MIDI сюиты «Тот, кто остался».

Генератор без зависимостей: пишет шесть частей и всю сюиту подряд в папку рядом с собой.
Высоты, ритмы и соединения взяты из файлов 01, 02, 06 и 07 (темы A, B, C, R(A), T(R(A)),
соединения К1, К2a, К3, К4). Темп 60, размер 4/4, время в четвертях.
Черновик по разбору Леонида: семейства производных фраз из каждого зерна (файл 08),
кульминация пятой части на появлении Сирени, CC11 Expression поверх velocity плавными
дугами на каждую фразу, артикуляция (акцент начала, легато внутри фразы, деташе в фигурации).
Два слоя. Музыкальная модель (part1..part6, build_movement_model) хранит всю музыкальную логику:
каждый голос, фразу, контрголос, аккомпанемент, бас, канон. Оркестровка (ORCHESTRATION_FULL и
ORCHESTRATION_DRAFT_PIANO) только отображает логические голоса модели в (канал, программа GM, имя
дорожки) и ничего не отбрасывает, не глушит и не переносит между голосами. Каждый голос модели
живёт на своём канале MIDI (0..8 и 10..15, канал 9 ударные не занят; таблица SEATING одна на все
оркестрованные файлы), поэтому одинаковые высоты
разных голосов не сталкиваются. Внутри голоса санитайзер не допускает двух одновременных нот
одной высоты (предыдущая обрезается перед следующей), в конце записи стоит жёсткая проверка.
Запуск: python3 generate.py (черновик, все голоса программой 0 GM; кроме 0_sborka_dlya_orkestrovki.mid,
она всегда в полной оркестровке: программы GM, посадка оркестра CC10, балансы CC7 и CC91 из таблицы
SEATING), python3 generate.py --full (все файлы в той же оркестровке, пишет в подпапку full/), камерная версия
0_kamernyi_ansambl.mid пишется тем же запуском по таблице CHAMBER_SEATING,
таблицы семейств: python3 generate.py --families
"""
import math
import sys
import struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harmony as H  # noqa: E402

HERE = Path(__file__).resolve().parent
TPQ = 480
NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def p(name):
    """Научная нотация в номер MIDI: C4 = 60, A4 = 69."""
    letter, rest = name[0], name[1:]
    acc = 0
    while rest and rest[0] in "#b":
        acc += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    return 12 * (int(rest) + 1) + NAMES[letter] + acc


def ps(text):
    return [p(x) for x in text.split()]


# Оркестровка: единая таблица посадки оркестра (единственный источник правды для всех оркестрованных
# файлов и для verify_music.py). Строка: логический голос модели -> (группа, подпись дорожки, канал MIDI,
# программа GM, CC10 панорама, CC7 громкость группы, CC91 реверберация зала). Порядок строк = порядок
# дорожек в партитуре: дерево, медь, ударные и клавишные, электроника, струнные. Канал 9 (ударные) не
# используется, у каждого голоса свой канал. Оркестровка только отображает, музыкальной логики в ней нет.
# Посадка как на сцене консерватории: первые скрипки слева, вторые левее центра, альты правее центра,
# виолончели справа, контрабасы справа сзади; дерево по центру, челеста и фортепиано слева от центра,
# колокольчик сзади по центру; фазы электроники разведены по краям, чтобы слышалось их расхождение.
# Реверберация глубже у задних рядов: передние струнные и клавишные 36-46, дерево 56, контрабасы 64,
# колокольчик 80, электроника 70-96. Меди в модели нет (ни одного голоса), группа в таблице пуста.
GROUPS = ("Дерево", "Медь", "Ударные и клавишные", "Электроника", "Струнные")
SEATING = (
    # голос, группа,               подпись,                          канал, GM, pan, vol, rev
    ("cl",    "Дерево",              "Кларнет in A: Вопрос C",         6,  71,  64,  92,  56),
    ("bell",  "Ударные и клавишные", "Колокольчик",                    8,  14,  72,  70,  80),
    ("cel",   "Ударные и клавишные", "Челеста: R(A)",                  7,   8,  30,  78,  44),
    ("pf",    "Ударные и клавишные", "Фортепиано",                     1,   0,  52,  96,  36),
    ("pfR",   "Ударные и клавишные", "Фортепиано: R(A)",               2,   0,  52,  90,  36),
    ("hum",   "Электроника",         "Электроника: синусовый гул",    11,  89,  64,  68,  96),
    ("glass", "Электроника",         "Электроника: стеклянный пэд",   12,  92,  44,  66,  88),
    ("echo",  "Электроника",         "Электроника: эхо T(R(A))",      13,  98,  84,  66,  92),
    ("ph1",   "Электроника",         "Электроника: фаза 1",           14,  98,  12,  72,  70),
    ("ph2",   "Электроника",         "Электроника: фаза 2",           15,  98, 116,  72,  70),
    ("vn1",   "Струнные",            "Скрипка I",                      4,  40,  16, 102,  40),
    ("vn2",   "Струнные",            "Скрипка II",                     5,  40,  42,  98,  42),
    ("va",    "Струнные",            "Альт: Память B",                 3,  41,  86, 100,  44),
    ("vc",    "Струнные",            "Виолончель: Личность A",         0,  42, 104, 106,  46),
    ("cb",    "Струнные",            "Бас",                           10,  43, 120,  96,  64),
)


def seat_name(group, label):
    """Имя дорожки в оркестровке: группа и инструмент (у электроники группа уже в подписи)."""
    return label if label.startswith(group) else f"{group} · {label}"


# Оркестровка: логический голос -> (канал, программа GM, имя дорожки, CC10, CC7, CC91). Дорожки в порядке
# партитуры; четыре последних числа пишутся в начале каждой дорожки вместе с программой.
ORCHESTRATION_FULL = {v: (ch, prog, seat_name(grp, label), pan, vol, rev)
                      for v, grp, label, ch, prog, pan, vol, rev in SEATING}
SEAT_GROUP = {v: grp for v, grp, *_r in SEATING}
# Черновой скелет: те же голоса на тех же каналах (порядок дорожек по каналам), у всех программа 0 GM
# (рояль), подписи без групп, без панорамы, громкости и реверберации
ORCHESTRATION_DRAFT_PIANO = {v: (ch, 0, label) for v, _g, label, ch, _p, _pan, _vol, _rev
                             in sorted(SEATING, key=lambda r: r[3])}
MODEL_VOICES = tuple(ORCHESTRATION_DRAFT_PIANO)
assert len({c for c, *_r in ORCHESTRATION_FULL.values()}) == len(ORCHESTRATION_FULL)
assert all(0 <= c <= 15 and c != 9 for c, *_r in ORCHESTRATION_FULL.values())
assert all(r[1] in GROUPS for r in SEATING) and [GROUPS.index(r[1]) for r in SEATING] == sorted(GROUPS.index(r[1]) for r in SEATING)
assert all(0 <= x <= 127 for r in SEATING for x in r[5:])

# Камерная версия (сообщение Леонида 7397): необарочный камерный ансамбль внутри электроакустического
# пространства. Струнный квартет, кларнет in A, рояль, челеста и электроника. Вторая таблица посадки той же
# формы, что SEATING, и те же ноты сборки для оркестровки: ни одного голоса модели не отброшено, у каждого
# голоса свой канал. Голоса, которых в составе нет, отданы составу: бас (контрабас в оркестре) становится
# левой рукой рояля, continuo по-барочному, колокольчик уходит в электронику как сэмпл колокола. Посадка
# узкая и близкая, как у камерного ансамбля на сцене малого зала: акустика в середине панорамы (от 36 до 92)
# и почти сухая (реверберация 28-40), а электроника вокруг неё по всей ширине (от 0 до 127) и глубоко в
# пространстве (реверберация 100-120), тише акустики, чтобы ансамбль звучал внутри неё, а не под ней.
CHAMBER_GROUPS = ("Кларнет", "Клавишные", "Электроника", "Струнный квартет")
CHAMBER_SEATING = (
    # голос, группа,            подпись,                                  канал, GM, pan, vol, rev
    ("cl",    "Кларнет",          "Кларнет in A: Вопрос C",                  6,  71,  70,  94,  34),
    ("pf",    "Клавишные",        "Рояль",                                   1,   0,  58,  92,  30),
    ("pfR",   "Клавишные",        "Рояль: R(A)",                             2,   0,  58,  86,  30),
    ("cb",    "Клавишные",        "Рояль: бас continuo",                    10,   0,  58,  88,  30),
    ("cel",   "Клавишные",        "Челеста: R(A)",                           7,   8,  46,  76,  40),
    ("bell",  "Электроника",      "Электроника: колокол (сэмпл)",            8,  14,  64,  62, 118),
    ("hum",   "Электроника",      "Электроника: синусовый гул",             11,  89,  64,  64, 110),
    ("glass", "Электроника",      "Электроника: стеклянный пэд",            12,  92,  24,  62, 112),
    ("echo",  "Электроника",      "Электроника: эхо T(R(A))",               13,  98, 104,  62, 120),
    ("ph1",   "Электроника",      "Электроника: фаза 1",                    14,  98,   0,  68, 100),
    ("ph2",   "Электроника",      "Электроника: фаза 2",                    15,  98, 127,  68, 100),
    ("vn1",   "Струнный квартет", "Скрипка I",                               4,  40,  36, 100,  28),
    ("vn2",   "Струнный квартет", "Скрипка II",                              5,  40,  50,  96,  28),
    ("va",    "Струнный квартет", "Альт: Память B",                          3,  41,  78,  98,  30),
    ("vc",    "Струнный квартет", "Виолончель: Личность A",                  0,  42,  92, 104,  32),
)
CHAMBER_FILE = "0_kamernyi_ansambl.mid"
ORCHESTRATION_CHAMBER = {v: (ch, prog, seat_name(grp, label), pan, vol, rev)
                         for v, grp, label, ch, prog, pan, vol, rev in CHAMBER_SEATING}
CHAMBER_GROUP = {v: grp for v, grp, *_r in CHAMBER_SEATING}
assert set(ORCHESTRATION_CHAMBER) == set(ORCHESTRATION_FULL)
assert all(ORCHESTRATION_CHAMBER[v][0] == ORCHESTRATION_FULL[v][0] for v in ORCHESTRATION_FULL)
assert [CHAMBER_GROUPS.index(r[1]) for r in CHAMBER_SEATING] == sorted(CHAMBER_GROUPS.index(r[1]) for r in CHAMBER_SEATING)
assert all(0 <= x <= 127 for r in CHAMBER_SEATING for x in r[5:])

MAJOR = [0, 2, 4, 5, 7, 9, 11]
TONIC = {"Bb": 10, "F": 5, "C": 0, "G": 7, "D": 2, "A": 9}
KEY_SF = {"Bb": -2, "F": -1, "C": 0, "G": 1, "D": 2, "A": 3}  # ключевых знаков в тональности части


def deg(x, tonic):
    """Высота в диатоническую ступень (сквозной счёт, 0 это тоника)."""
    o, r = divmod(x - tonic, 12)
    i = max(j for j, v in enumerate(MAJOR) if v <= r)
    return o * 7 + i


def undeg(d, tonic):
    o, i = divmod(d, 7)
    return tonic + 12 * o + MAJOR[i]


def nearest(d, idx, exclude_same=True):
    best = None
    for c in range(d - 7, d + 8):
        if c % 7 == idx and not (exclude_same and c == d):
            if best is None or abs(c - d) < abs(best - d):
                best = c
    return best


# Кривые CC11 на фразу: (начало, вершина, место вершины 0..1, конец)
CURVES = {
    "arch": (66, 112, 0.62, 60),
    "rise": (62, 108, 0.75, 92),
    "tense": (70, 118, 0.9, 110),
    "resolve": (80, 104, 0.35, 52),
    "fade": (72, 96, 0.3, 40),
    "auto": (58, 100, 0.55, 64),
}


def family(seed, rhy, key, up=False):
    """Шесть производных фраз одного зерна: (имя, высоты, ритм, кривая)."""
    t = TONIC[key]
    d = [deg(x, t) for x in seed]
    n = len(seed)
    k = (n + 1) // 2
    out = {}
    out["начало"] = (seed[:k], rhy[:k - 1] + [max(2, rhy[k - 1])], "rise")
    tail = [undeg(x - 1, t) for x in d[k - 1:]]
    out["продолжение"] = (tail, rhy[k - 1:], "arch")
    seq, srh = [], []
    for st in ((0, 1, 2) if up else (0, -1, -2)):
        seq += [undeg(x + st, t) for x in d[:3]]
        srh += rhy[:3]
    srh[-1] = 2
    out["секвенция"] = (seq, srh, "rise" if up else "arch")
    lt = nearest(d[2], 6)
    out["напряжённое окончание"] = ([undeg(x, t) for x in d[:3]] + [undeg(lt, t)], rhy[:3] + [4], "tense")
    tn = max(c for c in range(d[2] - 7, d[2] + 1) if c % 7 == 0)
    if tn == d[2]:
        tn -= 7
    path = list(range(d[2] - 1, tn - 1, -1))
    if len(path) > 4:
        path = path[-4:]
    out["разрешающее окончание"] = ([undeg(x, t) for x in d[:3] + path], rhy[:3] + [1] * (len(path) - 1) + [4], "resolve")
    f4 = nearest(d[2], 3)
    out["незавершённая фраза"] = ([undeg(x, t) for x in d[:3]] + [undeg(f4, t)], rhy[:3] + [2], "fade")
    return out


NN = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def nn(x, key):
    names = NN[:]
    if key in ("G", "D", "A"):
        names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    return f"{names[x % 12]}{x // 12 - 1}"


class Part:
    """Музыкальная модель части. Первый слой: harmony (гармоническая функция времени H(t), harmony.py).
    Все голоса пишутся поверх него: мелодии ставятся на H(t) (ритм производных выводится из H(t), fit),
    аккомпанемент и бас выводятся из H(t) (accompany -> harmony.realize). Нота: (старт, длит., высота,
    velocity, голос). Голос (line) это логическая линия для проверки голосоведения."""

    def __init__(self, title, key, harmony, tail=2.0):
        self.title = title
        self.key = key
        self.harmony = harmony
        self.tail = tail
        self.ev = {k: [] for k in MODEL_VOICES}
        self.cc = {k: [] for k in MODEL_VOICES}
        self.length = 0.0
        self.roles = {}
        self.groups = {}
        self.phrases = []

    def n(self, track, start, dur, pitch, vel=64, line=None, role="line"):
        pitches = pitch if isinstance(pitch, (list, tuple)) else [pitch]
        for i, x in enumerate(pitches):
            lid = line if len(pitches) == 1 else f"{line or track}.{i}"
            lid = lid or track
            self.ev[track].append((start, dur, x, vel, lid))
            self.roles.setdefault(lid, role)
        self.length = max(self.length, start + dur)

    def line(self, track, start, pitches, durs, vel=64, curve="arch", line=None, name="", kind="тема"):
        """Фраза: акцент на начале, легато внутри, спад к концу, дуга CC11 на всю фразу."""
        lid = line or track
        t = start
        last = len(pitches) - 1
        for i, (x, d) in enumerate(zip(pitches, durs)):
            v = vel + 8 if i == 0 else (vel + 4 if curve == "tense" else vel - 8) if i == last else vel
            leg = 0.04 if i < last and pitches[i + 1] != x else 0.0
            self.n(track, t, d + leg, x, max(1, min(127, v)), line=lid, role="melody")
            t += d
        self.cc[track].append((start, t, curve))
        self.phrases.append({"track": track, "line": lid, "start": start, "end": t, "name": name or kind,
                             "kind": kind, "pitches": list(pitches), "durs": list(durs)})
        return t

    def context(self, lid, start):
        prev = [(s, d, x) for tr in self.ev.values() for s, d, x, _v, l in tr if l == lid and s < start - 1e-6]
        if not prev:
            return None
        s, d, x = max(prev)
        return (s, d, x) if start - (s + d) <= H.CONNECT else None

    def fit(self, track, start, pitches, base, total, vel=64, curve="arch", line=None, name="", kind="тема",
            against=None):
        """Высоты темы нота в ноту, ритм выводится из H(t): ближайший к базовому ритм, при котором каждый
        звук аккордовый или правильно обращённый неаккордовый (harmony.fit_rhythm)."""
        lid = line or track
        ag = [[(s, s + d, x) for s, d, x in v] for k, v in lines_of(self).items() if against in (k, "*")] \
            if against else []
        rs = H.fit_rhythm(self.harmony, pitches, start, total, base, prev=self.context(lid, start), against=ag)
        return self.line(track, start, pitches, rs, vel, curve, lid, name, kind)

    def fam(self, track, start, seed, rhy, name, vel=60, shift=0, up=False, total=None, line=None):
        """Производная фраза из семейства зерна (файл 08), shift в октавах; ритм от H(t), если дан total."""
        xs, rs, curve = family(seed, rhy, self.key, up)[name]
        xs = [x + 12 * shift for x in xs]
        lid = line or track
        if total:
            ag = [[(s, s + d, x) for s, d, x in v] for v in lines_of(self, {lid}).values()]
            rs = H.fit_rhythm(self.harmony, xs, start, total, rs, prev=self.context(lid, start), against=ag)
        return self.line(track, start, xs, rs, vel, curve, lid, name=name, kind="производная")

    def finish(self):
        self.length = self.harmony.end + self.tail
        return self


def lines_of(pt, exclude=()):
    out = {}
    for tr in pt.ev.values():
        for s, d, x, _v, lid in tr:
            if lid not in exclude:
                out.setdefault(lid, []).append((s, d, x))
    return {k: sorted(v) for k, v in out.items()}


def pat_block(ch, nv, dur=None):
    return [(i, 0.0, (dur or ch.dur) - 0.05, 0) for i in range(nv)]


def pat_arp(ch, nv):
    """Устойчивое дыхание: фигура восьмыми по голосам расположения, в чётных тактах выдох аккордом."""
    ev = []
    t = ch.start
    fig = list(range(nv)) + list(range(nv - 2, 0, -1))
    while t < ch.end - 1e-6:
        span = min(4.0 - (t % 4.0), ch.end - t)
        o = t - ch.start
        if span >= 4.0 - 1e-6 and int(t // 4) % 2 == 1:
            for i in range(nv):
                ev.append((i, o + i * 0.5, 0.42, 6 if i == 0 else 0))
            for i in range(nv):
                ev.append((i, o + 2.0, 1.95, -8))
        else:
            k = 0
            while k * 0.5 < span - 1e-6:
                ev.append((fig[k % len(fig)], o + k * 0.5, 0.42, 6 if k % 4 == 0 else 0))
                k += 1
        t += span
    return ev


def pat_eighths(ch, nv):
    """Регулярность: бас держит аккорд, верхние голоса ровными восьмыми."""
    ev = [(0, 0.0, ch.dur - 0.05, 0)]
    for i in range(1, nv):
        for k in range(int(round(ch.dur * 2))):
            ev.append((i, k * 0.5, 0.5, -4 * (i - 1)))
    return ev


def accompany(pt, chords, group, voices, ranges, pattern, vel=50, fixed=None, with_bass=True, start=None,
              pac_top=False):
    """Аккомпанемент выводится из H(t): расположения ищет harmony.realize против уже написанных голосов."""
    lids = {lid for _t, lid in voices}
    ext = list(lines_of(pt, lids).values())
    first = {}
    for i, o, _d, _v in pattern(chords[min(1, len(chords) - 1)], len(voices)):
        first.setdefault(i, o)
    offs = [first.get(i, 0.0) for i in range(len(voices))]
    vs = H.realize(chords, ranges, offs, ext, start=start, fixed=fixed, with_bass=with_bass, pac_top=pac_top)
    for ch, v in zip(chords, vs):
        for i, o, d, dv in pattern(ch, len(voices)):
            tr, lid = voices[i]
            role = "bass" if (i == 0 and with_bass) else "accomp"
            pt.n(tr, ch.start + o, d, v[i], max(1, min(127, vel + dv)), line=lid, role=role)
            pt.groups[lid] = (group, i)
    return vs


def bar(n):
    """Начало такта n (от 1) в четвертях."""
    return (n - 1) * 4.0


def vlq(v):
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    return bytes(reversed(out))


def meta(t, data):
    return b"\xff" + bytes([t]) + vlq(len(data)) + data


def track_chunk(events):
    events.sort(key=lambda e: (e[0], e[1]))
    out, last = b"", 0
    for tick, _order, data in events:
        out += vlq(tick - last) + data
        last = tick
    out += vlq(0) + meta(0x2F, b"")
    return b"MTrk" + struct.pack(">I", len(out)) + out


CC_BASE = 96  # CC11 вне фраз
CC_RATE = 8  # событий CC11 на долю


def arc_value(cv, x):
    lo, hi, at, end = CURVES[cv]
    if x < at:
        return lo + (hi - lo) * math.sin(math.pi / 2 * x / at)
    return hi - (hi - end) * (1 - math.cos(math.pi / 2 * (x - at) / (1 - at)))


def cc11_events(arcs):
    """CC11 одного голоса: дуга на каждую фразу, стыки и паузы сглажены (без скачков на сотню).
    Следующая дуга вырастает из конечного значения предыдущей (или из базы 96 после паузы)."""
    evs = {}
    prev_end, prev_val = None, CC_BASE
    evs[0] = CC_BASE
    for s0, s1, cv in sorted(arcs):
        if prev_end is not None and s0 < prev_end:  # дуги внахлёст: новая вытесняет хвост старой
            evs = {t: v for t, v in evs.items() if t <= int(round(s0 * TPQ))}
            prev_val = evs[max(evs)]
        elif prev_end is not None and s0 - prev_end > 1.0:  # пауза: плавный возврат к базе
            for j in range(1, CC_RATE + 1):
                evs[int(round((prev_end + j / CC_RATE) * TPQ))] = int(round(prev_val + (CC_BASE - prev_val) * j / CC_RATE))
            prev_val = CC_BASE
        elif prev_end is None:
            prev_val = CC_BASE
        win = min(1.0, 0.5 * (s1 - s0))
        steps = max(CC_RATE, int((s1 - s0) * CC_RATE))
        for j in range(steps + 1):
            x = j / steps
            t = s0 + x * (s1 - s0)
            val = arc_value(cv, x)
            if t - s0 < win:
                w = (t - s0) / win
                w = w * w * (3 - 2 * w)
                val = prev_val * (1 - w) + val * w
            evs[int(round(t * TPQ))] = max(0, min(127, int(round(val))))
        prev_end, prev_val = s1, evs[max(evs)]
    if prev_end is not None:
        for j in range(1, CC_RATE + 1):
            evs[int(round((prev_end + j / CC_RATE) * TPQ))] = int(round(prev_val + (CC_BASE - prev_val) * j / CC_RATE))
    return sorted(evs.items())


GAP = 0.02  # доли: зазор между обрезанной нотой и следующей той же высоты
MIN_DUR = 0.03


def sanitize_model(pt):
    """Внутри дорожки нет двух одновременных нот одной высоты: предыдущая нота обрезается перед следующей.
    Ноты не пропадают, кроме полных дублей (старт и высота совпали). Голос ноты сохраняется."""
    for k, notes in pt.ev.items():
        by = {}
        for s0, d0, x, v, lid in notes:
            by.setdefault(x, []).append([s0, d0, v, lid])
        out = []
        for x, lst in by.items():
            lst.sort(key=lambda e: (e[0], e[1]))
            merged = []
            for s0, d0, v, lid in lst:
                if merged and abs(merged[-1][0] - s0) < 1e-6:
                    merged[-1][1] = max(merged[-1][1], d0)
                    merged[-1][2] = max(merged[-1][2], v)
                else:
                    merged.append([s0, d0, v, lid])
            for a, b in zip(merged, merged[1:]):
                if a[0] + a[1] > b[0] - GAP:
                    if b[0] - a[0] - GAP < MIN_DUR:
                        raise ValueError(f"{pt.title}: {k} {x}: ноты одной высоты ближе {GAP + MIN_DUR} доли")
                    a[1] = b[0] - a[0] - GAP
            out += [(s0, d0, x, v, lid) for s0, d0, v, lid in merged]
        pt.ev[k] = sorted(out)


def assert_no_overlap(tracks_events, label):
    """Жёсткая проверка: на канале нет двух note_on одной высоты без note_off между ними."""
    for ch, evs in tracks_events.items():
        active = {}
        for tick, order, data in sorted(evs, key=lambda e: (e[0], e[1])):
            if data[0] & 0xF0 == 0x90 and data[2] > 0:
                key = data[1]
                if active.get(key):
                    raise AssertionError(f"{label}: канал {ch}, высота {key}, такт тиков {tick}: повторный note_on")
                active[key] = 1
            elif data[0] & 0xF0 == 0x80:
                active[data[1]] = 0


def write_midi(path, parts, orch, gap=2.0, keys=False, chords=False, pivots=False):
    tracks = []
    head = [(0, 0, meta(0x03, "Тот, кто остался".encode("utf-8"))),
            (0, 0, meta(0x51, struct.pack(">I", 1000000)[1:])),
            (0, 0, meta(0x58, bytes([4, 2, 24, 8])))]
    off = 0.0
    for pt in parts:
        tick = int(round(off * TPQ))
        head.append((tick, 1, meta(0x06, pt.title.encode("utf-8"))))
        if keys:  # ключевые знаки, темп и размер каждой части на её начале (сборки без пауз)
            head.append((tick, 0, meta(0x59, struct.pack(">bB", KEY_SF[pt.key], 0))))
            head.append((tick, 0, meta(0x51, struct.pack(">I", 1000000)[1:])))
            head.append((tick, 0, meta(0x58, bytes([4, 2, 24, 8]))))
        if pivots and parts.index(pt) > 0:  # стык через удержание тоники
            head.append((tick, 1, meta(0x06, pivot_label(parts[parts.index(pt) - 1], pt).encode("utf-8"))))
        if chords:  # аккорды H(t) маркерами
            for c in pt.harmony.chords:
                head.append((int(round((off + c.start) * TPQ)), 2,
                             meta(0x06, f"{c.symbol} {c.label}".encode("utf-8"))))
        off += pt.length + gap
    tracks.append(track_chunk(head))
    for pt in parts:
        sanitize_model(pt)
        # дорожки без фразовых кривых (аккомпанемент, бас) получают дугу CC11 на каждые до 8 долей
        for k, notes in pt.ev.items():
            spans = sorted(pt.cc[k])
            for s0, d0, _x, _v, *_r in sorted(notes):
                if any(a - 1e-6 <= s0 < b for a, b, _c in spans):
                    continue
                last = [e for e in pt.cc[k] if e[2] == "auto"]
                if last and s0 < last[-1][1] and s0 - last[-1][0] < 8.0:
                    pt.cc[k][pt.cc[k].index(last[-1])] = (last[-1][0], max(last[-1][1], s0 + d0), "auto")
                else:
                    pt.cc[k].append((s0, s0 + d0, "auto"))
                spans = sorted(pt.cc[k])
    used = [k for k in orch if any(pt.ev.get(k) for pt in parts)]
    note_events = {}
    for k in used:
        ch, prog, name, *mix = orch[k]
        ev = [(0, 0, meta(0x03, name.encode("utf-8"))), (0, 1, bytes([0xC0 | ch, prog]))]
        if mix:  # оркестровка: CC10 панорама, CC7 громкость группы, CC91 реверберация зала
            pan, vol, rev = mix
            ev += [(0, 1, bytes([0xB0 | ch, 10, pan])), (0, 1, bytes([0xB0 | ch, 7, vol])),
                   (0, 1, bytes([0xB0 | ch, 91, rev]))]
        ev.append((0, 1, bytes([0xB0 | ch, 11, 96])))
        n_model = 0
        arcs, off = [], 0.0
        for pt in parts:
            arcs += [(off + s0, off + s1, cv) for s0, s1, cv in pt.cc[k]]
            for s, d, x, v, *_r in pt.ev[k]:
                a = int(round((off + s) * TPQ))
                b = int(round((off + s + d) * TPQ)) - 4
                ev.append((a, 3, bytes([0x90 | ch, x, v])))
                ev.append((b, 2, bytes([0x80 | ch, x, 0])))
                n_model += 1
            off += pt.length + gap
        for tick, val in cc11_events(arcs):
            ev.append((tick, 1, bytes([0xB0 | ch, 11, val])))
        n_out = sum(1 for e in ev if e[2][0] & 0xF0 == 0x90)
        assert n_out == n_model, f"{path.name}: голос {k}: в модели {n_model} нот, в MIDI {n_out}"
        note_events[ch] = ev
        tracks.append(track_chunk(ev))
    assert_no_overlap(note_events, path.name)
    data = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), TPQ) + b"".join(tracks)
    path.write_bytes(data)


# Темы в базовом ритме (4/4): четыре четверти, целая на центре, четыре четверти
A_RHY = [1, 1, 1, 1, 4, 1, 1, 1, 1]
B_RHY = [1, 3, 1, 1, 2, 4]
C_RHY = [1, 1, 1, 1, 4]
# Зёрна в первой части (Bb), от них семейства во всех частях транспонируются диатонически
SEED_A = ps("D5 Bb4 C5 Eb5 D5 C5 Eb5 D5 F5")
SEED_B = ps("Bb4 G5 F5 D5 C5 Bb4")
SEED_C = ps("D5 Eb5 D5 Bb4 C5")


def tr(seed, key):
    """Зерно из Bb в ту же ступень другой тональности, ближайший регистр."""
    sh = (TONIC[key] - TONIC["Bb"]) % 12
    if sh > 6:
        sh -= 12
    return [x + sh for x in seed]




def pp(*names):
    return [p(x) for x in names]


PF4 = [(29, 50), (41, 62), (46, 65), (50, 69)]


def span(tl, a, b):
    """Аккорды H(t) со стартом в [a, b)."""
    return [c for c in tl.chords if a - 1e-6 <= c.start < b - 1e-6]


def pf_voices(n=4, track="pf"):
    return [(track, f"{track}.{i}") for i in range(n)]


# Гармонический план первой части по Леониду (сообщение 7347): буквенное обозначение, ступень, доли.
# Период 1 (такты 1-16): экспозиция ровно по плану Леонида, PAC на границе периодов.
P1_ROWS = [("Bb", "I", 12), ("Gm", "vi", 4), ("Cm", "ii", 4), ("F7", "V7", 4, {"cadence": "HC"}),
           ("Bb/D", "I6", 4), ("Eb", "IV", 4),
           ("Am7b5", "viiø7", 4, {"function": "S/vi", "label": "viiø7"}),
           ("D7", "V7/vi", 4, {"cadence": "HC/vi", "label": "V/vi"}),
           ("Gm", "vi", 4), ("Cm7", "ii7", 4), ("F7", "V7", 4), ("Bb", "I", 12, {"cadence": "PAC"})]
# Период 2 (такты 17-32, сообщение 7365): тот же план Леонида, вариация первого периода.
# Тоника сразу без вступления колокольчика (4 доли вместо 12), кульминация на vi (8 долей) и
# развёрнутая доминанта V7 (8 долей) перед заключительной полной совершенной каденцией.
P1_PERIOD2_ROWS = [("Bb", "I", 4), ("Gm", "vi", 4), ("Cm", "ii", 4), ("F7", "V7", 4, {"cadence": "HC"}),
                   ("Bb/D", "I6", 4), ("Eb", "IV", 4),
                   ("Am7b5", "viiø7", 4, {"function": "S/vi", "label": "viiø7"}),
                   ("D7", "V7/vi", 4, {"cadence": "HC/vi", "label": "V/vi"}),
                   ("Gm", "vi", 8), ("Cm7", "ii7", 4), ("F7", "V7", 8), ("Bb", "I", 12, {"cadence": "PAC"})]
P1_PERIOD = 64.0  # доля начала второго периода (такт 17)


def pat_flow(ch, nv, step=0.5):
    """Вариация фигурации: непрерывная волна по голосам расположения (восьмые, в кульминации шестнадцатые)."""
    ev = []
    fig = list(range(nv)) + list(range(nv - 2, 0, -1))
    k = 0
    while k * step < ch.dur - 1e-6:
        acc = 6 if abs((ch.start + k * step) % 2.0) < 1e-6 else 0
        ev.append((fig[k % len(fig)], k * step, step * 0.84, acc))
        k += 1
    return ev


def part1():
    tl = H.plan("Bb", P1_ROWS + P1_PERIOD2_ROWS)
    pt = Part("1. Девять вечера (Bb)", "Bb", tl)
    # ---------------- период 1 (такты 1-16): экспозиция
    # девять ударов колокольчика ровно в пульс на тонике (I держится 12 долей)
    for k in range(9):
        pt.n("bell", float(k), 1, p("Bb5"), 70, line="bell", role="bell")
    # Память B у альта входит затактом в vi, секста Bb4 – G5 держится через vi – ii, F5 на V7, спуск в I6 и IV
    pt.fit("va", 11, SEED_B, [1.5, 7.5, 4, 2, 2, 4], 21, 72, name="Память B")
    # Вопрос C у кларнета под сикстой Памяти, остановка на C5 над V7 (полукаденция)
    pt.fit("cl", 12, SEED_C, [1, 1, 1, 1, 8], 12, 66, "tense", name="Вопрос C")
    # конец Личности (C Eb D F) у виолончели: септима Eb разрешается в D на I6
    pt.fit("vc", 20, [x - 12 for x in SEED_A[5:]], A_RHY[5:], 8, 66, name="Личность A: конец темы")
    # Память продолжается над viiø7 и уходит в квинту V/vi, Вопрос отвечает напряжённым окончанием на V/vi
    pt.fam("va", 32, SEED_B, B_RHY, "продолжение", 58, total=8)
    pt.fam("cl", 36, SEED_C, [1, 1, 1, 1, 4], "напряжённое окончание", 60, total=4)
    # Личность началом в увеличении: Eb держится как септима V7 и разрешается в центр D на тонике
    pt.fam("vc", 40, SEED_A, [2, 2, 2, 6, 8, 2, 2, 2, 2], "начало", 70, shift=-1, total=20)
    # Память ещё раз над Личностью: в каденции V7 – I верхний голос сходит на тонику
    pt.fit("va", 40, SEED_B, [2, 6, 4, 1, 1, 8], 22, 74, name="Память B (каденция)")
    # ---------------- период 2 (такты 17-32): вариация первого
    P = P1_PERIOD
    # Память B октавой выше у скрипки, орнаментирована проходящими (диминуция): Bb C D | G | F Eb D C | A,
    # вводный A5 на V7 разрешается в Bb5 на I6, продолжение поднимает регистр: Bb D F | Eb G | Eb C | A на V/vi
    pt.fit("vn1", P - 1, ps("Bb5 C6 D6 G6 F6 Eb6 D6 C6 A5 Bb5 D6 F6 Eb6 G6 Eb6 C7 A6"),
           [1, 1, 2, 4, 1, 1, 1, 1, 4, 1, 1, 2, 2, 2, 2, 2, 4], 33, 70,
           "rise", name="Память B, вариация и подъём", against="*")
    # Вопрос C секвенцией вверх по звеньям vi – ii – V7 под Памятью (развитие, а не повтор)
    pt.fam("cl", P + 4, SEED_C, [1, 1, 2], "секвенция", 62, up=True, total=12)
    # как в первом периоде: Память продолжением над viiø7, Вопрос напряжённым окончанием на V/vi
    pt.fam("va", P + 24, [x - 12 for x in SEED_B], B_RHY, "продолжение", 60, total=8)
    pt.fam("cl", P + 28, SEED_C, [1, 1, 1, 1, 4], "напряжённое окончание", 62, total=4)
    # КУЛЬМИНАЦИЯ на vi: вершина Bb6, спуск через ii7 (септима Bb5 сходит в A5) и развёрнутую V7
    # (септиму Eb держит виолончель), верхний голос приходит на Bb5
    pt.fit("vn1", P + 32, ps("G6 Bb6 A6 G6 D6 Eb6 Bb5 A5 C6 F6 C6 D6 C6 Bb5"),
           [2, 3, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 1, 5],
           28, 84, "tense", name="Память B: кульминация и спуск", kind="производная", against="*")
    # Личность A у виолончели впервые целиком: септима Eb на V7 разрешается в D на тонике
    pt.fit("vc", P + 32, [x - 12 for x in SEED_A], [4, 4, 1, 1, 1, 3, 6, 2, 6], 28, 72,
           name="Личность A целиком", against="*")
    # девять ударов колокольчика возвращаются над заключительной тоникой: девять вечера
    for k in range(9):
        pt.n("bell", P + 53.0 + k, 1, p("Bb5"), 58, line="bell", role="bell")

    def pat(ch, nv):
        if ch is tl.chords[-1]:
            return pat_block(ch, nv, 10.0)
        if ch.start < P - 1e-6:
            return pat_block(ch, nv, 10.0) if ch is tl.chords[11] else pat_arp(ch, nv)
        return pat_flow(ch, nv, 0.25 if ch.start >= P + 32 - 1e-6 else 0.5)
    accompany(pt, tl.chords, "pf", pf_voices(), PF4, pat, 52, pac_top=True)
    return pt.finish()


P2_ROWS = [("Bb", "IV", 4),
           ("F", "I", 4), ("Gm/Bb", "ii6", 4), ("C", "V", 4), ("F", "I", 4, {"cadence": "AC"}),
           ("F", "I", 4), ("Gm/Bb", "ii6", 2), ("C", "V", 2), ("F", "I", 2), ("Gm/Bb", "ii6", 2), ("C", "V", 2),
           ("F", "I", 2, {"cadence": "AC"}),
           ("Dm/F", "vi6", 2), ("C", "V", 2), ("Am", "iii", 2), ("F", "I", 2), ("Gm", "ii", 2), ("C", "V", 2), ("F", "I", 2),
           ("Gm/Bb", "ii6", 2), ("C7", "V7", 8, {"fermata": True}), ("F", "I", 4), ("Gm/Bb", "ii6", 2),
           ("C7", "V7", 2), ("F", "I", 8, {"cadence": "PAC"})]


def part2():
    tl = H.plan("F", P2_ROWS)
    pt = Part("2. Справка в трёх экземплярах (F)", "F", tl)
    # шарнир: Bb как IV фа мажора, над ним секста Памяти F5 – D6 флажолетом скрипки
    pt.line("vn1", 0, pp("F5", "D6"), [2, 2], 36, name="Память: секста", kind="производная")
    # Личность у виолончели ровными половинными над первым периодом
    pt.line("vc", 4, pp("A4", "F4", "G4", "Bb4", "A4", "G4", "Bb4", "A4", "C5"), [2] * 9, 70, name="Личность A")
    # на последней ноте Личности челеста начинает R(A): рождение копии, канон К4 с эхом T(R(A))
    R = pp("C5", "A4", "Bb4", "G4", "A4", "Bb4", "G4", "F4", "A4")
    pt.line("cel", 20, R, [2] * 9, 66, name="R(A), канон К4")
    pt.line("echo", 24, [x - 5 for x in R], [2] * 9, 52, name="T(R(A)), канон К4")
    # второе проведение канона ведёт к таймеру
    pt.line("cel", 40, R[:7], [2] * 7, 62, line="cel.2", name="R(A), второе проведение")
    pt.line("echo", 44, [x - 5 for x in R[:5]], [2] * 5, 48, line="echo.2", name="T(R(A)), второе проведение")
    # перед зависшим таймером Вопрос обрывается незавершённой фразой на ii6
    pt.fam("cl", 48, tr(SEED_C, "F"), C_RHY, "незавершённая фраза", 54, total=4)
    # таймер 00:07:00: фермата на C7, гул на C
    pt.n("hum", 52, 8, p("C2"), 40, line="hum", role="pedal")
    # после канона Личность ещё раз пробует начало и садится на тонику
    pt.fam("vc", 60, tr(SEED_A, "F"), A_RHY, "начало", 60, -1, total=12)

    def pat(ch, nv):
        return pat_block(ch, nv) if (ch.fermata or ch is tl.chords[-1]) else pat_eighths(ch, nv)
    accompany(pt, tl.chords, "str", [("pf", "pf.0"), ("va", "va"), ("vn2", "vn2")],
              [(40, 52), (53, 62), (57, 67)], pat, 46)
    return pt.finish()


P3_ROWS = [("F", "IV", 4), ("C/E", "I6", 4), ("C", "I", 4), ("G7/D", "V43", 4), ("G7/F", "V42", 4),
           ("Am/E", "vi64", 8, {"cadence": "DC"}), ("Am7/E", "vi43", 8), ("Dm", "ii", 4), ("G7/F", "V42", 4),
           ("Am/E", "vi64", 4, {"cadence": "DC"}), ("G", "V", 4), ("G7", "V7", 4), ("C", "I", 8, {"cadence": "PAC"})]


def part3():
    tl = H.plan("C", P3_ROWS)
    pt = Part("3. Тяжёлый (C)", "C", tl)
    pt.n("cb", 0, 4, p("F1"), 50, line="cb", role="bass")
    # гул на C и G на всю часть (органный пункт)
    pt.n("hum", 4, 60, pp("C2", "G2"), 40, line="hum", role="pedal")
    # Личность в увеличении в басу: она и есть бас H(t)
    pt.line("vc", 4, pp("E3", "C3", "D3", "F3", "E3", "D3", "F3", "E3", "G3"), [4, 4, 4, 4, 16, 4, 4, 4, 4], 76,
            name="Личность A в увеличении")
    pt.n("cb", 52, 4, p("G1"), 52, line="cb", role="bass")
    pt.n("cb", 56, 8, p("C1"), 54, line="cb", role="bass")
    pt.n("vc", 56, 8, p("C3"), 70, line="vc.end", role="bass")
    # поющая антенна: обертоны над C во флажолетах, каждый аккордовый звук своей гармонии
    for b, x in ((8, "G5"), (16, "D6"), (24, "E6"), (32, "C7"), (40, "D7"), (48, "G6")):
        pt.n("vn2", b, 3, p(x), 34, line="vn2")
    # секста Памяти C5 – A5 во флажолетах скрипки
    pt.line("vn1", 24, pp("C5", "A5"), [1, 7], 38, name="Память: секста", kind="производная")
    # фрагмент Вопроса III – IV – III, кларнет издалека сквозь пэд
    pt.line("cl", 28, pp("E5", "F5", "E5"), [1, 1, 2], 46, name="Вопрос: фрагмент", kind="производная")
    pt.fam("cl", 35, tr(SEED_C, "C"), C_RHY, "незавершённая фраза", 44, total=5)
    # R(A) издалека, одноголосно, ритм от H(t)
    pt.fit("cel", 48, pp("G5", "E5", "F5", "D5", "E5", "F5", "D5", "C5", "E5"), A_RHY, 16, 40, name="R(A) издалека")
    accompany(pt, tl.chords, "glass", pf_voices(3, "glass"), [(64, 76), (67, 79), (71, 84)],
              lambda ch, nv: pat_block(ch, nv), 38, with_bass=False, pac_top=True)
    return pt.finish()


P4_ROWS = [("C", "IV", 4), ("G", "I", 4), ("Am7", "ii7", 4), ("G", "I", 2), ("Am", "ii", 4), ("G", "I", 6),
           ("B", "V/vi", 4), ("C", "IV", 4, {"cadence": "DC"}), ("G", "I", 4), ("D", "V", 4, {"cadence": "HC"}),
           ("G", "I", 4), ("Am", "ii", 4), ("G", "I", 2), ("Am", "ii", 4), ("G", "I", 8), ("Am", "ii", 4),
           ("G", "I", 2), ("D7", "V7", 4), ("G", "I", 4, {"cadence": "PAC"})]


def part4():
    tl = H.plan("G", P4_ROWS)
    pt = Part("4. Сводка (G)", "G", tl)
    # органный пункт G и D, гул на тонике
    pt.n("cb", 4, 64, pp("G1", "D2"), 46, line="cb", role="pedal")
    pt.n("hum", 4, 64, p("G2"), 36, line="hum", role="pedal")
    # К3: R(A) у фортепиано на октаву ниже половинными, Личность у виолончели на четверть позже
    pt.line("pfR", 4, pp("D4", "B3", "C4", "A3", "B3", "C4", "A3", "G3", "B3"), [2] * 9, 62, name="R(A), К3")
    pt.line("vc", 5, pp("B4", "G4", "A4", "C5", "B4", "A4", "C5", "B4", "D5"), [2] * 9, 72, name="Личность A, К3")
    # Вопрос у кларнета над органным пунктом
    pt.line("cl", 32, pp("B4", "C5", "B4", "G4", "A4"), C_RHY, 60, "tense", name="Вопрос C")
    # электроника: две копии R(A), вторая со своей скоростью (ритм от H(t)), фазы расходятся
    R = pp("D5", "B4", "C5", "A4", "B4", "C5", "A4", "G4", "B4")
    pt.line("ph1", 40, R + R[:5], [2.0] * 14, 44, name="R(A), фаза 1")
    pt.fit("ph2", 41, [x - 12 for x in R], [3] * 9, 20, 40, name="R(A), фаза 2", against="ph1")
    # девять ударов колокольчика сдвигаются вместе с фазой, высота это звук H(t) ближайший к G5
    t = 40.0
    for k in range(9):
        ch = tl.at(t)
        x = min((y for y in range(72, 86) if ch.has(y)), key=lambda y: abs(y - p("G5")))
        pt.n("bell", t, min(1.0, ch.end - t - 0.05), x, 56, line="bell", role="bell")
        t += 1.0 + 0.09 * (k + 1)
    pt.fam("vc", 60, tr(SEED_A, "G"), A_RHY, "разрешающее окончание", 64, -1, total=8)
    accompany(pt, [tl.chords[0]], "pf", pf_voices(), [(36, 52), (43, 60), (48, 64), (52, 67)],
              lambda ch, nv: pat_block(ch, nv), 48)
    accompany(pt, tl.chords[1:11], "str", [("vn2", "vn2"), ("va", "va"), ("vn1", "vn1")],
              [(55, 64), (59, 69), (62, 74)], lambda ch, nv: pat_block(ch, nv), 32, with_bass=False)
    accompany(pt, tl.chords[-2:], "pf", pf_voices(), [(31, 52), (43, 60), (48, 64), (52, 67)],
              lambda ch, nv: pat_block(ch, nv), 48, pac_top=True)
    return pt.finish()


P5_ROWS = [("G", "IV", 4), ("D", "I", 4), ("Em", "ii", 4), ("D", "I", 4), ("Em7", "ii7", 4), ("D", "I", 2),
           ("Em", "ii", 4), ("D", "I", 14), ("Em7/D", "ii42", 4), ("F#m/C#", "iii64", 2), ("C#dim", "vii°", 2), ("Em/B", "ii64", 2),
           ("Bm", "vi", 2), ("F#m/A", "iii6", 4), ("D", "I", 1), ("Em/G", "ii6", 1), ("G", "IV", 1),
           ("C#m7b5/E", "viiø65", 1), ("D/A", "I64", 2), ("A7", "V7", 2), ("D", "I", 12, {"cadence": "AC"})]
P5_OPENING_END = 76.0  # такты 1-19 без изменений: начало части до AC с девятью ударами колокольчика
# Продолжение (сообщение Леонида 7374): возвращение орнаментальной вариации Памяти из второго периода
# первой части на совершенно другом гармоническом полотне. Тоника в основном виде не звучит до AC
# на такте 40: дом узнаётся по мелодии, а гармония уводит в шестую ступень, медианты и минорную
# субдоминанту (iv, iv6 и ii° с Bb из одноимённого минора).
P5_CONTINUATION_ROWS = [
    # фраза «Возвращение» (такты 20-27): Память у скрипки, полотно vi – IV – iii – V7/vi – vi7 – ii – ii°6 – V7
    ("Bm", "vi", 4), ("G", "IV", 4), ("F#m", "iii", 2),
    ("F#7", "V7/vi", 6, {"label": "V7/vi"}), ("Bm7", "vi7", 4), ("Em", "ii", 4),
    ("Edim/G", "ii°6", 4, {"label": "ii°6 (из минора)"}), ("A7", "V7", 4, {"cadence": "HC"}),
    # фраза «Кульминация сюиты» (такты 28-34): вершина D7 на минорной субдоминанте, прерванная каденция
    ("Bm/D", "vi6", 4), ("G", "IV", 4), ("Bm", "vi", 4), ("Gm", "iv", 4, {"label": "iv (из минора)"}),
    ("Edim", "ii°", 4, {"label": "ii° (из минора)"}), ("A7", "V7", 4),
    ("Bm", "vi", 4, {"cadence": "DC"}),
    # фраза «Дом без возвращения» (такты 35-45): ламенто-бас B – Bb – A под IV6 – iv6 – iii6, кадансовый квартсекстаккорд
    ("G/B", "IV6", 4), ("Gm/Bb", "iv6", 4, {"label": "iv6 (из минора)"}), ("F#m/A", "iii6", 2), ("D/F#", "I6", 2),
    ("Em/G", "ii6", 4),
    ("D/A", "I64", 2), ("A7", "V7", 2), ("D", "I", 8, {"cadence": "AC"}),
    ("G", "IV", 4), ("Gm/Bb", "iv6", 4, {"label": "iv6 (из минора)"}),
    ("Em/G", "ii6", 2), ("A7", "V7", 2), ("D", "I", 4, {"cadence": "PAC"})]
# Орнаментальная вариация Памяти из второго периода первой части (такты 16-24), в ре мажоре ступень в ступень
P5_MEMORY_RETURN = "D5 E5 F#5 B5 A5 G5 F#5 E5 C#5 D5 F#5 A5 G5 B5 G5 E6 C#6"
P5_MEMORY_RHY = [1, 1, 3, 4, 1, 1, 1, 1, 4, 1, 1, 2, 2, 2, 2, 2, 4]


def part5():
    tl = H.plan("D", P5_ROWS + P5_CONTINUATION_ROWS)
    pt = Part("5. Тоска по графику (D)", "D", tl, tail=4.0)
    # фазы в электронике сходятся: сдвиг сокращается до четверти
    R = pp("A4", "F#4", "G4", "E4", "F#4", "G4", "E4", "D4", "F#4")
    pt.line("ph1", 4, R[:4], [2.0] * 4, 42, name="R(A), фаза 1")
    pt.line("ph2", 5.6, R[:4], [1.9, 1.9, 1.9, 0.65], 38, name="R(A), фаза 2")
    pt.n("hum", 4, 36, p("D2"), 34, line="hum", role="pedal")
    # К3 в ре мажоре: R(A) 8vb у фортепиано, A у виолончели на четверть позже
    pt.line("pfR", 12, pp("A3", "F#3", "G3", "E3", "F#3", "G3", "E3", "D3", "F#3"), [2] * 9, 62, name="R(A), К3")
    pt.line("vc", 13, pp("F#4", "D4", "E4", "G4", "F#4", "E4", "G4", "F#4", "A4"), [2] * 9, 72, name="Личность A, К3")
    # К2a: линии синхронны через октаву
    pt.line("vc", 36, pp("F#4", "D4", "E4", "G4", "F#4", "E4", "G4", "F#4", "A4"), [2] * 9, 76, name="Личность A, К2a")
    pt.line("pfR", 36, pp("A3", "F#3", "G3", "E3", "F#3", "G3", "E3", "D3", "F#3"), [2] * 9, 66, name="R(A), К2a")
    # нисходящий тетрахорд D – C# – B – A в басу ведёт к вершине
    pt.line("cb", 36, pp("D2", "C#2", "B1", "A1"), [8, 4, 4, 4], 60, "rise", name="тетрахорд", kind="бас")
    # Память только намечена началом, Вопрос секвенцией тянет вверх
    pt.fam("va", 50, tr(SEED_B, "D"), B_RHY, "начало", 58, total=6)
    pt.fam("cl", 36, tr(SEED_C, "D"), C_RHY, "секвенция", 60, 0, True, total=9)
    # КУЛЬМИНАЦИЯ на появлении Сирени: Память целиком у альта, гармония на каждую её ноту
    pt.line("va", 56, pp("D5", "B5", "A5", "F#5", "E5", "D5"), B_RHY, 92, name="Память B, кульминация", line="va.top")
    pt.line("vc", 57, pp("G3", "B3", "E4", "F#4", "D4", "C#4", "D4"), [1, 1, 1, 1, 1, 2, 4], 80,
            name="встречный контрапункт", kind="контрголос")
    for k in range(9):
        pt.n("bell", 67.0 + k, 1, p("D6"), 54, line="bell", role="bell")
    accompany(pt, [tl.chords[0]], "pf", pf_voices(), [(38, 52), (43, 60), (48, 64), (52, 67)],
              lambda ch, nv: pat_block(ch, nv), 48)
    peak = span(tl, 56, 68)
    vs = accompany(pt, peak, "pf", pf_voices(), [(38, 52), (45, 62), (50, 67), (54, 72)],
                   lambda ch, nv: pat_block(ch, nv, min(ch.dur, 4.0)), 96)
    pt.n("pf", 68, 8, list(vs[-1]), 30, line="pf.pp")
    # ---------------- продолжение (такты 20-45): самое значимое событие сюиты
    C = P5_OPENING_END
    # «Возвращение»: орнаментальная вариация Памяти из первой части у скрипки, нота в ноту по ступеням,
    # ритм от нового полотна H(t)
    # затакт на последней доле начала части, ритм и метрическое место те же, что в первой части (такт 16)
    pt.line("vn1", C - 1, ps(P5_MEMORY_RETURN), P5_MEMORY_RHY, 72, "rise",
            name="Память B, вариация из первой части: возвращение")
    # «Кульминация»: виолончель встречным движением вниз под подъёмом скрипки к вершине
    pt.line("vc", C + 32, ps("B4 G4 D4 D4 B3 Bb3 Bb3 G3 E4 A3 D4"), [4, 2, 2, 2, 2, 4, 2, 2, 2, 2, 4], 84,
            name="встречный контрапункт кульминации", kind="контрголос")
    # голова вариации октавой выше, подъём к D7 на минорной субдоминанте, спуск в прерванную каденцию
    pt.line("vn1", C + 32, ps("D6 E6 F#6 B6 A6 B6 C#7 D7 Bb6 A6 G6 E6 C#7 B6 A6 F#6"),
            [1, 1, 2, 4, 1, 1, 2, 3, 1, 1, 1, 2, 2, 1, 1, 4], 96, "tense",
            name="Память B: кульминация сюиты", kind="производная")
    # «Дом без возвращения»: высокое D6 скрипки держится, пока под ним мажорная IV6 темнеет в минорную iv6,
    # бас H(t) сходит хроматически B – Bb – A, виолончель держит G и поднимается в A
    pt.line("vn1", C + 60, ps("D6 C#6"), [8, 2], 64, "fade", name="Память: отзвук вершины", kind="производная")
    pt.line("vc", C + 60, ps("G4 G4 A4"), [4, 4, 4], 60, "fade", name="общий звук над ламенто-басом", kind="контрголос")
    # Память B у альта целиком в исходной высоте пятой части, разрешается в тонику на AC (такт 40)
    pt.line("va", C + 70, tr(SEED_B, "D"), [2, 4, 1, 1, 2, 6], 62, "resolve", name="Память B: дом без возвращения")
    # последнее слово скрипки: B – Bb – B (мажор, минор, снова мажор), вводный C#6 в тонику D6 на PAC
    pt.line("vn1", C + 88, ps("B5 Bb5 B5 C#6 D6"), [4, 4, 2, 2, 4], 58, "resolve", name="Память: прощание",
            kind="производная")
    for k in range(9):
        pt.n("bell", C + 80.0 + k, 1, p("D6"), 50, line="bell", role="bell")
    pt.n("vc", C + 100, 4, p("D3"), 56, line="vc.end", role="line")

    def pat(ch, nv):
        if ch is tl.chords[-1]:
            return pat_block(ch, nv)
        if ch.start < C + 32 - 1e-6:
            return pat_flow(ch, nv, 0.5)
        if ch.start < C + 60 - 1e-6:
            return [(i, o, d, v + 26) for i, o, d, v in pat_flow(ch, nv, 0.25)]
        return pat_arp(ch, nv)
    accompany(pt, span(tl, C, tl.end), "pf", pf_voices(), [(38, 52), (45, 62), (50, 67), (54, 72)],
              pat, 50, pac_top=True)
    return pt.finish()


P6_ROWS = [("D", "IV", 4), ("A", "I", 2), ("F#m/A", "vi6", 2), ("Bm/D", "ii6", 2), ("E7", "V7", 2), ("A", "I", 2),
           ("Bm/D", "ii6", 2), ("E7", "V7", 2), ("F#m", "vi", 2, {"cadence": "DC"}), ("A/C#", "I6", 2), ("A", "I", 2),
           ("D/A", "IV64", 4), ("A", "I", 12), ("E", "V", 4, {"cadence": "HC"}),
           ("D", "IV", 4), ("A", "I", 12, {"cadence": "PC"})]


def part6():
    tl = H.plan("A", P6_ROWS)
    pt = Part("6. Пачка в левом кармане (A)", "A", tl, tail=4.0)
    # К1: A у виолончели и R(A) у фортепиано в одном регистре, унисон C#5 на пятой ноте
    pt.line("vc", 4, pp("C#5", "A4", "B4", "D5", "C#5", "B4", "D5", "C#5", "E5"), [2] * 9, 74, name="Личность A, К1")
    pt.line("pfR", 4, pp("E5", "C#5", "D5", "B4", "C#5", "D5", "B4", "A4", "C#5"), [2] * 9, 66, name="R(A), К1")
    pt.n("hum", 4, 18, p("A1"), 28, line="hum", role="pedal")
    # коротко Память у альта
    pt.fit("va", 24, pp("A4", "F#5", "E5", "C#5", "B4", "A4"), B_RHY, 12, 64, name="Память B")
    # последний Вопрос у кларнета, B4 на V: вопрос остаётся открытым полукаденцией
    pt.line("cl", 36, pp("C#5", "D5", "C#5", "A4", "B4"), C_RHY, 62, "fade", name="Вопрос C")
    # Память отвечает себе разрешающим окончанием под последним Вопросом
    pt.fam("va", 36, tr(SEED_B, "A"), B_RHY, "разрешающее окончание", 50, -1, total=16)
    # финальная вертикаль E5 над C#5, один удар колокольчика
    pt.n("vc", 48, 8, p("C#5"), 56, line="vc")
    pt.n("pfR", 48, 8, p("E5"), 50, line="pfR")
    pt.n("bell", 56, 4, p("A5"), 60, line="bell", role="bell")
    accompany(pt, [tl.chords[0]], "pf", pf_voices(), [(38, 52), (45, 62), (50, 64), (54, 67)],
              lambda ch, nv: pat_block(ch, nv), 46)
    accompany(pt, tl.chords[1:11], "k1", [("cb", "cb"), ("pf", "pf.1"), ("pf", "pf.2")],
              [(38, 50), (48, 61), (53, 66)], lambda ch, nv: pat_block(ch, nv), 40)
    accompany(pt, tl.chords[11:], "pf", pf_voices(), [(28, 50), (40, 62), (45, 67), (50, 71)],
              lambda ch, nv: pat_block(ch, nv), 34)
    return pt.finish()


def families_md():
    names = {"A": ("Личность A", SEED_A, A_RHY, False), "B": ("Память B", SEED_B, B_RHY, False),
             "C": ("Вопрос C", SEED_C, C_RHY, True)}
    for code, (title, seed, rhy, up) in names.items():
        print(f"### {title}\n")
        print("| Фраза | Высоты (Bb) | Ритм, четверти | CC11 |\n|---|---|---|---|")
        for nm, (xs, rs, cv) in family(seed, rhy, "Bb", up).items():
            print(f"| {nm} | {' '.join(nn(x, 'Bb') for x in xs)} | {' '.join(str(r) for r in rs)} | {cv} |")
        print()


def build_movement_model(n):
    """Музыкальная модель части n (1..6): сначала H(t), затем все голоса от неё."""
    return (part1, part2, part3, part4, part5, part6)[n - 1]()


# ---------------------------------------------------------------------------------------------
# Сборки всех шести частей без искусственных пауз (сообщение Леонида 7368): гармоническое полотно,
# мелодический слой и полная сборка для оркестровки. Часть k+1 начинается ровно там, где кончается
# часть k (смещение = сумма длин предыдущих частей), без двух долей паузы, которые стоят в
# 0_syuita_celikom.mid. Собственные окончания частей (хвост после последнего аккорда H(t)) сохраняются.
SUITE_FILES = {
    "harmony": "0_garmoniya_polotno.mid",
    "melody": "0_melodiya_vse_chasti.mid",
    "build": "0_sborka_dlya_orkestrovki.mid",
}
# Гармоническое полотно: четыре голоса хоральной фактуры, аккорд на каждый отрезок H(t)
CANVAS_VOICES = ("hb", "ht", "ha", "hs")
CANVAS_RANGES = ((31, 52), (43, 62), (50, 69), (57, 79))
CANVAS_ORCH = {
    "hb": (0, 0, "Гармоническое полотно: бас"),
    "ht": (1, 0, "Гармоническое полотно: тенор"),
    "ha": (2, 0, "Гармоническое полотно: альт"),
    "hs": (3, 0, "Гармоническое полотно: сопрано"),
}
CANVAS_GAP = 0.05  # доли: переартикуляция аккорда перед сменой


def _canvas_candidates(ch):
    out = []
    R = CANVAS_RANGES
    for b in range(R[0][0], R[0][1] + 1):
        if b % 12 != ch.bass:
            continue
        for t in range(max(b + 1, R[1][0]), R[1][1] + 1):
            if t % 12 not in ch.tones:
                continue
            for a in range(max(t + 1, R[2][0]), R[2][1] + 1):
                if a % 12 not in ch.tones or a - t > 12:
                    continue
                for s_ in range(max(a + 1, R[3][0]), R[3][1] + 1):
                    if s_ % 12 not in ch.tones or s_ - a > 12:
                        continue
                    v = (b, t, a, s_)
                    if len({x % 12 for x in v}) < len(ch.tones):
                        continue
                    out.append(v)
    return out


def _parallels(p, b):
    bad = 0
    for i in range(4):
        for j in range(i + 1, 4):
            if p[i] != b[i] and p[j] != b[j] and (b[j] - b[i]) % 12 in (0, 7) \
                    and abs(p[j] - p[i]) % 12 == (b[j] - b[i]) % 12:
                bad += 1
    return bad


def canvas_voicings(tl, first=None):
    """Расположения H(t) части: бас аккорда в басу, все звуки аккорда, плавное голосоведение,
    без параллельных квинт и октав, с разрешением вводного тона и септимы. first: расположение
    первого аккорда задано снаружи (удержанная тоника предыдущей части на стыке сборки)."""
    prev, prev_ch, res = None, None, []
    for i, ch in enumerate(tl.chords):
        cs = _canvas_candidates(ch)
        if not cs:
            raise ValueError(f"нет расположения полотна для {ch.describe()} в {ch.start}")
        if i == 0 and first is not None:
            if tuple(first) not in cs:
                raise ValueError(f"удержанное расположение {first} не годится для {ch.describe()}")
            res.append(tuple(first))
            prev, prev_ch = tuple(first), ch
            continue

        def cost(v, prev=prev, prev_ch=prev_ch):
            c = 0.0
            if prev is not None:
                c += sum(abs(x - y) for x, y in zip(prev, v))
                c += 20 * _parallels(prev, v)
                if (prev_ch.root, prev_ch.quality) != (ch.root, ch.quality):
                    for i in range(4):
                        if prev_ch.leading is not None and prev[i] % 12 == prev_ch.leading \
                                and ch.has(prev_ch.target) and v[i] - prev[i] != 1:
                            c += 8
                        if prev_ch.seventh is not None and prev[i] % 12 == prev_ch.seventh \
                                and not (1 <= prev[i] - v[i] <= 2 and ch.has(v[i])):
                            c += 8
            c += 0.3 * sum(abs(v[i] - (CANVAS_RANGES[i][0] + CANVAS_RANGES[i][1]) / 2) for i in range(4))
            return c
        v = min(cs, key=cost)
        res.append(v)
        prev, prev_ch = v, ch
    return res


def build_harmony_canvas(pt, first=None):
    """Гармоническое полотно части: на каждый отрезок H(t) один аккорд длиной в отрезок."""
    q = Part(pt.title, pt.key, pt.harmony, tail=pt.tail)
    q.ev = {k: [] for k in CANVAS_VOICES}
    q.cc = {k: [] for k in CANVAS_VOICES}
    vs = canvas_voicings(pt.harmony, first)
    q.voicings = vs
    for ch, v in zip(pt.harmony.chords, vs):
        for k, x in zip(CANVAS_VOICES, v):
            q.n(k, ch.start, ch.dur - CANVAS_GAP, x, 60, line=k, role="harmony")
    q.length = pt.length
    return q


def build_melody_layer(pt):
    """Мелодический слой части: только ноты с ролью melody (темы A, B, C, R(A), T(R(A)), их
    производные фразы, фазы и эхо); аккомпанемент, бас, органные пункты, гул, колокольчик и
    флажолеты не входят. Длительности и сила нот как в модели."""
    import copy
    q = copy.deepcopy(pt)
    sanitize_model(q)
    for k in MODEL_VOICES:
        q.ev[k] = [n for n in q.ev[k] if q.roles.get(n[4]) == "melody"]
        q.cc[k] = [arc for arc in q.cc[k]
                   if any(arc[0] - 1e-6 <= s < arc[1] for s, _d, _x, _v, _l in q.ev[k])]
    return q


# Стыки сборок через удержание тоники (сообщение Леонида 7387). Части идут по восходящим квинтам
# (Bb, F, C, G, D, A), каждая часть 2..6 начинается с IV своей тональности, а это тоника предыдущей
# части. На стыке тоническое трезвучие предыдущей части не снимается: звуки последнего аккорда, которые
# держатся до конца части, тянутся через стык и дальше звучат как IV следующей части до конца её первого
# отрезка H(t), без переартикуляции. Если в начале следующей части на той же дорожке стоит та же высота,
# это одна и та же удержанная нота (нота следующей части поглощается). Тишина после последнего аккорда
# (хвост) внутри сборки не нужна: следующая часть начинается ровно на конце H(t) предыдущей, в момент,
# когда удержанная тоника становится субдоминантой. Хвост остаётся только у шестой части.
PIVOT_END_GAP = 0.05  # доли: удержание снимается чуть раньше смены первого аккорда следующей части
PIVOT_SKIP = ("bell",)  # колокольчик ударный, его не тянут


def seam_lengths(parts):
    """Длина части внутри сборки: до конца H(t) у частей 1..5, полная у шестой."""
    return [pt.harmony.end if i < len(parts) - 1 else pt.length for i, pt in enumerate(parts)]


def seam_offsets(parts):
    out, acc = [], 0.0
    for ln in seam_lengths(parts):
        out.append(acc)
        acc += ln
    return out


def pivot_label(prev_pt, pt):
    return (f"Удержание: {NN[prev_pt.harmony.tonic]} = I в {prev_pt.key} = IV в {pt.key}")


def apply_pivot_holds(layer):
    """Удержание тоники на стыках слоя (копии частей). Возвращает новый список частей и отчёт по стыкам:
    [(номер следующей части, [(голос, высота, начало в предыдущей, конец относительно стыка)])]."""
    import copy
    parts = [copy.deepcopy(pt) for pt in layer]
    for pt in parts:
        sanitize_model(pt)
    lens = seam_lengths(parts)
    report = []
    for i in range(len(parts) - 1):
        a, b = parts[i], parts[i + 1]
        last, first = a.harmony.chords[-1], b.harmony.chords[0]
        assert first.roman == "IV" and first.root == a.harmony.tonic and set(first.tones) == set(last.tones),             f"стык {i + 1}-{i + 2}: первый аккорд не IV = тоника предыдущей части"
        L = lens[i]
        hold_to = first.start + first.dur - PIVOT_END_GAP
        held = []
        for k, notes in a.ev.items():
            if k in PIVOT_SKIP or not notes:
                continue
            tend = max(s0 + d0 for s0, d0, *_r in notes)
            if tend <= last.start + 1e-6:
                continue
            idx = [j for j, (s0, d0, x, v, lid) in enumerate(notes)
                   if abs(s0 + d0 - tend) < 1e-6 and x % 12 in last.tones]
            if not idx:
                continue
            nxt = sorted(b.ev[k])
            # многоголосная дорожка: держит аккорд (легато линии с нахлёстом 0.04 доли не в счёт)
            poly = len(idx) > 1 or any(n2[0] < n1[0] + n1[1] - 0.25 for n1, n2 in zip(nxt, nxt[1:]))
            drop = set()
            for j in idx:
                s0, d0, x, v, lid = notes[j]
                end = hold_to
                for n in nxt:
                    ns, nd, nx = n[0], n[1], n[2]
                    if ns >= end - 1e-6:
                        break
                    if nx == x:
                        if ns <= 1e-6:  # та же высота в начале следующей части: одна удержанная нота
                            drop.add(n)
                            end = max(end, ns + nd)
                            continue
                        end = min(end, ns - GAP)
                        break
                    if not poly or nx % 12 not in first.tones:
                        end = min(end, ns - GAP)
                        break
                if end <= 1e-6:
                    end = 0.0
                notes[j] = (s0, L + end - s0, x, v, lid)
                held.append((k, x, s0, round(end, 3)))
            b.ev[k] = [n for n in b.ev[k] if n not in drop]
        report.append((i + 2, held))
    for pt, ln in zip(parts, lens):
        pt.length = ln
    return parts, report


def suite_layers(parts, orch, build_orch=None):
    """Три сборки: (ключ, части слоя, оркестровка, доп. параметры write_midi). Стыки через удержание
    тоники: на полотне первый аккорд каждой следующей части стоит в том же расположении, что последний
    аккорд предыдущей, и четыре голоса тянутся через стык одной нотой."""
    canvas, first = [], None
    for pt in parts:
        q = build_harmony_canvas(pt, first)
        canvas.append(q)
        first = q.voicings[-1]
    out = []
    # сборка для оркестровки (build) всегда в полной оркестровке, остальные слои в режиме orch
    for key, layer, o, kw in (("harmony", canvas, CANVAS_ORCH, {"chords": True}),
                              ("melody", [build_melody_layer(pt) for pt in parts], orch, {}),
                              ("build", parts, build_orch or orch, {})):
        held, report = apply_pivot_holds(layer)
        out.append((key, held, o, dict(kw, pivots=report)))
    return out


def write_suites(out, parts, orch, build_orch=None):
    for key, layer, o, kw in suite_layers(parts, orch, build_orch):
        rep_ = kw.pop("pivots")
        write_midi(out / SUITE_FILES[key], layer, o, gap=0.0, keys=True, pivots=True, **kw)
        print(f"{SUITE_FILES[key]}: {sum(pt.length for pt in layer):.0f} c, удержаний на стыках "
              + ", ".join(f"{n - 1}-{n}: {len(h)}" for n, h in rep_))


def write_chamber(out):
    """Камерная версия (сообщение 7397): та же сборка всех шести частей встык со стыками через удержание
    тоники, что 0_sborka_dlya_orkestrovki.mid, нота в ноту, но по таблице CHAMBER_SEATING."""
    parts = [build_movement_model(n) for n in range(1, 7)]
    layer, kw = next((ly, kw) for key, ly, _o, kw in suite_layers(parts, ORCHESTRATION_CHAMBER, ORCHESTRATION_CHAMBER)
                     if key == "build")
    write_midi(out / CHAMBER_FILE, layer, ORCHESTRATION_CHAMBER, gap=0.0, keys=True, pivots=True)
    print(f"{CHAMBER_FILE}: {sum(pt.length for pt in layer):.0f} c, удержаний на стыках "
          + ", ".join(f"{n - 1}-{n}: {len(h)}" for n, h in kw["pivots"]))


def main():
    if "--harmony" in sys.argv:
        for n in range(1, 7):
            pt = build_movement_model(n)
            print(f"### {pt.title}\n")
            print("| Доля | Долей | Аккорд | Ступень | Функция | Звуки | Бас | Вводный | Септима | Фраза | Каденция |")
            print("|---|---|---|---|---|---|---|---|---|---|---|")
            for row in pt.harmony.table():
                print("| " + " | ".join(str(c) for c in row) + " |")
            print()
        return
    if "--families" in sys.argv:
        families_md()
        return
    full = "--full" in sys.argv
    orch = ORCHESTRATION_FULL if full else ORCHESTRATION_DRAFT_PIANO
    out = HERE / "full" if full else HERE
    out.mkdir(exist_ok=True)
    parts = [build_movement_model(n) for n in range(1, 7)]
    files = ["1_devyat_vechera_Bb.mid", "2_spravka_v_treh_ekzemplyarah_F.mid", "3_tyazhelyi_C.mid",
             "4_svodka_G.mid", "5_toska_po_grafiku_D.mid", "6_pachka_v_levom_karmane_A.mid"]
    total = 0.0
    for pt, f in zip(parts, files):
        write_midi(out / f, [pt], orch)
        total += pt.length
        print(f"{f}: {pt.length:.0f} c")
    write_midi(out / "0_syuita_celikom.mid", parts, orch)
    print(f"0_syuita_celikom.mid: {total + 2 * len(parts):.0f} c")
    write_suites(out, parts, orch, ORCHESTRATION_FULL)
    write_chamber(out)


if __name__ == "__main__":
    main()
