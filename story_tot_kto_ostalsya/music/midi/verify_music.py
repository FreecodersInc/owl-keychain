#!/usr/bin/env python3
"""Проверка черновиков MIDI: python3 verify_music.py

1. Ни один голос модели не потерян между моделью и дорожками (режимы DRAFT_PIANO и FULL).
2. Нет пересечений нот одной высоты на одном канале во всех семи файлах, канал 9 не занят.
3. Контрапункт К1, К2a, К3, К4: параллельные квинты и октавы, подготовленные задержания, унисон C#5 К1.
4. CC11 Expression на каждой дорожке, плавность дуг; программа 0 только в режиме DRAFT_PIANO.
"""
import struct
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate as g  # noqa: E402

FILES = ["0_syuita_celikom.mid", "1_devyat_vechera_Bb.mid", "2_spravka_v_treh_ekzemplyarah_F.mid",
         "3_tyazhelyi_C.mid", "4_svodka_G.mid", "5_toska_po_grafiku_D.mid", "6_pachka_v_levom_karmane_A.mid"]
fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print("FAIL:", msg)


def rd_vlq(b, i):
    v = 0
    while True:
        c = b[i]
        i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            return v, i


def parse(path):
    b = Path(path).read_bytes()
    ntr = struct.unpack(">H", b[10:12])[0]
    i, tracks = 14, []
    for _ in range(ntr):
        ln = struct.unpack(">I", b[i + 4:i + 8])[0]
        d, i = b[i + 8:i + 8 + ln], i + 8 + ln
        t, j, tick, run, tr = 0, 0, 0, 0, {"name": "", "ev": []}
        while j < len(d):
            dt, j = rd_vlq(d, j)
            tick += dt
            st = d[j]
            if st == 0xFF:
                ty = d[j + 1]
                ln2, j = rd_vlq(d, j + 2)
                if ty == 3:
                    tr["name"] = d[j:j + ln2].decode("utf-8")
                j += ln2
                continue
            if st & 0x80:
                run = st
                j += 1
            n = 1 if run & 0xF0 in (0xC0, 0xD0) else 2
            tr["ev"].append((tick, run, tuple(d[j:j + n])))
            j += n
        tracks.append(tr)
    return tracks


def midi_stats(path, expect_prog0, label):
    tracks = parse(path)[1:]
    notes_per_track, overlaps = [], 0
    for tr in tracks:
        chs = {e[1] & 0x0F for e in tr["ev"]}
        check(len(chs) == 1 and 9 not in chs, f"{label}: {tr['name']}: каналы {chs}")
        active, cnt = {}, 0
        for tick, st, a in sorted(tr["ev"], key=lambda e: (e[0], 0 if (e[1] & 0xF0 == 0x80 or (e[1] & 0xF0 == 0x90 and e[2][1] == 0)) else 1)):
            k = st & 0xF0
            if k == 0x90 and a[1] > 0:
                cnt += 1
                if active.get(a[0]):
                    overlaps += 1
                active[a[0]] = 1
            elif k == 0x80 or (k == 0x90 and a[1] == 0):
                active[a[0]] = 0
        progs = {a[0] for _t, st, a in tr["ev"] if st & 0xF0 == 0xC0}
        if expect_prog0:
            check(progs == {0}, f"{label}: {tr['name']}: программы {progs}")
        cc = [(t, a[1]) for t, st, a in tr["ev"] if st & 0xF0 == 0xB0 and a[0] == 11]
        check(len(cc) > 3, f"{label}: {tr['name']}: нет CC11")
        # плавность: шаг внутри дуги (соседние CC11 ближе 0.5 доли)
        step = max([abs(b2 - b1) for (t1, b1), (t2, b2) in zip(cc, cc[1:]) if t2 - t1 <= g.TPQ // 2 and t2 > t1] or [0])
        check(step <= 16, f"{label}: {tr['name']}: резкий шаг CC11 {step}")
        notes_per_track.append((tr["name"], cnt, step))
    check(overlaps == 0, f"{label}: пересечений одной высоты {overlaps}")
    return notes_per_track, overlaps


def sounding(notes, t):
    cur = None
    for s0, d0, x, _v in sorted(notes):
        if s0 <= t + 1e-9 and t < s0 + d0 + 0.05:
            cur = (s0, x)
    return cur


def win(pt, voice, a, b):
    return [n for n in pt.ev[voice] if a - 1e-6 <= n[0] < b]


def counterpoint(label, A, B):
    """Срезы в моменты атак обоих голосов, параллели P5 и P8, диссонансы и их подготовка."""
    times = sorted({n[0] for n in A} | {n[0] for n in B})
    sl = []
    for t in times:
        a, b = sounding(A, t), sounding(B, t)
        if a and b:
            sl.append((t, a, b))
    par = 0
    for (t0, a0, b0), (t1, a1, b1) in zip(sl, sl[1:]):
        if a0[1] != a1[1] and b0[1] != b1[1] and (a1[1] - a0[1] > 0) == (b1[1] - b0[1] > 0):
            i0, i1 = abs(a0[1] - b0[1]) % 12, abs(a1[1] - b1[1]) % 12
            if i0 == i1 and i0 in (0, 7):
                par += 1
                print(f"  параллель {label} в {t1}: {i1}")
    dis, bad = 0, 0
    for k, (t, a, b) in enumerate(sl):
        iv = abs(a[1] - b[1]) % 12
        if iv in (1, 2, 5, 10, 11) and t % 2 < 1e-6:
            dis += 1
            ok = False
            if k and k + 1 < len(sl):
                _t0, a0, b0 = sl[k - 1]
                _t2, a2, b2 = sl[k + 1]
                for held, other, held0, other0, held2, other2 in ((a, b, a0, b0, a2, b2), (b, a, b0, a0, b2, a2)):
                    prep = held0[1] == held[1] and abs(held0[1] - other0[1]) % 12 in (0, 3, 4, 7, 8, 9)
                    res = other2[1] == other[1] and 1 <= held[1] - held2[1] <= 2
                    ok = ok or (prep and res)
            if not ok:
                bad += 1
                print(f"  неподготовленный диссонанс {label} в {t}: {a[1]} {b[1]}")
    print(f"  {label}: срезов {len(sl)}, параллелей P5/P8 {par}, диссонансов на сильных {dis}, неподготовленных {bad}")
    return par, dis, bad


def main():
    parts = [g.build_movement_model(n) for n in range(1, 7)]
    model_voices = {k for pt in parts for k in pt.ev if pt.ev[k]}
    print(f"Голосов в модели с нотами: {len(model_voices)} из {len(g.MODEL_VOICES)}: {sorted(model_voices)}")
    # 1-2, 4: готовые файлы (DRAFT_PIANO) и полная оркестровка во временную папку
    total_overlaps = 0
    for label, folder, prog0 in (("DRAFT_PIANO", HERE, True), ("FULL", None, False)):
        if folder is None:
            tmp = Path(tempfile.mkdtemp())
            ps = [g.build_movement_model(n) for n in range(1, 7)]
            for pt, f in zip(ps, FILES[1:]):
                g.write_midi(tmp / f, [pt], g.ORCHESTRATION_FULL)
            g.write_midi(tmp / FILES[0], ps, g.ORCHESTRATION_FULL)
            folder = tmp
        for f in FILES:
            stats, ov = midi_stats(folder / f, prog0, f"{label}/{f}")
            total_overlaps += ov
            names = {n for n, _c, _s in stats}
            order = [0] + list(range(1, 7))
            if f == FILES[0]:
                want = {g.ORCHESTRATION_FULL[k][2] for k in model_voices}
            else:
                pt = parts[FILES.index(f) - 1]
                want = {g.ORCHESTRATION_FULL[k][2] for k in pt.ev if pt.ev[k]}
            check(names == want, f"{label}/{f}: дорожки {sorted(names ^ want)}")
            if f == FILES[0]:
                print(f"{label}/{f}: дорожек {len(stats)}, максимальный шаг CC11 {max(s for _n, _c, s in stats)}")
    print(f"Пересечений одной высоты на канале во всех файлах (оба режима): {total_overlaps}")
    # нот в модели и в файле
    for pt, f in zip(parts, FILES[1:]):
        n_model = sum(len(v) for v in pt.ev.values())
        n_file = sum(c for _n, c, _s in midi_stats(HERE / f, True, f"count/{f}")[0])
        check(n_model == n_file, f"{f}: нот в модели {n_model}, в файле {n_file}")
    # 3: контрапункт
    p2, p4, p5, p6 = parts[1], parts[3], parts[4], parts[5]
    print("Контрапункт:")
    res = []
    s = g.bar(2)
    res.append(counterpoint("К1 (часть 6)", win(p6, "vc", s, s + 18), win(p6, "pfR", s, s + 18)))
    vc6, r6 = win(p6, "vc", s, s + 18), win(p6, "pfR", s, s + 18)
    check(vc6[4][2] == g.p("C#5") and r6[4][2] == g.p("C#5") and abs(vc6[4][0] - r6[4][0]) < 1e-6,
          "К1: унисон C#5 на пятой ноте")
    print(f"  К1 унисон C#5 на пятой ноте: {vc6[4][2] == r6[4][2] == g.p('C#5')}, одновременно: {vc6[4][0] == r6[4][0]}")
    s = g.bar(2)
    res.append(counterpoint("К3 (часть 4)", win(p4, "vc", s, s + 20), win(p4, "pfR", s, s + 20)))
    s = g.bar(4)
    res.append(counterpoint("К3 (часть 5)", win(p5, "vc", s, s + 20), win(p5, "pfR", s, s + 20)))
    s = g.bar(10)
    res.append(counterpoint("К2a (часть 5)", win(p5, "vc", s, s + 18), win(p5, "pfR", s, s + 18)))
    cel1, echo1 = sorted(p2.ev["cel"])[:9], sorted(p2.ev["echo"])[:9]  # первое проведение канона, как в таблице К4
    res.append(counterpoint("К4 (часть 2, канон R(A) и T(R(A)))", cel1, echo1))
    print("  каноническая пара: каждая нота эха ровно на 5 полутонов ниже:", all(a[2] - b[2] == 5 for a, b in zip(cel1, echo1)))
    check(all(r[0] == 0 for r in res), "параллели в К1/К2a/К3/К4")
    check(all(r[2] == 0 for r in res), "неподготовленные диссонансы в К1/К2a/К3/К4")
    # задержание 4-3 над V в части 1: Bb3 приготовлена в такте 14, звучит в 15, разрешается в A3
    pf = p1 = parts[0].ev["pf"]
    prep = any(abs(x[0] - g.bar(14)) < 2.01 and x[2] == g.p("Bb3") and x[0] + x[1] > g.bar(15) - 0.1 or
               (g.bar(14) <= x[0] < g.bar(15) and x[2] == g.p("Bb3")) for x in p1)
    sus = any(abs(x[0] - g.bar(15)) < 1e-6 and x[2] == g.p("Bb3") for x in p1)
    res34 = any(abs(x[0] - (g.bar(15) + 2)) < 1e-6 and x[2] == g.p("A3") for x in p1)
    check(prep and sus and res34, "задержание 4-3 в части 1")
    print(f"  задержание 4–3 в части 1 (приготовлено, звучит, разрешено): {prep and sus and res34}")
    print("ИТОГ:", "ОК, ошибок 0" if not fails else f"ОШИБОК {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
