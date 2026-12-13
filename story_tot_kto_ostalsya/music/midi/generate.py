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
живёт на своём канале MIDI (0..8 и 10..15, канал 9 ударные не занят), поэтому одинаковые высоты
разных голосов не сталкиваются. Внутри голоса санитайзер не допускает двух одновременных нот
одной высоты (предыдущая обрезается перед следующей), в конце записи стоит жёсткая проверка.
Запуск: python3 generate.py (черновик, все голоса программой 0 GM), python3 generate.py --full
(оркестровка по программам GM, пишет в подпапку full/), таблицы семейств: python3 generate.py --families
"""
import math
import sys
import struct
from pathlib import Path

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


# Оркестровка: логический голос модели -> (канал MIDI, программа GM, имя дорожки).
# Канал 9 (ударные) не используется. Оркестровка только отображает, музыкальной логики в ней нет.
ORCHESTRATION_FULL = {
    "vc": (0, 42, "Виолончель: Личность A"),
    "pf": (1, 0, "Фортепиано"),
    "pfR": (2, 0, "Фортепиано: R(A)"),
    "va": (3, 41, "Альт: Память B"),
    "vn1": (4, 40, "Скрипка I"),
    "vn2": (5, 40, "Скрипка II"),
    "cl": (6, 71, "Кларнет in A: Вопрос C"),
    "cel": (7, 8, "Челеста: R(A)"),
    "bell": (8, 14, "Колокольчик"),
    "cb": (10, 43, "Бас"),
    "hum": (11, 89, "Электроника: синусовый гул"),
    "glass": (12, 92, "Электроника: стеклянный пэд"),
    "echo": (13, 98, "Электроника: эхо T(R(A))"),
    "ph1": (14, 98, "Электроника: фаза 1"),
    "ph2": (15, 98, "Электроника: фаза 2"),
}
# Черновой скелет: те же голоса на тех же каналах, у всех программа 0 GM (рояль)
ORCHESTRATION_DRAFT_PIANO = {v: (ch, 0, name) for v, (ch, _prog, name) in ORCHESTRATION_FULL.items()}
MODEL_VOICES = tuple(ORCHESTRATION_FULL)
assert len({c for c, _p, _n in ORCHESTRATION_FULL.values()}) == len(ORCHESTRATION_FULL)
assert all(0 <= c <= 15 and c != 9 for c, _p, _n in ORCHESTRATION_FULL.values())

MAJOR = [0, 2, 4, 5, 7, 9, 11]
TONIC = {"Bb": 10, "F": 5, "C": 0, "G": 7, "D": 2, "A": 9}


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
    def __init__(self, title, key):
        self.title = title
        self.key = key
        self.ev = {k: [] for k in MODEL_VOICES}
        self.length = 0.0
        self.cc = {k: [] for k in MODEL_VOICES}

    def n(self, track, start, dur, pitch, vel=64):
        pitches = pitch if isinstance(pitch, (list, tuple)) else [pitch]
        for x in pitches:
            self.ev[track].append((start, dur, x, vel))
        self.length = max(self.length, start + dur)

    def line(self, track, start, pitches, durs, vel=64, curve="arch"):
        """Фраза: акцент на начале, легато внутри, спад к концу, дуга CC11 на всю фразу."""
        t = start
        last = len(pitches) - 1
        for i, (x, d) in enumerate(zip(pitches, durs)):
            v = vel + 8 if i == 0 else (vel + 4 if curve == "tense" else vel - 8) if i == last else vel
            leg = 0.04 if i < last and pitches[i + 1] != x else 0.0
            self.n(track, t, d + leg, x, max(1, min(127, v)))
            t += d
        self.cc[track].append((start, t, curve))
        return t

    def fam(self, track, start, seed, rhy, name, vel=60, shift=0, up=False):
        """Производная фраза из семейства зерна (файл 08), shift в октавах."""
        xs, rs, curve = family(seed, rhy, self.key, up)[name]
        return self.line(track, start, [x + 12 * shift for x in xs], rs, vel, curve)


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
    """Внутри голоса нет двух одновременных нот одной высоты: дубли склеиваются, предыдущая нота
    обрезается перед следующей. Ноты не пропадают, кроме полных дублей (старт и высота совпали)."""
    for k, notes in pt.ev.items():
        by = {}
        for s0, d0, x, v in notes:
            by.setdefault(x, []).append([s0, d0, v])
        out = []
        for x, lst in by.items():
            lst.sort()
            merged = []
            for s0, d0, v in lst:
                if merged and abs(merged[-1][0] - s0) < 1e-6:
                    merged[-1][1] = max(merged[-1][1], d0)
                    merged[-1][2] = max(merged[-1][2], v)
                else:
                    merged.append([s0, d0, v])
            for a, b in zip(merged, merged[1:]):
                if a[0] + a[1] > b[0] - GAP:
                    if b[0] - a[0] - GAP < MIN_DUR:
                        raise ValueError(f"{pt.title}: {k} {x}: ноты одной высоты ближе {GAP + MIN_DUR} доли")
                    a[1] = b[0] - a[0] - GAP
            out += [(s0, d0, x, v) for s0, d0, v in merged]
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


def write_midi(path, parts, orch):
    tracks = []
    head = [(0, 0, meta(0x03, "Тот, кто остался".encode("utf-8"))),
            (0, 0, meta(0x51, struct.pack(">I", 1000000)[1:])),
            (0, 0, meta(0x58, bytes([4, 2, 24, 8])))]
    off = 0.0
    for pt in parts:
        head.append((int(off * TPQ), 1, meta(0x06, pt.title.encode("utf-8"))))
        off += pt.length + 2.0
    tracks.append(track_chunk(head))
    for pt in parts:
        sanitize_model(pt)
        # дорожки без фразовых кривых (аккомпанемент, бас) получают дугу CC11 на каждые до 8 долей
        for k, notes in pt.ev.items():
            spans = sorted(pt.cc[k])
            for s0, d0, _x, _v in sorted(notes):
                if any(a - 1e-6 <= s0 < b for a, b, _c in spans):
                    continue
                last = [e for e in pt.cc[k] if e[2] == "auto"]
                if last and s0 < last[-1][1] and s0 - last[-1][0] < 8.0:
                    pt.cc[k][pt.cc[k].index(last[-1])] = (last[-1][0], max(last[-1][1], s0 + d0), "auto")
                else:
                    pt.cc[k].append((s0, s0 + d0, "auto"))
                spans = sorted(pt.cc[k])
    used = [k for k in MODEL_VOICES if any(pt.ev[k] for pt in parts)]
    note_events = {}
    for k in used:
        ch, prog, name = orch[k]
        ev = [(0, 0, meta(0x03, name.encode("utf-8"))), (0, 1, bytes([0xC0 | ch, prog])),
              (0, 1, bytes([0xB0 | ch, 11, 96]))]
        n_model = 0
        arcs, off = [], 0.0
        for pt in parts:
            arcs += [(off + s0, off + s1, cv) for s0, s1, cv in pt.cc[k]]
            for s, d, x, v in pt.ev[k]:
                a = int(round((off + s) * TPQ))
                b = int(round((off + s + d) * TPQ)) - 4
                ev.append((a, 3, bytes([0x90 | ch, x, v])))
                ev.append((b, 2, bytes([0x80 | ch, x, 0])))
                n_model += 1
            off += pt.length + 2.0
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


def chord_arp(pt, start, notes, vel=50, full=True):
    """Устойчивое дыхание: одна фигура восьмыми на такт, на втором такте фразы выдох."""
    fig = [notes[0], notes[1], notes[2], notes[3], notes[4], notes[3], notes[2], notes[1]]
    if full:
        for i, x in enumerate(fig):
            pt.n("pf", start + i * 0.5, 0.42, x, vel - (0 if i % 4 else -6))
    else:
        for i, x in enumerate(fig[:4]):
            pt.n("pf", start + i * 0.5, 0.42, x, vel)
        pt.n("pf", start + 2, 2, [notes[0], notes[2], notes[3], notes[4]], vel - 8)


def part1():
    pt = Part("1. Девять вечера (Bb)", "Bb")
    I, IV, V = ps("Bb2 F3 Bb3 D4 F4"), ps("Eb2 Bb2 Eb3 G3 Bb3"), ps("F2 C3 F3 A3 C4")
    IV6 = ps("Eb2 Bb2 C3 G3 Bb3")
    Vsus = ps("F2 C3 F3 Bb3 C4")
    plan = [I, IV, V, I, I, IV6, I, I, IV6, I, I, V, I, IV, None, I]
    for i, ch in enumerate(plan, start=1):
        if ch is None:
            # такт 15: задержание 4–3 над V, Bb3 разрешается в A3
            pt.n("pf", bar(15), 2, Vsus, 46)
            pt.n("pf", bar(15) + 2, 2, ps("F2 C3 F3 A3 C4"), 44)
            continue
        if i == 16:
            pt.n("pf", bar(16), 6, ch + [p("Bb1")], 42)
            continue
        chord_arp(pt, bar(i), ch, 52, full=(i % 2 == 1))
    # девять ударов колокольчика ровно в пульс на тонике
    for k in range(9):
        pt.n("bell", bar(1) + k, 1, p("Bb5"), 70)
    # Память у альта, секста Bb4 – G5 на второй доле (такты 5–7)
    pt.line("va", bar(5), ps("Bb4 G5 F5 D5 C5 Bb4"), B_RHY, 72)
    # Личность у виолончели, центр D5 на целой (такты 8–10)
    pt.line("vc", bar(8), ps("D5 Bb4 C5 Eb5 D5 C5 Eb5 D5 F5"), A_RHY, 74)
    # Вопрос у кларнета, остановка на C5 над V (такты 11–12)
    pt.line("cl", bar(11), ps("D5 Eb5 D5 Bb4 C5"), C_RHY, 68, "tense")
    # между проведениями: Память продолжается под Личностью, Вопрос развивается секвенцией к каденции
    pt.fam("va", bar(8) + 1, SEED_B, B_RHY, "продолжение", 52, -1)
    pt.fam("cl", bar(13), SEED_C, C_RHY, "секвенция", 60)
    pt.fam("vc", bar(14) + 1, SEED_A, A_RHY, "разрешающее окончание", 62, -1)
    pt.length = bar(17) + 2
    return pt


def strings_eighths(pt, start, beats, ch, vel=44):
    for i in range(int(beats * 2)):
        pt.n("vn2", start + i * 0.5, 0.5, ch[1], vel)
        pt.n("va", start + i * 0.5, 0.5, ch[0], vel - 4)


def part2():
    pt = Part("2. Справка в трёх экземплярах (F)", "F")
    I, ii6, V, IV = ps("A3 C4"), ps("Bb3 D4"), ps("G3 C4"), ps("Bb3 D4")
    bass = {"I": p("F2"), "ii6": p("Bb2"), "V": p("C3"), "IV": p("Bb2"), "V7": p("C3")}
    period = [("I", I), ("ii6", ii6), ("V", V), ("I", I)]
    # шарнир: Bb как IV фа мажора
    seq = [("IV", IV)] + period * 3
    t = 0.0
    starts = []
    for name, ch in seq:
        starts.append(t)
        if len(starts) == 12:
            # такт 12 это V третьего периода: зависший таймер 00:07:00, фермата на C7, гул, тишина
            pt.n("pf", t, 6, ps("C3 E3 Bb3 G4"), 48)
            pt.n("hum", t, 6, p("C2"), 40)
            # над зависшим таймером Вопрос обрывается незавершённой фразой
            pt.fam("cl", t + 1, tr(SEED_C, "F"), C_RHY, "незавершённая фраза", 54)
            t += 8.0
            continue
        strings_eighths(pt, t, 4, ch)
        pt.n("pf", t, 4, bass[name], 50)
        t += 4.0
    # конец: полная каденция ii6 – V – I на F
    for ch, b in ((ii6, "ii6"), (ps("G3 Bb3 C4 E4"), "V7")):
        strings_eighths(pt, t, 2, ch[:2])
        pt.n("pf", t, 2, bass[b], 50)
        t += 2.0
    pt.n("pf", t, 6, ps("F2 C3 A3 F4"), 48)
    pt.n("va", t, 6, p("A3"), 40)
    pt.n("vn2", t, 6, p("C4"), 40)
    end = t + 6
    # Личность у виолончели ровными половинными над первым периодом
    s = starts[1]
    pt.line("vc", s, ps("A4 F4 G4 Bb4 A4 G4 Bb4 A4 C5"), [2] * 9, 70)
    # перед рождением копии Личность пробует себя началом и напряжённым окончанием
    pt.fam("vc", starts[0], tr(SEED_A, "F"), A_RHY, "начало", 60, -1)
    # на последних нотах Личности челеста начинает R(A): рождение копии, затем канон К4
    s2 = s + 16.0
    R = ps("C5 A4 Bb4 G4 A4 Bb4 G4 F4 A4")
    pt.line("cel", s2, R, [2] * 9, 66)
    pt.line("echo", s2 + 4, [x - 5 for x in R], [2] * 9, 52)
    # второе проведение канона до таймера
    s3 = s2 + 18.0
    pt.line("cel", s3, R[:7], [2] * 7, 62)
    pt.line("echo", s3 + 4, [x - 5 for x in R[:5]], [2] * 5, 48)
    # от Памяти только секста F5 – D6, флажолет скрипки
    pt.n("vn1", starts[2], 2, p("F5"), 36)
    pt.n("vn1", starts[2] + 2, 6, p("D6"), 36)
    pt.length = end + 2
    return pt


def part3():
    pt = Part("3. Тяжёлый (C)", "C")
    # шарнир: F как IV до мажора
    pt.n("glass", bar(1), 4, ps("F4 A4 C5"), 40)
    pt.n("cb", bar(1), 4, p("F1"), 50)
    # гул на C и G на всю часть
    pt.n("hum", bar(1), bar(17) + 2, ps("C2 G2"), 40)
    # Личность в увеличении в басу: четверть = такт, центр = четыре такта
    A_aug = ps("E3 C3 D3 F3 E3 D3 F3 E3 G3")
    pt.line("vc", bar(2), A_aug, [4, 4, 4, 4, 16, 4, 4, 4, 4], 76)
    # гармонии по одной на два такта, высоко, пустая середина; прерванные V – vi
    harm = [(2, "C5 E5 G5"), (4, "B4 D5 F5 G5"), (6, "A4 C5 E5"), (8, "A4 C5 E5 G5"),
            (10, "B4 D5 F5 G5"), (12, "A4 C5 E5"), (13, "G4 B4 D5"), (14, "G4 B4 D5 F5"), (15, "C5 E5 G5")]
    for i, (b, notes) in enumerate(harm):
        nb = harm[i + 1][0] if i + 1 < len(harm) else 17
        pt.n("glass", bar(b), (nb - b) * 4, ps(notes), 38)
    pt.n("cb", bar(14), 4, p("G1"), 52)
    pt.n("cb", bar(15), 8, p("C1"), 54)
    pt.n("vc", bar(15), 8, p("C3"), 70)
    # поющая антенна: обертоны над C во флажолетах
    for b, x in ((3, "G5"), (5, "C6"), (7, "E6"), (9, "G6"), (11, "Bb6"), (13, "C7")):
        pt.n("vn2", bar(b), 3, p(x), 34)
    # секста Памяти C5 – A5 во флажолетах скрипки
    pt.n("vn1", bar(6), 1, p("C5"), 38)
    pt.n("vn1", bar(6) + 1, 7, p("A5"), 38)
    # фрагмент Вопроса III – IV – III, кларнет издалека сквозь пэд
    pt.line("cl", bar(8), ps("E5 F5 E5"), [1, 1, 2], 46)
    pt.fam("cl", bar(12), tr(SEED_C, "C"), C_RHY, "незавершённая фраза", 44)
    # R(A) издалека, одноголосно
    pt.line("cel", bar(9), ps("G5 E5 F5 D5 E5 F5 D5 C5 E5"), A_RHY, 40)
    pt.length = bar(17) + 2
    return pt


def part4():
    pt = Part("4. Сводка (G)", "G")
    # шарнир: C как IV соль мажора
    pt.n("pf", bar(1), 4, ps("C3 G3 C4 E4"), 48)
    # органный пункт G и D, гул на тонике
    pt.n("cb", bar(2), bar(19) - bar(2), ps("G1 D2"), 46)
    pt.n("hum", bar(2), bar(19) - bar(2), p("G2"), 36)
    # К3: R(A) у фортепиано на октаву ниже половинными, Личность у виолончели на четверть позже
    s = bar(2)
    pt.line("pfR", s, ps("D4 B3 C4 A3 B3 C4 A3 G3 B3"), [2] * 9, 62)
    pt.line("vc", s + 1, ps("B4 G4 A4 C5 B4 A4 C5 B4 D5"), [2] * 9, 72)
    # чередование I и V над органным пунктом, тихо
    for b, ch in ((2, "G3 B3"), (3, "F#3 A3"), (4, "G3 B3"), (5, "F#3 A3"), (6, "G3 B3")):
        pt.n("vn2", bar(b), 4, ps(ch), 30)
    # побочная доминанта V/vi (B мажор) с прерванным разрешением на C
    pt.n("vn1", bar(7), 4, ps("B3 D#4 F#4 B4"), 46)
    pt.n("va", bar(7), 4, p("F#3"), 44)
    pt.n("vn1", bar(8), 4, ps("C4 E4 G4 C5"), 42)
    pt.n("va", bar(8), 4, p("E3"), 40)
    # Вопрос у кларнета над органным пунктом
    pt.line("cl", bar(9), ps("B4 C5 B4 G4 A4"), C_RHY, 60, "tense")
    # Вопрос развивается: секвенция вверх, напряжённое окончание над органным пунктом, разрешение к каденции
    t = pt.fam("cl", bar(11), tr(SEED_C, "G"), C_RHY, "секвенция", 58, 0, True)
    pt.fam("cl", t + 1, tr(SEED_C, "G"), C_RHY, "напряжённое окончание", 62)
    pt.fam("vc", bar(16), tr(SEED_A, "G"), A_RHY, "разрешающее окончание", 64, -1)
    # электроника: две копии R(A) с разной скоростью, фазы расходятся
    R = ps("D5 B4 C5 A4 B4 C5 A4 G4 B4")
    pt.line("ph1", bar(11), R + R[:5], [2.0] * 14, 44)
    pt.line("ph2", bar(11), R + R[:5], [2.18] * 14, 40)
    # девять ударов колокольчика сдвигаются вместе с фазой
    t = bar(11)
    for k in range(9):
        pt.n("bell", t, 1, p("G5"), 56)
        t += 1.0 + 0.09 * (k + 1)
    # полная каденция на G
    pt.n("pf", bar(18), 4, ps("D2 A2 F#3 C4"), 50)
    pt.n("pf", bar(19), 6, ps("G1 D2 B2 G3 D4"), 48)
    pt.n("vc", bar(19), 6, p("G3"), 62)
    pt.length = bar(20) + 2
    return pt


def part5():
    pt = Part("5. Тоска по графику (D)", "D")
    # шарнир: G как IV ре мажора
    pt.n("pf", bar(1), 4, ps("G2 D3 G3 B3"), 48)
    # фазы в электронике сходятся: сдвиг сокращается до четверти
    R = ps("A4 F#4 G4 E4 F#4 G4 E4 D4 F#4")
    pt.line("ph1", bar(2), R[:4], [2.0] * 4, 42)
    pt.line("ph2", bar(2) + 1.6, R[:4], [1.9] * 4, 38)
    pt.n("hum", bar(2), 8, p("D2"), 34)
    # К3 в ре мажоре (точная транспозиция К3): R(A) 8vb у фортепиано, A у виолончели на четверть позже
    s = bar(4)
    pt.line("pfR", s, ps("A3 F#3 G3 E3 F#3 G3 E3 D3 F#3"), [2] * 9, 62)
    pt.line("vc", s + 1, ps("F#4 D4 E4 G4 F#4 E4 G4 F#4 A4"), [2] * 9, 72)
    # сдвиг исчезает за один такт; К2a: линии синхронны через октаву
    s = bar(10)
    pt.line("vc", s, ps("F#4 D4 E4 G4 F#4 E4 G4 F#4 A4"), [2] * 9, 76)
    pt.line("pfR", s, ps("A3 F#3 G3 E3 F#3 G3 E3 D3 F#3"), [2] * 9, 66)
    # после синхронизации Память только намечена началом, Вопрос секвенцией тянет вверх
    pt.fam("va", bar(12), tr(SEED_B, "D"), B_RHY, "начало", 58)
    pt.fam("cl", bar(13), tr(SEED_C, "D"), C_RHY, "секвенция", 60, 0, True)
    # нисходящий тетрахорд D – C# – B – A в басу ведёт к вершине
    pt.line("cb", bar(11), ps("D2 C#2 B1 A1"), [4] * 4, 60, "rise")
    # КУЛЬМИНАЦИЯ ровно на появлении Сирени: Память целиком у альта, каждая её нота это верхний
    # голос своей гармонии, гармония меняется вместе с мелодией, на сексте B5 максимум
    s = bar(15)
    pt.line("va", s, ps("D5 B5 A5 F#5 E5 D5"), B_RHY, 92, "arch")
    peak = [(0, 1, "D2 A2 F#3 A3 D4", 84), (1, 1, "E2 B2 G3 D4 G4", 96), (2, 1, "G2 B2 G3 D4 G4", 102),
            (3, 1, "E2 B2 G3 C#4 G4", 110), (4, 1, "A2 A3 D4 F#4", 98), (5, 1, "D2 A2 D3 A3 D4", 88),
            (6, 2, "A1 A2 C#3 G3 C#4", 80), (8, 4, "D2 A2 F#3 A3", 66)]
    for o, d, ch, v in peak:
        pt.n("pf", s + o, d, ps(ch), v)
    pt.cc["pf"].append((s, s + 12, "arch"))
    pt.line("vc", s + 1, ps("D4 E4 G4 C#4 D4 F#4 E4 D4"), [1, 1, 1, 1, 1, 1, 2, 4], 80, "arch")
    # сразу pp, девять ударов колокольчика снова в пульс
    pt.n("pf", bar(18), 4, ps("D3 A3 F#4"), 30)
    for k in range(9):
        pt.n("bell", bar(18) + k, 1, p("D6"), 54)
    # конец: ii6 – V7 – I, тоника D
    pt.n("pf", bar(20), 2, ps("G2 E3 B3 E4"), 46)
    pt.n("pf", bar(20) + 2, 2, ps("A2 E3 G3 C#4"), 46)
    pt.n("pf", bar(21), 6, ps("D2 A2 F#3 D4"), 44)
    pt.n("vc", bar(21), 6, p("D3"), 58)
    pt.length = bar(22) + 2
    return pt


def part6():
    pt = Part("6. Пачка в левом кармане (A)", "A")
    # шарнир: D как IV ля мажора
    pt.n("pf", bar(1), 4, ps("D3 A3 D4 F#4"), 46)
    # К1: A у виолончели и R(A) у фортепиано в одном регистре, унисон C#5 на пятой ноте
    s = bar(2)
    pt.line("vc", s, ps("C#5 A4 B4 D5 C#5 B4 D5 C#5 E5"), [2] * 9, 74)
    pt.line("pfR", s, ps("E5 C#5 D5 B4 C#5 D5 B4 A4 C#5"), [2] * 9, 66)
    # гармонизация по одной на половинную: I – vi – ii – V7 – I – ii – V7 – vi – I; тонкий бас общим пульсом
    harm = ["A2", "F#2", "B2", "E2", "A2", "B2", "E2", "F#2", "A2"]
    mids = ["E3 A3", "F#3 A3", "F#3 A3", "D3 G#3", "E3 A3", "F#3 A3", "D3 G#3", "F#3 A3", "E3 A3"]
    for i in range(9):
        pt.n("cb", s + 2 * i, 2, p(harm[i]), 50)
        pt.n("pf", s + 2 * i, 2, ps(mids[i]), 36)
    # гул встроен в тонику
    pt.n("hum", s, 18, p("A1"), 28)
    # коротко Память у альта
    pt.line("va", bar(7), ps("A4 F#5 E5 C#5 B4 A4"), B_RHY, 64)
    # Память отвечает себе разрешающим окончанием под последним Вопросом
    pt.fam("va", bar(10), tr(SEED_B, "A"), B_RHY, "разрешающее окончание", 50, -1)
    pt.n("pf", bar(7), 12, ps("A2 E3"), 30)
    # последний Вопрос у кларнета, последняя нота B4 над тоникой как нона
    pt.line("cl", bar(10), ps("C#5 D5 C#5 A4 B4"), C_RHY, 62, "fade")
    pt.n("pf", bar(10), 8, ps("A2 E3 C#4"), 34)
    # каденция IV – I, финальная вертикаль E5 над C#5
    pt.n("pf", bar(12), 4, ps("D2 A2 F#3 D4"), 40)
    pt.n("pf", bar(13), 8, ps("A1 E2 A2 E3"), 36)
    pt.n("vc", bar(13), 8, p("C#5"), 56)
    pt.n("pfR", bar(13), 8, p("E5"), 50)
    # один удар колокольчика, тишина
    pt.n("bell", bar(15), 4, p("A5"), 60)
    pt.length = bar(16) + 4
    return pt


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
    """Музыкальная модель части n (1..6): все голоса, фразы, аккомпанемент и бас."""
    return (part1, part2, part3, part4, part5, part6)[n - 1]()


def main():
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


if __name__ == "__main__":
    main()
