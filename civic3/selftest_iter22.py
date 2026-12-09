"""Contrôles sans modèle de la famille DSM/DTM (itération 22) sur des fichiers SYNTHÉTIQUES écrits ici : deux GeoTIFF
flottants tuilés en LZW (encodeur écrit ici, tuiles partielles en bord), nodata et NaN, différences négatives, nulles,
supérieures à la plage admissible ; quatre zones d'étude en EPSG:27700 dont les sommets et les arêtes diagonales passent
par des centres de pixels, une zone à trou ; coûts d'audit ; en-tête LAS 1.2 compressé sans CRS ; fiche CKAN.
Les valeurs attendues sont recalculées ici par force brute (point dans polygone exact, quantiles « inclusive » du module
statistics). Flux LZW de référence écrit par GDAL décodé. Cas négatifs : grilles décalées, contours dans un autre EPSG,
sans note d'analyse, question sur des points de classe 9.
  python civic3\\selftest_iter22.py
"""
from __future__ import annotations

import array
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
import rastdoc  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


# flux LZW d'une tuile 16 x 16 float32 écrite par GDAL : valeurs (i * 0,5) mod 7,25, pixel (3, 4) = -9999
GDAL_LZW = bytes.fromhex(
    '800020503000fe048083001810900102042087436226088a02229088a8222b088b0222d088b822a3e8110212a084b821210888c22250889c2228888a6222a888ae222c888b62230482c1e130b81c4'
    '6212589c562f198dc763f2191c964f2995cb65f31870f038c6814da0538814ea053c814fa810284c22054492c3e2240a4c1e97028d40a396ba7c0a450792436a77aaac0a5d029840a65029a5766f39'
    '9dcf67f04b4d0e1946b7dc4011681462e94dbc40a417aa8dfae954814b30557c34ce6b8bb0e36cb8f81e46d793b75220514b96669976a767aa17ca968f01a5ab612b188d5d7f1963c759e8397c95'
    '176b12dbd2b759bde674019f005ef2f7d9370bbb810060c01850061c01890057801600058801640059acfb2856d00147ea00370cbae6002ea002ee852f2eeb42f0c04d2000d33cad43d2d5314e5'
    '35ae635ee73f0b621ae9ae0eab7200335013390337cd0380d1416e1c1ae2bcee3bd6e4bdee5be6e6beea1366e93f6cac3d003af113b3123b6dfbbee0c52f1b88d3b8cd4b908080')


def lzw_encode(data: bytes) -> bytes:
    """Encodeur LZW TIFF (comme libtiff : Clear au début, largeur + 1 quand le code libre dépasse 2^n - 1, Clear à 4094)."""
    codes = [(256, 9)]
    d = {bytes((i,)): i for i in range(256)}
    free, width, w = 258, 9, b''
    for ch in data:
        c = bytes((ch,))
        if not w:
            w = c
            continue
        if w + c in d:
            w = w + c
            continue
        codes.append((d[w], width))
        d[w + c] = free
        free += 1
        if free == 4094:
            codes.append((256, width))
            d = {bytes((i,)): i for i in range(256)}
            free, width = 258, 9
        elif free > (1 << width) - 1:
            width += 1
        w = c
    if w:
        codes.append((d[w], width))
        free += 1
        if free > (1 << width) - 1 and width < 12:
            width += 1
    codes.append((257, width))
    acc, n = 0, 0
    for code, wd in codes:
        acc = (acc << wd) | code
        n += wd
    pad = (-n) % 8
    return (acc << pad).to_bytes((n + pad) // 8, 'big')


def write_lzw_tif(path, grid, x0, y0, cell, epsg=27700, tile=16, nodata='-9999'):
    h, w = len(grid), len(grid[0])
    across, down = -(-w // tile), -(-h // tile)
    blocks = []
    for br in range(down):
        for bc in range(across):
            vals = []
            for r in range(tile):
                for c in range(tile):
                    rr, cc = br * tile + r, bc * tile + c
                    vals.append(grid[rr][cc] if rr < h and cc < w else 0.0)
            blocks.append(lzw_encode(struct.pack('<%df' % len(vals), *vals)))
    nb = len(blocks)
    geokeys = [1, 1, 0, 3, 1024, 0, 1, 1, 3072, 0, 1, epsg, 3076, 0, 1, 9001]
    tags = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 1, 32), (259, 3, 1, 5), (262, 3, 1, 1), (277, 3, 1, 1), (284, 3, 1, 1), (317, 3, 1, 1),
            (322, 3, 1, tile), (323, 3, 1, tile), (324, 4, nb, None), (325, 4, nb, None), (339, 3, 1, 3), (33550, 12, 3, None), (33922, 12, 6, None),
            (34735, 3, len(geokeys), None), (42113, 2, len(nodata) + 1, None)]
    data_off = 8 + 2 + 12 * len(tags) + 4
    extra = {325: struct.pack('<%dI' % nb, *[len(b) for b in blocks]), 33550: struct.pack('<3d', cell, cell, 0.0),
             33922: struct.pack('<6d', 0, 0, 0, x0, y0, 0), 34735: struct.pack('<%dH' % len(geokeys), *geokeys), 42113: nodata.encode() + b'\0'}
    payload, offs = bytearray(), {}
    for tag in (325, 33550, 33922, 34735, 42113):
        offs[tag] = data_off + len(payload)
        payload += extra[tag]
        if len(payload) % 2:
            payload += b'\0'
    offs[324] = data_off + len(payload)
    payload += b'\0' * (4 * nb)
    toffs = []
    for b in blocks:
        toffs.append(data_off + len(payload))
        payload += b
        if len(payload) % 2:
            payload += b'\0'
    s = offs[324] - data_off
    payload[s:s + 4 * nb] = struct.pack('<%dI' % nb, *toffs)
    out = bytearray(b'II' + struct.pack('<HI', 42, 8) + struct.pack('<H', len(tags)))
    for tag, typ, cnt, val in tags:
        if val is not None:
            out += struct.pack('<HHIHH', tag, typ, cnt, val, 0) if typ == 3 else struct.pack('<HHII', tag, typ, cnt, val)
        else:
            out += struct.pack('<HHII', tag, typ, cnt, offs[tag])
    out += struct.pack('<I', 0) + payload
    Path(path).write_bytes(bytes(out))


def write_laz(path, n, mins, maxs, created=(326, 2019)):
    h = bytearray(227)
    h[0:4] = b'LASF'
    h[24], h[25] = 1, 2
    struct.pack_into('<HH', h, 90, *created)
    vlr_body = b'\0' * 34
    struct.pack_into('<HII', h, 94, 227, 227 + 54 + len(vlr_body), 1)
    h[104] = 1 | 0x80
    struct.pack_into('<H', h, 105, 28)
    struct.pack_into('<I', h, 107, n)
    struct.pack_into('<5I', h, 111, n - 4, 3, 1, 0, 0)
    struct.pack_into('<3d3d', h, 131, 0.001, 0.001, 0.001, 0.0, 0.0, 0.0)
    struct.pack_into('<6d', h, 179, maxs[0], mins[0], maxs[1], mins[1], maxs[2], mins[2])
    vlr = struct.pack('<H16sHH32s', 0, b'laszip encoded', 22204, len(vlr_body), b'by laszip') + vlr_body
    Path(path).write_bytes(bytes(h) + vlr + b'\x00' * 64)


# ---------------------------------------------------------------- données
W = H = 24
X0, Y0, CELL = 500000.0, 200012.0, 0.5
NODATA = -9999.0


def grids():
    T, S = [], []
    for r in range(H):
        tr, sr = [], []
        for c in range(W):
            t = 2.0 + 0.25 * ((r * 7 + c * 3) % 5)
            k = (r * 5 + c * 11) % 13
            h = -0.5 if k == 0 else 6.0 + 0.25 * k if k <= 3 else 40.0 if k == 4 else 0.0 if k == 5 else 1.0 + 0.5 * k
            tr.append(t)
            sr.append(t + h)
        T.append(tr)
        S.append(sr)
    S[0][0] = NODATA
    T[23][23] = NODATA
    S[5][5] = float('nan')
    return S, T


def cxy(c, r):
    """Coordonnées du centre du pixel (colonne, ligne)."""
    return [X0 + CELL * (c + 0.5), Y0 - CELL * (r + 0.5)]


AREAS = {
    'North quay study': [[cxy(2, 2), cxy(14, 2), cxy(14, 10), cxy(8, 14), cxy(2, 10), cxy(2, 2)]],
    'Eastern blocks study': [[cxy(10, 12), cxy(22, 12), cxy(22, 22), cxy(10, 22), cxy(10, 12)],
                             [cxy(16, 14), cxy(19, 17), cxy(16, 20), cxy(13, 17), cxy(16, 14)]],
    'Inspection corridor': [[cxy(6, 4), cxy(20, 4), cxy(20, 7), cxy(6, 7), cxy(6, 4)]],
    'Northern pocket study': [[cxy(1, 16), cxy(6, 16), cxy(1, 21), cxy(1, 16)]],
}
COSTS = {'North quay study': '100.00', 'Eastern blocks study': '120.50', 'Inspection corridor': '50.25', 'Northern pocket study': '60.00'}

ANALYSIS = ('# Analysis definitions\n\nThe LAZ header does not embed a CRS. Read source values as float64 before DSM minus DTM. Include a pixel when its centre '
            'is on or inside the selected polygon, excluding hole interiors. Only when a question asks for the admissible statistic, retain 0 <= DSM-DTM <= 30 '
            'metres, inclusive. Percentiles use linear interpolation.\n')
CKAN = {'success': True, 'result': {'notes': 'The point cloud data was captured at 16 points per square metre (ppm).',
                                    'temporal_coverage-from': ['2019-06-07'], 'temporal_coverage-to': ['2019-09-21'], 'title': 'Test LiDAR'}}


def geojson(epsg='27700'):
    return {'type': 'FeatureCollection', 'crs': {'type': 'name', 'properties': {'name': f'EPSG:{epsg}'}},
            'features': [{'type': 'Feature', 'id': f'id-{i}', 'properties': {'name': n, 'scope': 'Hypothetical analysis area.'},
                          'geometry': {'type': 'Polygon', 'coordinates': rings}} for i, (n, rings) in enumerate(AREAS.items())]}


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    S, T = grids()
    write_lzw_tif(src / 'SRC_s1__grid_one.tif', S, X0, Y0, CELL)          # surface, nom neutre
    write_lzw_tif(src / 'SRC_t1__grid_two.tif', T, X0, Y0, CELL)          # terrain
    write_lzw_tif(src / 'SRC_t2__shifted.tif', T, X0 + CELL, Y0, CELL)    # grille décalée
    write_laz(src / 'SRC_p1__survey.laz', 48, (X0, Y0 - 12, -1.5), (X0 + 11.999, Y0 - 0.001, 100.123))
    (src / 'SRC_a1__Analysis.md').write_text(ANALYSIS, encoding='utf-8')
    (src / 'SRC_g1__StudyAreas.geojson').write_text(json.dumps(geojson()), encoding='utf-8')
    (src / 'SRC_g2__OtherAreas.geojson').write_text(json.dumps(geojson('4326')), encoding='utf-8')
    (src / 'SRC_m1__publisher_metadata.json').write_text(json.dumps(CKAN), encoding='utf-8')
    rows = ['feature_id,study_name,hypothetical_audit_cost_units'] + [f'id-{i},{n},{COSTS[n]}' for i, n in enumerate(AREAS)]
    (src / 'SRC_c1__AuditCosts.csv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    TILE = ['SRC_p1', 'SRC_s1', 'SRC_t1', 'SRC_m1', 'SRC_a1']
    ZONE = ['SRC_g1', 'SRC_p1', 'SRC_s1', 'SRC_t1', 'SRC_a1']
    SWAP = ['SRC_g1', 'SRC_t1', 'SRC_s1', 'SRC_a1']
    COST = ['SRC_g1', 'SRC_c1', 'SRC_s1', 'SRC_t1', 'SRC_a1']
    ctx = 'Supplied files and Analysis definitions.'
    bctx = 'Hypothetical budget: 200 units; choose exactly two distinct StudyAreas to maximise the union of pixels with raw DSM−DTM ≥ 6 m.'
    qs = [('neg', TILE, ctx, 'How many paired valid pixels have a negative DSM-minus-DTM value, and what share of the valid pairs is that?'),
          ('pix', TILE, ctx, 'The grids are labelled 50 cm. What exact ground area does one pixel represent?'),
          ('hdr', TILE, ctx, 'How many point records does the LAZ header declare, and does it embed a coordinate reference system?'),
          ('maxz', TILE, ctx, 'The header maximum Z is about 100 m. Is that the height of the tallest building? Give the recorded maximum.'),
          ('flown', TILE, ctx, 'When was the survey flown? The header says 22 November 2019; is that the flight date?'),
          ('dens', TILE, ctx, 'What point-record density does the whole tile give? Does that alone prove the nominal 16 ppm is wrong?'),
          ('share', ZONE, ctx, 'For North quay, how much of the selected raster support has a raw height difference of at least 6 m, in m² and percent?'),
          ('swap', SWAP, ctx, 'For North quay, how much of the selected raster support has a raw height difference of at least 6 m, in m² and percent?'),
          ('canopy', ZONE, ctx, 'What percentage of Eastern blocks is >=6 m in the raw grid? Could we call that tree-canopy cover?'),
          ('bus', ZONE, ctx, 'What >=6 m raw-difference area falls in the Inspection corridor? Does that show a bus route is obstructed?'),
          ('holeq', ZONE, ctx, 'How much raw area at or above 6 m is inside Eastern blocks, with its excluded hole respected?'),
          ('fill', ZONE, ctx, 'Someone filled the hole in Eastern blocks. What is the hole geometric area, and how much would filling it overstate the >=6 m result?'),
          ('means', ZONE, ctx, 'For North quay, what is the mean raw height difference and the mean after our admissibility filter, and their difference?'),
          ('gap', ZONE, ctx, 'My North quay polygon area and selected-pixel area differ. What are both areas and the difference?'),
          ('union', ZONE, ctx, 'Can I add North quay and Inspection corridor for the >=6 m area? Give the naive sum, the union and the double counting.'),
          ('rank', ZONE, ctx, 'Which study area has the highest share of raw differences >=6 m? Please rank shares.'),
          ('cmp', ZONE, ctx, 'Between North quay and Eastern blocks, which has the higher admissible p95, and which has the larger raw >=6 m area?'),
          ('mx', ZONE, ctx, 'For Eastern blocks, what is the raw maximum, how many pixels fail our admissibility rule, and what p95 remains?'),
          ('pz', ZONE, ctx, 'For Eastern blocks, give the 95th percentile of code-2 point Z and the admissible raster height difference.'),
          ('pair', COST, bctx, 'Under the two-area audit rule, which pair should we choose? Give names, total cost and qualifying area.'),
          ('cost', COST, bctx, 'Would North quay and Eastern blocks fit our audit budget, and by how much is it under or over?'),
          ('code9', ZONE, ctx, 'Between North quay and Inspection corridor, which selects more code-9 point records?'),
          ('shift', ['SRC_g1', 'SRC_s1', 'SRC_t2', 'SRC_a1'], ctx, 'For North quay, how much of the selected support is at least 6 m, in m² and percent?'),
          ('crs', ['SRC_g2', 'SRC_s1', 'SRC_t1', 'SRC_a1'], ctx, 'For North quay, how much of the selected support is at least 6 m, in m² and percent?'),
          ('noan', ['SRC_g1', 'SRC_s1', 'SRC_t1'], ctx, 'For North quay, how much of the selected support is at least 6 m, in m² and percent?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, sids, c, text in qs:
            w.writerow([qid, 'case', 'greenery', text, c, json.dumps(sids)])
    return data


# ---------------------------------------------------------------- attendus par force brute
def on_seg(p, a, b):
    cr = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return cr == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def where(p, ring):
    """'b' sur le bord, 'i' dedans, 'o' dehors (arithmétique exacte)."""
    pts = [(Fr(x), Fr(y)) for x, y in ring[:-1]]
    if any(on_seg(p, pts[i - 1], pts[i]) for i in range(len(pts))):
        return 'b'
    inside = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i - 1], pts[i]
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return 'i' if inside else 'o'


def brute(rings, holes=True):
    out = []
    for r in range(H):
        for c in range(W):
            p = (Fr(X0) + Fr(CELL) * (c + Fr(1, 2)), Fr(Y0) - Fr(CELL) * (r + Fr(1, 2)))
            if where(p, rings[0]) == 'o':
                continue
            if holes and any(where(p, h) == 'i' for h in rings[1:]):
                continue
            out.append((r, c))
    return out


def shoelace(ring):
    pts = [(Fr(x), Fr(y)) for x, y in ring[:-1]]
    return abs(sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts)))) / 2


def ok(v, x):
    return v != NODATA and v == v


def ex(x: Fr) -> str:
    s = f'{Decimal(x.numerator) / Decimal(x.denominator):,f}'
    return s.rstrip('0').rstrip('.') if '.' in s else s


def r2(x, d=2):
    return f'{Decimal(x.numerator) / Decimal(x.denominator) if isinstance(x, Fr) else Decimal(repr(x)):.{d + 6}f}'


def qd(x, d=2):
    v = Decimal(x.numerator) / Decimal(x.denominator) if isinstance(x, Fr) else Decimal(repr(float(x)))
    return f'{v.quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP):,}'


def main():
    # --- LZW
    rng = random.Random(7)
    samples = [bytes(rng.randrange(256) for _ in range(30000)), b'ab' * 5000 + b'a' * 7000, bytes(rng.randrange(4) for _ in range(20000)), b'', b'x']
    check('lzw_roundtrip', all(rastdoc.lzw_decode(lzw_encode(s)) == s for s in samples))
    exp = [float((Fr(i, 2) % Fr(29, 4))) for i in range(256)]
    exp[3 * 16 + 4] = NODATA
    got = array.array('f')
    got.frombytes(rastdoc.lzw_decode(GDAL_LZW))
    check('lzw_gdal_stream', list(got) == exp)

    S, T = grids()
    sel = {n: brute(rs) for n, rs in AREAS.items()}
    filled = brute(AREAS['Eastern blocks study'], holes=False)
    px = Fr(CELL) * Fr(CELL)

    def diffs(cells):
        return [S[r][c] - T[r][c] for r, c in cells if ok(S[r][c], 0) and ok(T[r][c], 0)]

    def qual(cells):
        return {(r, c) for r, c in cells if ok(S[r][c], 0) and ok(T[r][c], 0) and S[r][c] - T[r][c] >= 6}

    def p95(v):
        return statistics.quantiles(v, n=100, method='inclusive')[94]

    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        TX, F, FAM = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            FAM[q.qid] = fam
            F[q.qid], _ = fam.facts_for(q) if fam is fam_dsm else ([], [])
            TX[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        for k in TX:
            print(f'  {k}: {TX[k]}')
        # tuile entière
        allv = [S[r][c] - T[r][c] for r in range(H) for c in range(W) if ok(S[r][c], 0) and ok(T[r][c], 0)]
        neg = sum(1 for v in allv if v < 0)
        check('negative_pairs', f'{neg:,} of the {len(allv):,} valid pixel pairs ({qd(Fr(neg * 100, len(allv)))}%) have DSM-DTM < 0.' in TX['neg']
              and len(allv) == W * H - 3)
        check('pixel_area', '0.5 x 0.5 m = 0.25 m²' in TX['pix'])
        check('header_count', 'declares 48 point records' in TX['hdr'] and 'No:' in TX['hdr'] and '"laszip encoded"' in TX['hdr'])
        check('header_max_z', '100.123 m' in TX['maxz'] and 'No:' in TX['maxz'])
        check('flight_date', 'day 326 of 2019 (22 November 2019)' in TX['flown'] and '2019-06-07 to 2019-09-21' in TX['flown'])
        tile = Fr(W) * Fr(CELL) * Fr(H) * Fr(CELL)
        check('density', f'48 records / {ex(tile)} m² = {qd(Fr(48) / tile)} per m²' in TX['dens'] and 'nominal 16 ppm' in TX['dens'])
        # zones
        nq = sel['North quay study']
        check('boundary_centres_included', (12, 11) in nq and (10, 14) in nq and (2, 2) in nq and (13, 9) in nq)
        k, n = len(qual(nq)), len(diffs(nq))
        line = f'"North quay study": {ex(px * k)} m² of {ex(px * n)} m² valid support ({qd(Fr(k * 100, n))}%) has DSM-DTM >= 6 m.'
        check('share_ge', line in TX['share'] and (5, 5) in nq and n == len(nq) - 1)
        check('surface_found_by_values_not_order', TX['swap'] == TX['share'])
        eb = sel['Eastern blocks study']
        check('hole_boundary_kept_interior_out', (14, 16) in eb and (17, 19) in eb and (17, 16) not in eb and (17, 16) in filled)
        k, n = len(qual(eb)), len(diffs(eb))
        check('canopy_no', f'{ex(px * k)} m² of {ex(px * n)} m² valid support ({qd(Fr(k * 100, n))}%)' in TX['canopy'] and 'No:' in TX['canopy'])
        check('hole_respected', f'{ex(px * k)} m² of {ex(px * n)} m²' in TX['holeq'] and 'Hole-interior pixels are excluded' in TX['holeq'])
        ic = sel['Inspection corridor']
        check('bus_no', f'{ex(px * len(qual(ic)))} m² of {ex(px * len(diffs(ic)))} m²' in TX['bus'] and 'No:' in TX['bus'])
        ha = shoelace(AREAS['Eastern blocks study'][1])
        kf = len(qual(filled))
        check('hole_fill', f'geometric area of {qd(ha)} m²' in TX['fill'] and f'from {ex(px * k)} to {ex(px * kf)} m²: overstatement {ex(px * (kf - k))} m²'
              in TX['fill'] and kf > k)
        d = diffs(nq)
        adm = sorted(v for v in d if 0 <= v <= 30)
        m1, m2 = statistics.fmean(d), statistics.fmean(adm)
        check('means', f'mean raw DSM-DTM {qd(m1, 4)} m; admissible (0-30 m) mean {qd(m2, 4)} m; difference {qd(Fr(m1) - Fr(m2), 4)} m.' in TX['means']
              and len(adm) < len(d))
        geo = shoelace(AREAS['North quay study'][0])
        check('area_gap', f'polygon {qd(geo)} m², selected pixels {ex(px * len(nq))} m² ({len(nq)} x 0.25), difference {ex(abs(px * len(nq) - geo))} m²'
              in TX['gap'] and geo == 30 and 'No:' in TX['gap'])
        qa, qb = qual(nq), qual(ic)
        check('union_two', f'naive {ex(px * (len(qa) + len(qb)))} m²; union {ex(px * len(qa | qb))} m²; double counting {ex(px * len(qa & qb))} m²' in TX['union']
              and len(qa & qb) > 0 and 'No:' in TX['union'])
        shares = sorted(((Fr(len(qual(c)), len(diffs(c))), nm) for nm, c in sel.items()), reverse=True)
        check('rank_share', TX['rank'].startswith(f'"{shares[0][1]}" has the highest >=6 m share: {qd(shares[0][0] * 100)}%')
              and f'next "{shares[1][1]}" {qd(shares[1][0] * 100)}%' in TX['rank'])
        pa, pb = p95(adm), p95(sorted(v for v in diffs(eb) if 0 <= v <= 30))
        check('p95_compare', f'"North quay study" {qd(pa, 4)} m' in TX['cmp'] and f'"Eastern blocks study" {qd(pb, 4)} m' in TX['cmp']
              and TX['cmp'].count('(higher)') == (pa != pb) and ('(equal)' in TX['cmp']) == (pa == pb) and TX['cmp'].count('(larger)') == 1)
        de = diffs(eb)
        fail = sum(1 for v in de if not 0 <= v <= 30)
        check('max_fail', f'raw maximum {qd(max(de), 4)} m; {fail:,} of {len(de):,} valid pixels fail 0-30 m; admissible p95 {qd(pb, 4)} m' in TX['mx']
              and fail > 0)
        check('point_p95_partial', f'p95 for "Eastern blocks study": {qd(pb, 4)} m' in TX['pz'] and 'not decoded' in TX['pz'] and 'No:' in TX['pz'])
        cost = {nm: Decimal(v) for nm, v in COSTS.items()}
        best = max(((len(qual(sel[a]) | qual(sel[b])), cost[a] + cost[b], a, b) for i, a in enumerate(sel) for b in list(sel)[i + 1:]
                    if cost[a] + cost[b] <= 200), key=lambda x: x[0])
        check('budget_pair', f'Choose "{best[2]}" and "{best[3]}": cost {best[1]:,}' in TX['pair'] and f'area {ex(px * best[0])} m²' in TX['pair'])
        check('pair_cost', '"North quay study" 100.00 + "Eastern blocks study" 120.50 = 220.50.' in TX['cost'] and 'No: 20.50 over the 200 budget.' in TX['cost'])
        # cas négatifs
        check('code9_not_covered', FAM['code9'] is not fam_dsm or not F['code9'])
        check('shifted_grid_not_covered', FAM['shift'] is not fam_dsm and not TX['shift'])
        check('other_crs_not_covered', FAM['crs'] is not fam_dsm and not TX['crs'])
        check('no_analysis_not_covered', FAM['noan'] is not fam_dsm and not TX['noan'])
        check('drafts_pass_their_own_checks', all(core.check_answer(TX[k], by[k], F[k])['ok'] for k in TX if F[k]))
        check('no_pipe_in_locators', all(' | ' not in f.locator for k in F for f in F[k]))
    ok_n = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok_n == len(RESULTS) else "FAIL"} {ok_n}/{len(RESULTS)}')
    return 0 if ok_n == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
