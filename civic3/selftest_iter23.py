"""Contrôles sans modèle du décodeur LAZ « pointwise » v1 et des outils sur les points (itération 23), sur des fichiers
SYNTHÉTIQUES écrits ici. Un encodeur LASzip v1 (codeur arithmétique en entier non borné, compresseurs d'entiers,
POINT10 v1 et GPSTIME11 v1) est écrit dans ce test ; les points synthétiques passent par tous les chemins : grands sauts
(bits bruts), intensité, octet de bits, classes, angle, données utilisateur, source, temps GPS égaux, multiples, négatifs,
énormes (64 bits). Les valeurs attendues sont recalculées par force brute (point dans polygone exact sur les XY flottants,
quantiles « inclusive » du module statistics). Cas négatifs : LAZ à items v2, note d'analyse sans EPSG des points,
classe définie dans la note.
  python civic3\\selftest_iter23.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import statistics
import struct
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction as Fr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_dsm  # noqa: E402
import lazdoc  # noqa: E402
import run  # noqa: E402
from selftest_iter22 import write_lzw_tif  # noqa: E402

RESULTS = []
MASK = 0xFFFFFFFF
MINLEN = 0x01000000


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


# ---------------------------------------------------------------- encodeur LASzip v1
class Enc:
    def __init__(self):
        self.low = 0
        self.length = MASK
        self.shifts = 0

    def _renorm(self):
        while self.length < MINLEN:
            self.low <<= 8
            self.length = (self.length << 8) & MASK
            self.shifts += 1

    def sym(self, m, s):
        ln = self.length >> 15
        x = m.dist[s] * ln
        self.low += x
        self.length = self.length - x if s == m.last else m.dist[s + 1] * ln - x
        self._renorm()
        m.cnt[s] += 1
        m.until -= 1
        if m.until == 0:
            m.update()

    def bit(self, m, b):
        x = m.p0 * (self.length >> 13)
        if b == 0:
            self.length = x
            m.b0 += 1
        else:
            self.low += x
            self.length -= x
        self._renorm()
        m.until -= 1
        if m.until == 0:
            m.update()

    def bits(self, nb, v):
        if nb > 19:
            self.bits(16, v & 0xFFFF)
            v >>= 16
            nb -= 16
        self.length >>= nb
        self.low += v * self.length
        self._renorm()

    def int64(self, v):
        u = v & ((1 << 64) - 1)
        for part in (u & 0xFFFF, (u >> 16) & 0xFFFF, (u >> 32) & 0xFFFF, (u >> 48) & 0xFFFF):
            self.bits(16, part)

    def done(self):
        code = self.low + (self.length >> 1)
        return code.to_bytes(self.shifts + 4, 'big') + b'\0' * 8


class ICE:
    def __init__(self, enc, nbits=16, contexts=1, bits_high=8):
        self.enc = enc
        self.bits_high = bits_high
        if nbits < 32:
            self.cb, self.rng = nbits, 1 << nbits
            self.cmin, self.cmax = -(self.rng // 2), self.rng // 2 - 1
        else:
            self.cb, self.rng, self.cmin, self.cmax = 32, 0, -(1 << 31), (1 << 31) - 1
        self.mbits = [lazdoc.SymModel(self.cb + 1) for _ in range(contexts)]
        self.mcorr = [lazdoc.BitModel()] + [lazdoc.SymModel(1 << i) if i <= bits_high else lazdoc.SymModel(1 << bits_high) for i in range(1, self.cb + 1)]
        self.k = 0

    def compress(self, pred, real, ctx=0):
        c = real - pred
        if self.rng:
            if c < self.cmin:
                c += self.rng
            elif c > self.cmax:
                c -= self.rng
        else:
            c = ((c + 0x80000000) & MASK) - 0x80000000
        c1 = -c if c <= 0 else c - 1
        k = 0
        while c1:
            c1 >>= 1
            k += 1
        self.k = k
        self.enc.sym(self.mbits[ctx], k)
        if k:
            if k < 32:
                c = c + ((1 << k) - 1) if c < 0 else c - 1
                if k <= self.bits_high:
                    self.enc.sym(self.mcorr[k], c)
                else:
                    k1 = k - self.bits_high
                    self.enc.sym(self.mcorr[k], c >> k1)
                    self.enc.bits(k1, c & ((1 << k1) - 1))
        else:
            self.enc.bit(self.mcorr[0], c)


def i32(v):
    return ((v + 0x80000000) & MASK) - 0x80000000


def med3(a, b, c):
    if a < b:
        return b if b < c else (c if a < c else a)
    return a if a < c else (c if b < c else b)


def encode_points(pts, gps_list):
    """pts : tuples (x, y, z, intensity, bitbyte, class, scan_angle_u8, user_data, source_id) ; renvoie les octets des points."""
    first = struct.pack('<iiiHBBBBH', *pts[0]) + struct.pack('<q', gps_list[0])
    e = Enc()
    ic_dx, ic_dy, ic_z = ICE(e, 32), ICE(e, 32, 20), ICE(e, 32, 20)
    ic_int, ic_sa, ic_ps = ICE(e, 16), ICE(e, 8, 2), ICE(e, 16)
    m_changed = lazdoc.SymModel(64)
    m_bb, m_cls, m_ud = {}, {}, {}
    m_multi, m_0diff = lazdoc.SymModel(512), lazdoc.SymModel(3)
    ic_gps = ICE(e, 32, 6)
    lxd, lyd, incr = [0, 0, 0], [0, 0, 0], 0
    last = list(pts[0])
    gps, last_gd, extreme = gps_list[0], 0, 0
    for p, g in zip(pts[1:], gps_list[1:]):
        x, y, z, it, bb, cl, sa, ud, ps = p
        xd = i32(x - last[0])
        ic_dx.compress(med3(*lxd), xd)
        kb = ic_dx.k
        yd = i32(y - last[1])
        ic_dy.compress(med3(*lyd), yd, kb if kb < 19 else 19)
        kb = (kb + ic_dy.k) // 2
        ic_z.compress(last[2], z, kb if kb < 19 else 19)
        ch = (32 if it != last[3] else 0) | (16 if bb != last[4] else 0) | (8 if cl != last[5] else 0) | (4 if sa != last[6] else 0) | \
             (2 if ud != last[7] else 0) | (1 if ps != last[8] else 0)
        e.sym(m_changed, ch)
        if ch & 32:
            ic_int.compress(last[3], it)
        if ch & 16:
            m = m_bb.setdefault(last[4], lazdoc.SymModel(256))
            e.sym(m, bb)
        if ch & 8:
            m = m_cls.setdefault(last[5], lazdoc.SymModel(256))
            e.sym(m, cl)
        if ch & 4:
            ic_sa.compress(last[6], sa, 1 if kb < 3 else 0)
        if ch & 2:
            m = m_ud.setdefault(last[7], lazdoc.SymModel(256))
            e.sym(m, ud)
        if ch & 1:
            ic_ps.compress(last[8], ps)
        lxd[incr], lyd[incr] = xd, yd
        incr = incr + 1 if incr < 2 else 0
        last = [x, y, z, it, bb, cl, sa, ud, ps]
        # GPSTIME11 v1, en miroir du décodeur
        diff = g - gps
        fits = -(1 << 31) <= diff < (1 << 31)
        if last_gd == 0:
            if diff == 0:
                e.sym(m_0diff, 0)
            elif fits:
                e.sym(m_0diff, 1)
                ic_gps.compress(0, diff, 0)
                last_gd = diff
            else:
                e.sym(m_0diff, 2)
                e.int64(g)
        else:
            if diff == 0:
                e.sym(m_multi, 511)
            elif not fits:
                e.sym(m_multi, 510)
                e.int64(g)
            else:
                multi = int(round(diff / last_gd))
                if multi == 1:
                    e.sym(m_multi, 1)
                    ic_gps.compress(last_gd, diff, 1)
                    last_gd, extreme = diff, 0
                elif 2 <= multi < 510:
                    e.sym(m_multi, multi)
                    ic_gps.compress(i32(multi * last_gd), diff, 3 if multi < 10 else 4 if multi < 50 else 5)
                    if multi == 509:
                        extreme += 1
                        if extreme > 3:
                            last_gd, extreme = diff, 0
                elif multi >= 510:
                    e.sym(m_multi, 510)
                    e.int64(g)
                else:
                    e.sym(m_multi, 0)
                    ic_gps.compress(int(last_gd / 4), diff, 2)
                    extreme += 1
                    if extreme > 3:
                        last_gd, extreme = diff, 0
        gps = g
    return first + e.done()


def laz_file(path, pts, gps, scale=(0.001, 0.001, 0.001), off=(500000.0, 200000.0, 0.0), items=((6, 20, 1), (7, 8, 1)), raw=False):
    body = b''.join(struct.pack('<iiiHBBBBH', *p) + struct.pack('<q', g) for p, g in zip(pts, gps)) if raw else encode_points(pts, gps)
    vbody = struct.pack('<HHBBHIIqqH', 1, 0, 2, 0, 0, 0, 50000, -1, -1, len(items)) + b''.join(struct.pack('<HHH', *it) for it in items)
    vlr = b'' if raw else struct.pack('<H16sHH32s', 0, b'laszip encoded', 22204, len(vbody), b'synthetic') + vbody
    h = bytearray(227)
    h[0:4] = b'LASF'
    h[24], h[25] = 1, 2
    struct.pack_into('<HH', h, 90, 326, 2019)
    struct.pack_into('<HII', h, 94, 227, 227 + len(vlr), 0 if raw else 1)
    h[104] = 1 | (0 if raw else 0x80)
    struct.pack_into('<HI', h, 105, 28, len(pts))
    struct.pack_into('<3d3d', h, 131, *scale, *off)
    xs = [p[0] * scale[0] + off[0] for p in pts]
    ys = [p[1] * scale[1] + off[1] for p in pts]
    zs = [p[2] * scale[2] + off[2] for p in pts]
    struct.pack_into('<6d', h, 179, max(xs), min(xs), max(ys), min(ys), max(zs), min(zs))
    Path(path).write_bytes(bytes(h) + vlr + body)


# ---------------------------------------------------------------- données
OX, OY = 500000.0, 200000.0


def polygons():
    nq = [[500001.0, 200001.0], [500008.5, 200001.0], [500008.5, 200006.0], [500004.0, 200009.2], [500001.0, 200006.0], [500001.0, 200001.0]]
    eb = [[[500009.0, 200001.0], [500015.5, 200001.0], [500015.5, 200009.0], [500009.0, 200009.0], [500009.0, 200001.0]],
          [[500011.0, 200003.0], [500013.5, 200003.0], [500013.5, 200006.5], [500011.0, 200006.5], [500011.0, 200003.0]]]
    hc = [[500002.0, 200010.0], [500010.0, 200010.0], [500007.3, 200015.1], [500002.0, 200010.0]]
    npk = [[500011.0, 200010.5], [500015.0, 200010.5], [500015.0, 200014.0], [500011.0, 200014.0], [500011.0, 200010.5]]
    return {'North quay study': [nq], 'Eastern blocks study': eb, 'Harbour-crossing study': [hc], 'Northern pocket study': [npk]}


def make_points(rng, n=4000):
    """Blocs de 40 points aux régimes différents, pour passer par tous les chemins du décodeur."""
    pts, gps = [], []
    g = struct.unpack('<q', struct.pack('<d', 3.0e8))[0]
    it, bb, sa, ud, ps = 300, 0x09, 10, 0, 7
    X = Y = 0
    special = [(1000, 3000), (8500, 2000), (15500, 5000), (11000, 4000), (13500, 6500), (12000, 3000), (12000, 6500), (9000, 9000),
               (1000, 1000), (4000, 9200), (11000, 10500), (15000, 14000)]
    for i in range(n):
        blk, j = divmod(i, 40)
        xmode, gmode = blk % 3, blk % 6
        if j == 0:
            X, Y = special[blk % len(special)]       # points exactement sur des bords, des sommets, le bord du trou
        elif xmode == 0:
            X, Y = rng.randrange(0, 16000), rng.randrange(0, 16000)
        elif xmode == 1:
            X, Y = X + 3, Y + (j % 2)                 # ligne de balayage : corrections nulles ou petites (contexte k < 3)
        else:
            X, Y = X + rng.randrange(-40, 41), Y + rng.randrange(-40, 41)
        if i % 337 == 5:
            X = rng.randrange(-2_000_000_000, 2_000_000_000)      # très grand saut : bits bruts du compresseur
        Z = rng.randrange(-5000, 40000) if xmode == 0 else 1000 + j
        cl = rng.choice((1, 2, 2, 2, 9, 9, 21, 7))
        if rng.random() < 0.2:
            it = rng.randrange(0, 65536)
        if rng.random() < 0.1:
            bb = rng.randrange(0, 256)
        if rng.random() < 0.15:
            sa = rng.randrange(0, 256)
        if rng.random() < 0.05:
            ud = rng.randrange(0, 256)
        if rng.random() < 0.05:
            ps = rng.randrange(0, 65536)
        if gmode == 0:
            g += 4096 if j % 7 else 0               # pas régulier, temps répétés
        elif gmode == 1:
            g += 4096 if j < 2 else 100 + j        # petites différences répétées : multiplicateur 0, compteur d'extrêmes
        elif gmode == 2:
            g += 10 if j < 8 else 5090             # 509 fois la dernière différence, répété
        elif gmode == 3:
            g += -rng.randrange(1, 5000) if j % 3 else 4096 * rng.randrange(2, 60)   # négatifs et multiples
        elif gmode == 4:
            g += (1 << 40) if j % 13 == 0 else rng.randrange(1, 9000)              # sauts énormes : 64 bits bruts
        else:
            g += -4097 if j < 3 else -(100 + j)   # différences négatives non multiples de 4, puis petites négatives
        pts.append((X, Y, Z, it, bb, cl, sa, ud, ps))
        gps.append(g)
    return pts, gps


ANALYSIS = ('# Analysis definitions\n\nThe LAZ header does not embed a CRS; for this exercise its supplied 27700 download provenance assigns the '
            'matching point XY to EPSG:27700. Only when a question asks for the admissible statistic, retain 0 <= DSM-DTM <= 30 metres, inclusive. '
            'For point selections include polygon boundaries and exclude hole interiors. Count actual point records. Do not infer a semantic label for '
            'an unexplained classification code.\n')


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    rng = random.Random(23)
    pts, gps = make_points(rng)
    laz_file(src / 'SRC_p1__survey.laz', pts, gps)
    laz_file(src / 'SRC_p2__plain.las', pts[:300], gps[:300], raw=True)
    laz_file(src / 'SRC_p3__v2.laz', pts[:50], gps[:50], items=((6, 20, 2), (7, 8, 2)))
    (src / 'SRC_a1__Analysis.md').write_text(ANALYSIS, encoding='utf-8')
    (src / 'SRC_a2__Analysis.md').write_text(ANALYSIS.replace('to EPSG:27700', 'to the national grid'), encoding='utf-8')
    (src / 'SRC_a3__Analysis.md').write_text(ANALYSIS + 'Classification 21 marks overhead wires in this delivery.\n', encoding='utf-8')
    gj = {'type': 'FeatureCollection', 'crs': {'type': 'name', 'properties': {'name': 'EPSG:27700'}},
          'features': [{'type': 'Feature', 'id': f'id-{i}', 'properties': {'name': n}, 'geometry': {'type': 'Polygon', 'coordinates': rs}}
                       for i, (n, rs) in enumerate(polygons().items())]}
    (src / 'SRC_g1__StudyAreas.geojson').write_text(json.dumps(gj), encoding='utf-8')
    # grilles DSM/DTM de 0,5 m sur 16 x 16 m (pour la question au p95 raster)
    T = [[1.0 + 0.25 * ((r + c) % 4) for c in range(32)] for r in range(32)]
    S = [[T[r][c] + (0.5 * ((r * 7 + c * 5) % 19) - 1.0) for c in range(32)] for r in range(32)]
    write_lzw_tif(src / 'SRC_s1__grid_a.tif', S, OX, OY + 16, 0.5)
    write_lzw_tif(src / 'SRC_t1__grid_b.tif', T, OX, OY + 16, 0.5)
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    Z3 = ['SRC_p1', 'SRC_g1', 'SRC_a1']
    qs = [('lab', Z3, 'There are records labelled 21. How many are there, and can I confidently rename that class “trees” from this packet?'),
          ('labdef', ['SRC_p1', 'SRC_g1', 'SRC_a3'], 'There are records labelled 21. How many are there, and can I rename that class “trees”?'),
          ('tot', Z3, 'Across the complete point file, how many records have code 2 and code 9? What percentage of all point records is code 2?'),
          ('raw', ['SRC_p2', 'SRC_a1'], 'Across the complete point file, how many records have code 2 and code 9? What percentage of all point records is code 2?'),
          ('v2', ['SRC_p3', 'SRC_a1'], 'Across the complete point file, how many records have code 2 and code 9? What percentage of all point records is code 2?'),
          ('zs', Z3, 'Within North quay, how many actual point records are selected, and what share of them has classification code 2?'),
          ('zc', Z3, 'Between Harbour-crossing and Northern pocket, which selects more code-9 point records? Give both counts.'),
          ('nocrs', ['SRC_p1', 'SRC_g1', 'SRC_a2'], 'Within North quay, how many actual point records are selected, and what share of them has classification code 2?'),
          ('p95', ['SRC_g1', 'SRC_p1', 'SRC_s1', 'SRC_t1', 'SRC_a1'],
           'For Eastern blocks, give the 95th percentile of code-2 point Z and the admissible raster height difference. Are both heights above ground?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, sids, text in qs:
            w.writerow([qid, 'case', 'urban_greenery', text, 'Supplied files and Analysis definitions.', json.dumps(sids)])
    return data, pts, gps


# ---------------------------------------------------------------- attendus par force brute
def where(p, ring):
    pts = [(Fr(x), Fr(y)) for x, y in ring[:-1]]
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) == 0 and min(x1, x2) <= p[0] <= max(x1, x2) and min(y1, y2) <= p[1] <= max(y1, y2):
            return 'b'
    inside = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return 'i' if inside else 'o'


def brute_sel(pts, rings):
    out = []
    for k, p in enumerate(pts):
        xy = (Fr(p[0] * 0.001 + OX), Fr(p[1] * 0.001 + OY))
        if where(xy, rings[0]) == 'o':
            continue
        if any(where(xy, h) == 'i' for h in rings[1:]):
            continue
        out.append(k)
    return out


def qd(x, d=2):
    v = Decimal(x.numerator) / Decimal(x.denominator) if isinstance(x, Fr) else Decimal(repr(float(x)))
    return f'{v.quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def main():
    with tempfile.TemporaryDirectory() as t:
        data, pts, gps = build(Path(t))
        src = data / 'sources'
        L = lazdoc.Laz(src / 'SRC_p1__survey.laz')
        X, Y, Z, C, G = L.points(want_gps=True)
        check('laz_v1_roundtrip', list(X) == [p[0] for p in pts] and list(Y) == [p[1] for p in pts] and list(Z) == [p[2] for p in pts]
              and list(C) == [p[5] for p in pts])
        check('laz_v1_gps_roundtrip', list(G) == gps)
        check('raw_las_reader', list(lazdoc.Laz(src / 'SRC_p2__plain.las').points()[3]) == [p[5] for p in pts[:300]])
        check('v2_items_refused', not lazdoc.Laz(src / 'SRC_p3__v2.laz').supported())
        polys = polygons()
        flt = [[[(float(a), float(b)) for a, b in r[:-1]] for r in rs] for rs in polys.values()]
        sel = lazdoc.select_points(flt, X, Y, L.scale, L.off)
        bsel = {n: brute_sel(pts, rs) for n, rs in polys.items()}
        check('point_selection_exact', all(list(s) == bsel[n] for s, n in zip(sel, polys)))
        eb = bsel['Eastern blocks study']
        on_edge = [k for k, p in enumerate(pts) if (p[0], p[1]) in ((15500, 5000), (11000, 4000), (13500, 6500), (12000, 3000), (12000, 6500))]
        inside_hole = [k for k, p in enumerate(pts) if 11000 < p[0] < 13500 and 3000 < p[1] < 6500]
        check('boundary_in_hole_interior_out', on_edge and all(k in eb for k in on_edge) and inside_hole and not any(k in eb for k in inside_hole))

        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        TX, F, FAM = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            FAM[q.qid] = fam
            F[q.qid] = fam.facts_for(q)[0] if fam is fam_dsm else []
            TX[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        for k in TX:
            print(f'  {k}: {TX[k]}')
        cls = [p[5] for p in pts]
        n = len(pts)
        k21 = cls.count(21)
        check('class_label_no', TX['lab'].startswith(f'{k21:,} of the {n:,} point records have classification 21.') and 'No:' in TX['lab'] and '"trees"' in TX['lab'])
        check('class_defined_no_conclusion', TX['labdef'].startswith(f'{k21:,} of the') and 'No:' not in TX['labdef'])
        k2, k9 = cls.count(2), cls.count(9)
        check('class_totals', f'Code 2: {k2:,} and code 9: {k9:,} of {n:,} point records.' in TX['tot'] and f'Code 2 is {qd(Fr(k2 * 100, n))}%' in TX['tot'])
        c300 = cls[:300]
        check('class_totals_raw_las', f'Code 2: {c300.count(2):,} and code 9: {c300.count(9):,} of 300 point records.' in TX['raw'])
        check('v2_not_covered', not TX['v2'])
        nq = bsel['North quay study']
        k = sum(1 for i in nq if cls[i] == 2)
        check('zone_share', f'"North quay study": {len(nq):,} point records selected; {k:,} have code 2: {qd(Fr(k * 100, len(nq)))}%.' in TX['zs'])
        a = sum(1 for i in bsel['Harbour-crossing study'] if cls[i] == 9)
        b = sum(1 for i in bsel['Northern pocket study'] if cls[i] == 9)
        hi, lo = ('Harbour-crossing study', 'Northern pocket study') if a > b else ('Northern pocket study', 'Harbour-crossing study')
        check('zone_compare', a != b and TX['zc'].startswith(f'"{hi}" selects more code-9 point records: {max(a, b):,}, against {min(a, b):,} for "{lo}".'))
        check('zones_need_point_epsg', not TX['nocrs'])
        z2 = [pts[i][2] * 0.001 + 0.0 for i in eb if cls[i] == 2]
        pz = statistics.quantiles(z2, n=100, method='inclusive')[94]
        check('code2_z_p95', f'p95 of code-2 point Z {qd(pz, 4)} m ({len(z2):,} points); admissible raster p95' in TX['p95'] and 'No:' in TX['p95'])
        check('drafts_pass_their_own_checks', all(core.check_answer(TX[k], by[k], F[k])['ok'] for k in TX if F[k]))
        check('no_pipe_in_locators', all(' | ' not in f.locator for k in F for f in F[k]))
    ok_n = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok_n == len(RESULTS) else "FAIL"} {ok_n}/{len(RESULTS)}')
    return 0 if ok_n == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
