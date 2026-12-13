#!/usr/bin/env python3
"""Проверка модели против гармонической функции времени H(t) (harmony.py).

Пять областей (сообщение Леонида 7347):
  (а) совместимость мелодических фраз (тем и производных) с H(t): каждый звук аккордовый или обращённый
      неаккордовый, начало и конец фразы аккордовые звуки, напряжённое окончание на доминанте, разрешающее на T;
  (б) голосоведение всех одновременно звучащих голосов попарно: параллельные и встречные квинты и октавы
      (соседние вертикали и через акцентную вертикаль), скрытые квинты и октавы крайних голосов, перекрещивание
      и заход голосов внутри одной фактурной группы, бас H(t) в самом низу на каждой смене аккорда,
      удвоение вводного тона и септимы, монофония каждой линии;
  (в) гармоническая функция каждого диссонанса: проходящий, вспомогательный, задержание (приготовлено,
      разрешено шагом вниз), апподжиатура, камбиата, неполная вспомогательная, предъём, органный пункт;
      септима не доминантового аккорда приготовлена или взята шагом;
  (г) разрешение вводных тонов (на полутон вверх в цель) и септим (шагом вниз в звук следующего аккорда);
  (д) целостность формы: H(t) без дыр от 0, конец на тактовой черте, ступени согласованы с буквенными
      обозначениями, каденции на своих местах и своего типа, тоника в конце, шарнир IV между частями,
      все ноты внутри H(t), темы на месте нота в ноту, план первой части ровно по Леониду.
Голоса берутся из модели после санитайзера, которая нота в ноту совпадает с MIDI (проверяет verify_music.py).
"""
import harmony as H

EPS = 1e-6

LEONID_PART1 = [("Bb", "I"), ("Gm", "vi"), ("Cm", "ii"), ("F7", "V7"), ("Bb/D", "I6"), ("Eb", "IV"),
                ("Am7b5", "viiø7"), ("D7", "V/vi"), ("Gm", "vi"), ("Cm7", "ii7"), ("F7", "V7"), ("Bb", "I")]
# Форма первой части (сообщение 7365): прелюдия 32-40 тактов из двух периодов, каждый ровно по плану Леонида.
# Период 1 не растянут: его доли те же, что в исходных 16 тактах; период 2 это вариация, а не копия.
LEONID_PART1_BEATS = [12, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 12]
LEONID_PART1_CADENCES = {3: "HC", 7: "HC/vi", 11: "PAC"}
PART1_BARS = (32, 40)

# Тематический материал по файлам 06 и 07: (часть, высоты подряд в одной линии)
MATERIAL = {
    1: [("Память B", "Bb4 G5 F5 D5 C5 Bb4"), ("Вопрос C", "D5 Eb5 D5 Bb4 C5"),
        ("Личность A: начало и центр", "D4 Bb3 C4 Eb4 D4"), ("Личность A: конец", "C4 Eb4 D4 F4")],
    2: [("Личность A", "A4 F4 G4 Bb4 A4 G4 Bb4 A4 C5"), ("R(A)", "C5 A4 Bb4 G4 A4 Bb4 G4 F4 A4"),
        ("T(R(A))", "G4 E4 F4 D4 E4 F4 D4 C4 E4")],
    3: [("Личность A в увеличении", "E3 C3 D3 F3 E3 D3 F3 E3 G3")],
    4: [("R(A) К3", "D4 B3 C4 A3 B3 C4 A3 G3 B3"), ("Личность A К3", "B4 G4 A4 C5 B4 A4 C5 B4 D5"),
        ("Вопрос C", "B4 C5 B4 G4 A4")],
    5: [("R(A) К3", "A3 F#3 G3 E3 F#3 G3 E3 D3 F#3"), ("Личность A К3", "F#4 D4 E4 G4 F#4 E4 G4 F#4 A4"),
        ("Память B", "D5 B5 A5 F#5 E5 D5")],
    6: [("Личность A К1", "C#5 A4 B4 D5 C#5 B4 D5 C#5 E5"), ("R(A) К1", "E5 C#5 D5 B4 C#5 D5 B4 A4 C#5"),
        ("Память B", "A4 F#5 E5 C#5 B4 A4"), ("Вопрос C", "C#5 D5 C#5 A4 B4")],
}

LETTER = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def pitch(name):
    letter, rest = name[0], name[1:]
    acc = 0
    while rest and rest[0] in "#b":
        acc += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    return 12 * (int(rest) + 1) + LETTER[letter] + acc


def where(t):
    return f"такт {int(t // 4) + 1}, доля {t % 4 + 1:g}"


class Report:
    def __init__(self, title):
        self.title = title
        self.errors = {k: [] for k in "абвгд"}
        self.stats = {k: {} for k in "абвгд"}

    def err(self, area, msg):
        self.errors[area].append(msg)

    def count(self, area, key, n=1):
        self.stats[area][key] = self.stats[area].get(key, 0) + n


def model_lines(pt):
    lines = {}
    for tr, notes in pt.ev.items():
        for s, d, x, _v, lid in notes:
            lines.setdefault(lid, []).append((s, d, x))
    return {k: sorted(v) for k, v in lines.items()}


def effective(pt, lid, notes):
    """(старт, конец звучания, высота): аккомпанемент мыслится выдержанным до своей следующей атаки внутри
    аккорда (фигурация это скрытые голоса), остальные голоса звучат свою длительность."""
    role = pt.roles.get(lid, "line")
    tl = pt.harmony
    out = []
    for i, (s, d, x) in enumerate(notes):
        e = s + d
        if role in ("accomp", "bass"):
            ch = tl.at(s)
            nxt = notes[i + 1][0] if i + 1 < len(notes) else None
            lim = ch.end if ch else e
            if nxt is not None:
                lim = min(lim, nxt)
            e = max(e, lim)
        if i + 1 < len(notes):
            e = min(e, notes[i + 1][0]) if notes[i + 1][0] < e else e
        out.append((s, e, x))
    return out


def sounding(ev, t):
    cur = None
    for s, e, x in ev:
        if s <= t + EPS and t < e - 0.05:
            cur = x
    return cur


def check_part(pt, n, prev_pt=None):
    rep = Report(pt.title)
    tl = pt.harmony
    lines = model_lines(pt)
    eff = {lid: effective(pt, lid, ns) for lid, ns in lines.items()}
    roles = pt.roles

    # (д) форма и сама H(t)
    if abs(tl.start) > EPS:
        rep.err("д", f"H(t) начинается не с 0, а с {tl.start}")
    for a, b in zip(tl.chords, tl.chords[1:]):
        if abs(a.end - b.start) > EPS:
            rep.err("д", f"дыра или наложение в H(t) между {a.symbol} и {b.symbol} ({where(a.end)})")
    for ch in tl.chords:
        for prob in H.roman_matches(ch):
            rep.err("д", f"{where(ch.start)}: {prob}")
        if abs(ch.start * 2 - round(ch.start * 2)) > EPS:
            rep.err("д", f"{ch.symbol} начинается вне сетки долей ({ch.start})")
    rep.count("д", "аккордов H(t)", len(tl.chords))
    if abs(tl.end % 4.0) > EPS:
        rep.err("д", f"H(t) кончается не на тактовой черте: {tl.end} долей")
    if abs(pt.length - (tl.end + pt.tail)) > EPS:
        rep.err("д", f"длина части {pt.length} не равна H(t) {tl.end} + хвост {pt.tail}")
    last = tl.chords[-1]
    if not (last.root == tl.tonic and last.bass == tl.tonic and last.function == "T" and last.cadence):
        rep.err("д", f"последний аккорд {last.symbol} не тоника в основном виде с каденцией")
    if prev_pt is not None:
        first = tl.chords[0]
        if not (first.root == prev_pt.harmony.tonic and first.roman == "IV"):
            rep.err("д", f"шарнир: первый аккорд {first.symbol} {first.roman} не тоника предыдущей части как IV")
        else:
            rep.count("д", "шарнир IV")
    if n == 1:
        got = [(c.symbol, c.label) for c in tl.chords]
        k = len(LEONID_PART1)
        if got != LEONID_PART1 * 2:
            rep.err("д", f"первая часть не два периода по плану Леонида: {got}")
        else:
            rep.count("д", "план Леонида, аккордов", len(got))
            rep.count("д", "периодов по плану Леонида", 2)
        bars = tl.end / 4.0
        if not (PART1_BARS[0] <= bars <= PART1_BARS[1]):
            rep.err("д", f"первая часть {bars:g} тактов, нужна прелюдия {PART1_BARS[0]}-{PART1_BARS[1]} тактов")
        else:
            rep.count("д", "тактов прелюдии", int(bars))
        p1 = tl.chords[:k]
        if [c.dur for c in p1] != LEONID_PART1_BEATS:
            rep.err("д", f"период 1 изменён по длительностям: {[c.dur for c in p1]}")
        p2_start = p1[-1].end if len(p1) == k else 0.0
        if abs(p2_start - 64.0) > EPS:
            rep.err("д", f"период 2 начинается не с такта 17, а в {where(p2_start)}")
        for off in (0, k):
            for i, cad in LEONID_PART1_CADENCES.items():
                if off + i < len(tl.chords) and tl.chords[off + i].cadence != cad:
                    rep.err("д", f"период {1 + off // k}: на {tl.chords[off + i].symbol} нет каденции {cad}")
        # период 2 вариация, а не копия первого: мелодические линии второго периода не повторяют первый
        def mel(a, b):
            return sorted((round(s - a, 3), x) for lid, ns in lines.items() if roles.get(lid) == "melody"
                          for s, _d, x in ns if a - EPS <= s < b - EPS)
        m1, m2 = mel(0.0, p2_start), mel(p2_start, tl.end)
        same = len(set(m1) & set(m2))
        if not m2 or same * 2 > len(m2):
            rep.err("д", f"период 2 повторяет период 1 ({same} из {len(m2)} мелодических звуков на тех же местах)")
        else:
            rep.count("д", "мелодических звуков периода 2 новых", len(m2) - same)
    for c in tl.chords:
        if not c.cadence:
            continue
        nx = tl.next(c)
        pv = tl.prev(c)
        end_ok = nx is None or nx.phrase != c.phrase or True
        if c.cadence.startswith("HC"):
            ok = c.is_dominant
        elif c.cadence in ("PAC", "AC"):
            ok = pv is not None and pv.is_dominant and pv.root == (c.root + 7) % 12 and pv.bass == pv.root \
                and c.bass == c.root == c.local_tonic
            if c.cadence == "PAC" and ok:
                # верхний голос приходит на тонику над тоникой каденции
                tops = []
                for t in sorted({c.start} | {s for e in eff.values() for s, _e, _x in e if c.start <= s < c.end}):
                    snd = [sounding(e, t) for lid, e in eff.items() if roles.get(lid) not in ("pedal", "bell")]
                    snd = [x for x in snd if x is not None]
                    if snd:
                        tops.append(max(snd))
                ok = bool(tops) and tops[-1] % 12 == c.tonic
        elif c.cadence == "PC":
            ok = pv is not None and pv.function == "S" and c.function == "T"
        elif c.cadence == "DC":
            ok = pv is not None and pv.is_dominant and c.root != pv.target
        else:
            ok = False
        if not ok:
            rep.err("д", f"{where(c.start)}: каденция {c.cadence} на {c.symbol} не такого типа")
        else:
            rep.count("д", f"каденция {c.cadence}")
        if c.cadence and abs(c.start % 2.0) > EPS:
            rep.err("д", f"{where(c.start)}: каденция не на сильной доле")
    for lid, ns in lines.items():
        for s, d, x in ns:
            if s < -EPS or s >= tl.end - EPS:
                rep.err("д", f"{lid}: нота {x} в {s} вне H(t)")
            if s + d > pt.length + EPS:
                rep.err("д", f"{lid}: нота {x} выходит за конец части")
    for name, text in MATERIAL.get(n, []):
        want = [pitch(t) for t in text.split()]
        found = any(any([x for _s, _d, x in ns][i:i + len(want)] == want for i in range(len(ns))) for ns in lines.values())
        if not found:
            rep.err("д", f"тема «{name}» ({text}) не найдена нота в ноту")
        else:
            rep.count("д", "тем на месте")

    # (в) функция каждого звука, (а) по фразам
    labels = {}
    for lid, ns in lines.items():
        role = roles.get(lid, "line")
        for i in range(len(ns)):
            res = H.classify(tl, ns, i, "pedal" if role == "pedal" else "line")
            labels[(lid, i)] = res
            for ch, lab in res:
                if lab is None:
                    rep.err("в", f"{lid}: {H.pc_name(ns[i][2], tl.tonic)}{ns[i][2] // 12 - 1} в {where(max(ns[i][0], ch.start))} "
                                 f"над {ch.symbol}: необъяснённый диссонанс")
                elif lab in "1357":
                    rep.count("в", "аккордовых звуков")
                else:
                    rep.count("в", lab)
            s, d, x = ns[i]
            ch = tl.at(s)
            if role != "pedal" and ch is not None and ch.seventh is not None and x % 12 == ch.seventh \
                    and not ch.is_dominant and abs(ch.start - s) < 2.0:
                prev, _n = H.neighbours(ns, i)
                if role in ("accomp", "bass") and i:
                    prev = ns[i - 1]
                if not (prev is not None and (prev[2] == x or H.is_step(prev[2], x))):
                    rep.err("в", f"{lid}: септима {ch.symbol} в {where(s)} не приготовлена и не взята шагом")
                else:
                    rep.count("в", "септима приготовлена или взята шагом")
    for ph in pt.phrases:
        ns = lines[ph["line"]]
        idx = [i for i, (s, _d, _x) in enumerate(ns) if ph["start"] - EPS <= s < ph["end"] - EPS]
        bad = [i for i in idx if any(lab is None for _c, lab in labels[(ph["line"], i)])]
        nm = f"{ph['line']} «{ph['name']}» ({where(ph['start'])})"
        if bad:
            rep.err("а", f"{nm}: несовместимых с H(t) звуков {len(bad)}")
        for i, pos in ((idx[0], "начало"), (idx[-1], "конец")) if idx else ():
            ch = tl.at(ns[i][0])
            if ch is None or not ch.has(ns[i][2]):
                rep.err("а", f"{nm}: {pos} фразы не аккордовый звук")
        if ph["name"] == "напряжённое окончание":
            ch = tl.at(ns[idx[-1]][0])
            if not ch.is_dominant:
                rep.err("а", f"{nm}: напряжённое окончание не на доминанте")
        if ph["name"] == "разрешающее окончание":
            ch = tl.at(ns[idx[-1]][0])
            if ch.function != "T" or ns[idx[-1]][2] % 12 != ch.local_tonic:
                rep.err("а", f"{nm}: разрешающее окончание не на тонике")
        rep.count("а", f"фраз ({ph['kind']})")

    # (г) разрешение вводных тонов и септим на каждой смене аккорда
    for ca, cb in zip(tl.chords, tl.chords[1:]):
        if (ca.root, ca.quality) == (cb.root, cb.quality):
            continue
        for lid, ns in lines.items():
            if roles.get(lid) == "pedal":
                continue
            inside = [i for i, (s, d, x) in enumerate(ns) if s < cb.start - EPS and s + d > ca.start + EPS]
            if not inside:
                continue
            i = inside[-1]
            s, d, x = ns[i]
            ev_end = eff[lid][i][1]
            if cb.start - ev_end > H.CONNECT:
                continue
            nxt = ns[i + 1] if i + 1 < len(ns) and ns[i + 1][0] - ev_end <= H.CONNECT else None
            if roles.get(lid) in ("accomp", "bass") and i + 1 < len(ns) and ns[i + 1][0] < cb.end:
                nxt = ns[i + 1]
            held = s + d > cb.start + 0.1
            if ca.leading is not None and x % 12 == ca.leading and cb.has(ca.target):
                if nxt is not None and nxt[2] - x == 1 and (not held or True):
                    rep.count("г", f"вводный {H.pc_name(x, tl.tonic)}→{H.pc_name(nxt[2], tl.tonic)}")
                else:
                    rep.err("г", f"{lid}: вводный тон {H.pc_name(x, tl.tonic)} в {ca.symbol}→{cb.symbol} "
                                 f"({where(cb.start)}) не разрешён в {H.pc_name(ca.target, tl.tonic)}")
            if ca.seventh is not None and x % 12 == ca.seventh:
                if nxt is not None and 1 <= x - nxt[2] <= 2 and cb.has(nxt[2]) and nxt[0] < cb.end:
                    rep.count("г", f"септима {H.pc_name(x, tl.tonic)}→{H.pc_name(nxt[2], tl.tonic)}")
                else:
                    rep.err("г", f"{lid}: септима {H.pc_name(x, tl.tonic)} в {ca.symbol}→{cb.symbol} "
                                 f"({where(cb.start)}) не разрешена шагом вниз")

    # (б) голосоведение
    for lid, ns in lines.items():
        for a, b in zip(ns, ns[1:]):
            if b[0] < a[0] + a[1] - 0.06:
                rep.err("б", f"{lid}: линия не одноголосна в {where(b[0])}")
    ids = sorted(lid for lid in lines if roles.get(lid) != "pedal")
    pairs = 0
    for i, la in enumerate(ids):
        for lb in ids[i + 1:]:
            ea, eb = eff[la], eff[lb]
            pairs += 1
            for t0, t1, kind, how in H.pair_parallels(ea, eb):
                rep.err("б", f"{la} и {lb}: {how} {kind} {where(t0)} → {where(t1)}")
    rep.count("б", "пар голосов проверено", pairs)
    times = sorted({s for ev in eff.values() for s, _e, _x in ev} | {c.start for c in tl.chords})
    prev = None
    for t in times:
        ch = tl.at(t)
        if ch is None:
            continue
        snd = [(sounding(eff[lid], t), lid) for lid in lines]
        snd = [(x, lid) for x, lid in snd if x is not None]
        nonped = [(x, lid) for x, lid in snd if roles.get(lid) != "pedal"]
        pedal_on = any(roles.get(lid) == "pedal" for _x, lid in snd)
        for tend, nm in ((ch.leading, "вводного тона"), (ch.seventh, "септимы")):
            if tend is None:
                continue
            who = [lid for x, lid in nonped if x % 12 == tend]
            if len(who) > 1:
                rep.err("б", f"{where(t)} {ch.symbol}: удвоение {nm} {H.pc_name(tend, tl.tonic)} ({', '.join(who)})")
        if nonped and abs(t - ch.start) < EPS and not pedal_on:
            low = min(nonped)
            if low[0] % 12 != ch.bass:
                rep.err("б", f"{where(t)} {ch.symbol}: самый низкий голос {low[1]} ({H.pc_name(low[0], tl.tonic)}) "
                             f"не бас H(t) {H.pc_name(ch.bass, tl.tonic)}")
            else:
                rep.count("б", "бас H(t) внизу на смене аккорда")
        groups = {}
        for x, lid in nonped:
            if lid in pt.groups:
                g, k = pt.groups[lid]
                groups.setdefault(g, []).append((k, x, lid))
        for g, mem in groups.items():
            mem.sort()
            for (k1, x1, l1), (k2, x2, l2) in zip(mem, mem[1:]):
                if x1 >= x2:
                    rep.err("б", f"{where(t)}: перекрещивание {l1} и {l2} в группе {g}")
        if nonped and prev is not None:
            pt_, pnon = prev
            lowa, lowb = min(pnon), min(nonped)
            topa, topb = max(pnon), max(nonped)
            if lowa[1] == lowb[1] and topa[1] == topb[1] and lowa[1] != topa[1] and not pedal_on:
                da, db = lowb[0] - lowa[0], topb[0] - topa[0]
                if da * db > 0 and (topb[0] - lowb[0]) % 12 in (0, 7) and abs(db) > 2 \
                        and (topa[0] - lowa[0]) % 12 != (topb[0] - lowb[0]) % 12:
                    rep.err("б", f"{where(t)}: скрытые {'октавы' if (topb[0] - lowb[0]) % 12 == 0 else 'квинты'} "
                                 f"крайних голосов {lowb[1]} и {topb[1]}")
        prev = (t, nonped)
    return rep
