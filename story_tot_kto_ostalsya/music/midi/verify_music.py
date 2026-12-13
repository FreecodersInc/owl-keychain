#!/usr/bin/env python3
"""Проверка черновиков MIDI: python3 verify_music.py

1. Модель против гармонической функции времени H(t), все пять областей (validate_harmony.py):
   (а) мелодические фразы и H(t), (б) голосоведение всех одновременно звучащих голосов,
   (в) функция каждого диссонанса, (г) разрешение вводных тонов и септим, (д) целостность формы.
2. Оркестровка только отображает модель: каждая нота модели (старт, высота, сила) есть в MIDI на своей
   дорожке и лишних нот нет, в режимах DRAFT_PIANO и FULL, во всех семи файлах частей и сюиты.
3. Нет пересечений нот одной высоты на одном канале, канал 9 не занят, К1: унисон C#5 на пятой ноте.
4. CC11 Expression на каждой дорожке, плавность дуг; программа 0 только в режиме DRAFT_PIANO.
5. Три сборки всех шести частей без искусственных пауз (0_garmoniya_polotno.mid, 0_melodiya_vse_chasti.mid,
   0_sborka_dlya_orkestrovki.mid): маркеры частей стоят ровно на конце H(t) предыдущей части (стык
   через удержание тоники, без хвоста и зазора), на каждом стыке маркер удержания, удержанные ноты
   тоники предыдущей части звучат через стык без переартикуляции до конца первого аккорда (IV) следующей,
   на полотне через стык тянутся все четыре голоса и на стыке нет новых атак, ключевые знаки, темп и размер каждой части на её начале, нота в ноту
   совпадение со своим слоем модели (полотно H(t), мелодический слой, все голоса модели), в полотне
   бас аккорда в басу и все звуки аккорда, в мелодии нет нот аккомпанемента, баса, пунктов и колокольчика.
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


def parse(path, metas=False):
    b = Path(path).read_bytes()
    ntr = struct.unpack(">H", b[10:12])[0]
    i, tracks = 14, []
    for _ in range(ntr):
        ln = struct.unpack(">I", b[i + 4:i + 8])[0]
        d, i = b[i + 8:i + 8 + ln], i + 8 + ln
        t, j, tick, run, tr = 0, 0, 0, 0, {"name": "", "ev": [], "meta": []}
        while j < len(d):
            dt, j = rd_vlq(d, j)
            tick += dt
            st = d[j]
            if st == 0xFF:
                ty = d[j + 1]
                ln2, j = rd_vlq(d, j + 2)
                if ty == 3:
                    tr["name"] = d[j:j + ln2].decode("utf-8")
                tr["meta"].append((tick, ty, d[j:j + ln2]))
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


def intervals_by_track(path):
    """{имя дорожки: [(тик атаки, тик снятия, высота)]}."""
    out = {}
    for tr in parse(path)[1:]:
        act, lst = {}, []
        for t, st, a in sorted(tr["ev"], key=lambda e: (e[0], 0 if (e[1] & 0xF0 == 0x80 or (e[1] & 0xF0 == 0x90 and e[2][1] == 0)) else 1)):
            k = st & 0xF0
            if k == 0x90 and a[1] > 0:
                act[a[0]] = t
            elif (k == 0x80 or (k == 0x90 and a[1] == 0)) and a[0] in act:
                lst.append((act.pop(a[0]), t, a[0]))
        out[tr["name"]] = sorted(lst)
    return out


def expected_notes(parts, orch):
    out, off = {}, 0.0
    for pt in parts:
        for k, notes in pt.ev.items():
            for s, _d, x, v, *_r in notes:
                out.setdefault(orch[k][2], []).append((int(round((off + s) * g.TPQ)), x, v))
        off += pt.length + 2.0
    return {k: sorted(v) for k, v in out.items()}


def suite_checks(folder, prog0, orch, parts, label):
    """Пункт 5: три сборки без искусственных пауз."""
    layers = {key: (layer, o, kw) for key, layer, o, kw in g.suite_layers(parts, orch)}
    titles = [pt.title for pt in parts]
    starts = [int(round(x * g.TPQ)) for x in g.seam_offsets(parts)]
    pivots = [g.pivot_label(a, b) for a, b in zip(parts, parts[1:])]
    total_overlaps = 0
    for key, fname in g.SUITE_FILES.items():
        lab = f"{label}/{fname}"
        path = folder / fname
        check(path.exists(), f"{lab}: файла нет")
        if not path.exists():
            continue
        stats, ov = midi_stats(path, prog0 if key != "harmony" else True, lab)
        total_overlaps += ov
        layer, o, kw_ = layers[key]
        # нота в ноту со своим слоем, части встык (gap 0)
        want, off = {}, 0.0
        for pt in layer:
            for k, notes in pt.ev.items():
                for s_, _d, x, v, *_r in notes:
                    want.setdefault(o[k][2], []).append((int(round((off + s_) * g.TPQ)), x, v))
            off += pt.length
        want = {k: sorted(v) for k, v in want.items()}
        got = notes_by_track(path)
        names = set(want) | set(got)
        bad = [n for n in names if want.get(n, []) != got.get(n, [])]
        for n in sorted(bad):
            check(False, f"{lab}: дорожка {n}: слой {len(want.get(n, []))} нот, MIDI {len(got.get(n, []))}")
        allt = parse(path)
        head = allt[0]["meta"]
        marks = [(t, d.decode("utf-8")) for t, ty, d in head if ty == 6]
        pm = [(t, m) for t, m in marks if m in titles]
        check([m for _t, m in pm] == titles, f"{lab}: маркеры частей {[m for _t, m in pm]}")
        gaps = [(m, t, s_) for (t, m), s_ in zip(pm, starts) if t != s_]
        check(not gaps and len(pm) == 6, f"{lab}: стыки частей с зазором или сдвигом {gaps}")
        pv = [(t, m) for t, m in marks if m.startswith("Удержание")]
        check(pv == list(zip(starts[1:], pivots)), f"{lab}: маркеры удержания {pv}")
        # удержание тоники на стыках
        iv = intervals_by_track(path)
        held_ok, held_n = 0, 0
        for (n, held), st_, a, b in zip(kw_["pivots"], starts[1:], parts, parts[1:]):
            first = b.harmony.chords[0]
            check(first.roman == "IV" and first.root == a.harmony.tonic, f"{lab}: часть {n} не с IV = тоники {a.key}")
            if key != "melody":
                check(any(e > 0 for _k, _x, _s, e in held), f"{lab}: на стыке {n - 1}-{n} ничего не удержано")
            for k, x, _s0, e in held:
                if e <= 0:
                    continue
                held_n += 1
                want_off = st_ + int(round(e * g.TPQ)) - 4
                ok = any(on < st_ and abs(off - want_off) <= 2 and px == x for on, off, px in iv.get(o[k][2], []))
                check(ok, f"{lab}: стык {n - 1}-{n}: {o[k][2]} {x} не тянется через стык")
                held_ok += ok
            # через стык звучат только звуки тоники предыдущей части (= IV следующей)
            snd = {px % 12 for lst in iv.values() for on, off, px in lst if on < st_ < off}
            check(snd <= set(first.tones), f"{lab}: на стыке {n - 1}-{n} звучит не тоника: {sorted(snd)}")
            if key == "harmony":
                attacks = [px for lst in iv.values() for on, _off, px in lst if on == st_]
                check(not attacks and len([1 for lst in iv.values() for on, off, px in lst if on < st_ < off]) == 4,
                      f"{lab}: стык {n - 1}-{n}: полотно не держит четыре голоса или переартикулирует {attacks}")
        keys = [(t, struct.unpack(">bB", d)[0]) for t, ty, d in head if ty == 0x59]
        check(keys == [(s_, g.KEY_SF[pt.key]) for s_, pt in zip(starts, parts)], f"{lab}: ключевые знаки {keys}")
        tempi = [t for t, ty, d in head if ty == 0x51]
        tsig = [t for t, ty, d in head if ty == 0x58]
        check(all(s_ in tempi for s_ in starts) and all(s_ in tsig for s_ in starts),
              f"{lab}: темп или размер не на начале каждой части")
        ntracks = len(allt) - 1
        if key == "harmony":
            check(ntracks == 4, f"{lab}: дорожек {ntracks}, ожидалось 4")
            chord_marks = [(t, m) for t, m in marks if m not in titles and not m.startswith("Удержание")]
            nch = sum(len(pt.harmony.chords) for pt in parts)
            check(len(chord_marks) == nch, f"{lab}: маркеров аккордов {len(chord_marks)}, в H(t) {nch}")
            # звучащие на начале каждого аккорда ноты (первый аккорд частей 2..6 удержан с прошлой части)
            bad_ch = 0
            for pt, off in zip(parts, g.seam_offsets(parts)):
                for ch in pt.harmony.chords:
                    t = int(round((off + ch.start) * g.TPQ))
                    v = sorted(px for lst in iv.values() for on, of_, px in lst if on <= t < of_)
                    if len(v) != 4 or v[0] % 12 != ch.bass or {x % 12 for x in v} != set(ch.tones):
                        bad_ch += 1
            check(bad_ch == 0, f"{lab}: аккордов полотна не по H(t): {bad_ch}")
        if key == "melody":
            mel = sum(len(v) for v in want.values())
            allnotes = sum(len(pt.ev[k]) for pt in parts for k in pt.ev)
            print(f"{lab}: нот мелодического слоя {mel} из {allnotes} нот модели")
            # в мелодии нет нот, которые в модели не мелодия: сравнить с ролями
            nonmel = set()
            for pt, off in zip(parts, g.seam_offsets(parts)):
                for k in pt.ev:
                    for s_, _d, x, _v, lid in pt.ev[k]:
                        if pt.roles.get(lid) != "melody":
                            nonmel.add((orch[k][2], int(round((off + s_) * g.TPQ)), x))
            leaked = [(n, t, x) for n, lst in got.items() for t, x, _v in lst if (n, t, x) in nonmel]
            check(not leaked, f"{lab}: в мелодии ноты не мелодического слоя {leaked[:5]}")
        if key == "build":
            model_tracks = {orch[k][2] for pt in parts for k in pt.ev if pt.ev[k]}
            check(set(got) == model_tracks, f"{lab}: дорожки {sorted(got)} вместо {sorted(model_tracks)}")
        print(f"{lab}: дорожек {ntracks}, нот {sum(c for _n, c, _s in stats)}, начала частей "
              f"{[t / g.TPQ for t, _m in pm]} долей, стыков с зазором {len(gaps)}, "
              f"удержанных через стык нот {held_ok} из {held_n}, "
              f"дорожек слоя совпало нота в ноту {len(names) - len(bad)} из {len(names)}")
    return total_overlaps


def main():
    parts = [g.build_movement_model(n) for n in range(1, 7)]
    for pt in parts:
        g.sanitize_model(pt)
    # 1: H(t), пять областей
    print("Гармоническая функция времени H(t), пять областей:")
    total_err = 0
    for n, pt in enumerate(parts, 1):
        rep = vh.check_part(pt, n, parts[n - 2] if n > 1 else None, parts)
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
            g.write_suites(tmp, ps, g.ORCHESTRATION_FULL)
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
        total_overlaps += suite_checks(folder, prog0, orch, parts, label)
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
