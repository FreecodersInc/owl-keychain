#!/usr/bin/env python3
"""Проверка черновиков MIDI: python3 verify_music.py

1. Модель против гармонической функции времени H(t), все пять областей (validate_harmony.py):
   (а) мелодические фразы и H(t), (б) голосоведение всех одновременно звучащих голосов,
   (в) функция каждого диссонанса, (г) разрешение вводных тонов и септим, (д) целостность формы.
2. Оркестровка только отображает модель: каждая нота модели (старт, высота, сила) есть в MIDI на своей
   дорожке и лишних нот нет, в режимах DRAFT_PIANO и FULL, во всех семи файлах.
3. Нет пересечений нот одной высоты на одном канале, канал 9 не занят, К1: унисон C#5 на пятой ноте.
4. CC11 Expression на каждой дорожке, плавность дуг; программа 0 только в режиме DRAFT_PIANO.
Код возврата 1, если есть хотя бы одна ошибка.
"""
import struct
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate as g  # noqa: E402
import validate_harmony as vh  # noqa: E402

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


def notes_by_track(path):
    """{имя дорожки: отсортированный список (тик атаки, высота, сила)}."""
    out = {}
    for tr in parse(path)[1:]:
        out[tr["name"]] = sorted((t, a[0], a[1]) for t, st, a in tr["ev"] if st & 0xF0 == 0x90 and a[1] > 0)
    return out


def expected_notes(parts, orch):
    out, off = {}, 0.0
    for pt in parts:
        for k, notes in pt.ev.items():
            for s, _d, x, v, *_r in notes:
                out.setdefault(orch[k][2], []).append((int(round((off + s) * g.TPQ)), x, v))
        off += pt.length + 2.0
    return {k: sorted(v) for k, v in out.items()}


def main():
    parts = [g.build_movement_model(n) for n in range(1, 7)]
    for pt in parts:
        g.sanitize_model(pt)
    # 1: H(t), пять областей
    print("Гармоническая функция времени H(t), пять областей:")
    total_err = 0
    for n, pt in enumerate(parts, 1):
        rep = vh.check_part(pt, n, parts[n - 2] if n > 1 else None)
        e = sum(len(v) for v in rep.errors.values())
        total_err += e
        stats = "; ".join(f"{a}: " + ", ".join(f"{k} {c}" for k, c in rep.stats[a].items()) for a in "абвгд"
                          if rep.stats[a])
        print(f"  часть {n}: аккордов {len(pt.harmony.chords)}, ошибок {e} ("
              + ", ".join(f"{a} {len(rep.errors[a])}" for a in "абвгд") + ")")
        print(f"    {stats}")
        for a in "абвгд":
            for m in rep.errors[a]:
                check(False, f"часть {n} ({a}) {m}")
    print(f"  ошибок композиции всего: {total_err}")
    model_voices = {k for pt in parts for k in pt.ev if pt.ev[k]}
    print(f"Голосов в модели с нотами: {len(model_voices)} из {len(g.MODEL_VOICES)}")
    # 2-4: готовые файлы (DRAFT_PIANO) и полная оркестровка во временную папку
    total_overlaps = 0
    for label, folder, prog0, orch in (("DRAFT_PIANO", HERE, True, g.ORCHESTRATION_DRAFT_PIANO),
                                       ("FULL", None, False, g.ORCHESTRATION_FULL)):
        if folder is None:
            tmp = Path(tempfile.mkdtemp())
            ps = [g.build_movement_model(n) for n in range(1, 7)]
            for pt, f in zip(ps, FILES[1:]):
                g.write_midi(tmp / f, [pt], g.ORCHESTRATION_FULL)
            g.write_midi(tmp / FILES[0], ps, g.ORCHESTRATION_FULL)
            folder = tmp
        equal = 0
        for f in FILES:
            stats, ov = midi_stats(folder / f, prog0, f"{label}/{f}")
            total_overlaps += ov
            sel = parts if f == FILES[0] else [parts[FILES.index(f) - 1]]
            want, got = expected_notes(sel, orch), notes_by_track(folder / f)
            for name in sorted(set(want) | set(got)):
                w, h = want.get(name, []), got.get(name, [])
                if w == h:
                    equal += 1
                else:
                    miss = len([x for x in w if x not in h])
                    extra = len([x for x in h if x not in w])
                    check(False, f"{label}/{f}: дорожка {name}: модель {len(w)} нот, MIDI {len(h)}, "
                                 f"нет в MIDI {miss}, лишних {extra}")
            if f == FILES[0]:
                print(f"{label}/{f}: дорожек {len(stats)}, нот {sum(c for _n, c, _s in stats)}, "
                      f"максимальный шаг CC11 {max(s for _n, c, s in stats)}")
        print(f"{label}: дорожек, совпавших с моделью нота в ноту: {equal}")
    print(f"Пересечений одной высоты на канале во всех файлах (оба режима): {total_overlaps}")
    # К1: унисон C#5 на пятой ноте виолончели и R(A)
    p6 = parts[5]
    lines6 = [n for v in p6.ev.values() for n in v]
    vc6 = sorted(n for n in lines6 if n[4] == "vc" and n[0] < 22)
    r6 = sorted(n for n in lines6 if n[4] == "pfR" and n[0] < 22)
    ok = vc6[4][2] == g.p("C#5") == r6[4][2] and abs(vc6[4][0] - r6[4][0]) < 1e-6
    check(ok, "К1: унисон C#5 на пятой ноте")
    print(f"К1 унисон C#5 на пятой ноте, одновременно: {ok}")
    print("ИТОГ:", "ОК, ошибок 0" if not fails else f"ОШИБОК {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
