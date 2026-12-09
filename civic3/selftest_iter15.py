"""Contrôles sans modèle de la famille « cartes d'occupation du sol et limites » (itération 15) sur des fichiers SYNTHÉTIQUES
écrits ici : GeoTIFF tuilés en DEFLATE (tuiles de 16 × 16, tuiles partielles en bord), deux éditions d'une ville fictive avec
une cellule nodata, une seconde ville dont la limite déborde au sud du raster sur une autre tuile de 3 degrés, d'autres
années, classes, seuils et dates. Les cellules attendues sont énumérées ici une à une et les aires intégrées numériquement
(formule indépendante de celle de `rastdoc`).
  python civic3\\selftest_iter15.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_worldcover  # noqa: E402
import run  # noqa: E402

RESULTS = []
D = 1 / 12000
LEGEND = ('10  Tree cover\n20  Shrubland\n30  Grassland\n40  Cropland\n50  Built-up\n60  Bare/sparse vegetation\n70  Snow and ice\n'
          '80  Permanent water bodies\n90  Herbaceous wetland\n95  Mangroves\n100 Moss and lichen\n')


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def write_tif(path, grid, x0, y0, meta, tile=16):
    h, w = len(grid), len(grid[0])
    across, down = -(-w // tile), -(-h // tile)
    blocks = []
    for br in range(down):
        for bc in range(across):
            raw = bytearray(tile * tile)
            for r in range(tile):
                for c in range(tile):
                    rr, cc = br * tile + r, bc * tile + c
                    if rr < h and cc < w:
                        raw[r * tile + c] = grid[rr][cc]
            blocks.append(zlib.compress(bytes(raw)))
    xml = '<GDALMetadata>\n' + ''.join(f'  <Item name="{k}">{v}</Item>\n' for k, v in meta.items()) + '</GDALMetadata>'
    nb = len(blocks)
    entries = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 1, 8), (259, 3, 1, 8), (262, 3, 1, 1), (277, 3, 1, 1), (284, 3, 1, 1),
               (322, 3, 1, tile), (323, 3, 1, tile), (324, 4, nb, None), (325, 4, nb, None), (339, 3, 1, 1),
               (33550, 12, 3, None), (33922, 12, 6, None), (34735, 3, 8, None), (42112, 2, len(xml) + 1, None), (42113, 2, 2, None)]
    ifd_off = 8
    data_off = ifd_off + 2 + 12 * len(entries) + 4
    extra = {324: None, 325: struct.pack('<' + 'I' * nb, *[len(b) for b in blocks]), 33550: struct.pack('<ddd', D, D, 0.0),
             33922: struct.pack('<6d', 0, 0, 0, x0, y0, 0), 34735: struct.pack('<8H', 1, 1, 0, 1, 1024, 0, 1, 2),
             42112: xml.encode() + b'\x00', 42113: b'0\x00'}
    payload = bytearray()
    offs = {}
    for tag in (325, 33550, 33922, 34735, 42112):
        offs[tag] = data_off + len(payload)
        payload += extra[tag]
        if len(payload) % 2:
            payload += b'\x00'
    offs[324] = data_off + len(payload)
    payload += b'\x00' * (4 * nb)
    tile_offs = []
    for b in blocks:
        tile_offs.append(data_off + len(payload))
        payload += b
    start = offs[324] - data_off
    payload[start:start + 4 * nb] = struct.pack('<' + 'I' * nb, *tile_offs)
    out = bytearray(b'II' + struct.pack('<HI', 42, ifd_off) + struct.pack('<H', len(entries)))
    for tag, typ, cnt, val in entries:
        if tag == 42113:
            out += struct.pack('<HHI', tag, typ, cnt) + b'0\x00\x00\x00'
        elif val is not None:
            out += struct.pack('<HHIHH', tag, typ, cnt, val, 0) if typ == 3 else struct.pack('<HHII', tag, typ, cnt, val)
        else:
            out += struct.pack('<HHII', tag, typ, cnt, offs[tag])
    out += struct.pack('<I', 0) + payload
    Path(path).write_bytes(bytes(out))


# ---------------------------------------------------------------- aires attendues, par intégration numérique
A_, F_ = 6378137.0, 1 / 298.257223563
E2 = F_ * (2 - F_)


def band_area(lat1, lat2, dlon, n=16):
    """∫∫ a²(1-e²)cosφ/(1-e² sin²φ)² dφ dλ par la méthode de Simpson."""
    p1, p2 = math.radians(min(lat1, lat2)), math.radians(max(lat1, lat2))
    h = (p2 - p1) / n
    f = lambda p: A_ * A_ * (1 - E2) * math.cos(p) / (1 - E2 * math.sin(p) ** 2) ** 2
    s = f(p1) + f(p2) + sum((4 if k % 2 else 2) * f(p1 + k * h) for k in range(1, n))
    return s * h / 3 * math.radians(dlon)


# ville A : 30 lignes × 40 colonnes, origine (10.0, -40.0) ; limite rectangulaire en pixels x 5.3..30.6, y 4.2..25.7
AX0, AY0, AH, AW = 10.0, -40.0, 30, 40


def va(r, c, year):
    if r >= 24:
        return 80
    if 20 <= r < 24 and c >= 25:
        return 40
    cut = 15 if year == 2019 else 18
    if c < cut:
        return 10
    return 50 if r < (10 if year == 2019 else 12) else 30


def grid_a(year):
    g = [[va(r, c, year) for c in range(AW)] for r in range(AH)]
    if year == 2020:
        g[4][5] = 0                          # une cellule nodata dans la limite
    return g


INSIDE_A = [(r, c) for r in range(AH) for c in range(AW) if 4.2 <= r + 0.5 < 25.7 and 5.3 < c + 0.5 <= 30.6]


def a_cell(r, y0=AY0):
    return band_area(y0 - r * D, y0 - (r + 1) * D, D)


# ville B : 20 × 20, origine (12.5, -39 + 20/12000) : le bas du raster est exactement à 39°S ; limite au-delà vers le sud
BX0, BY0, BH, BW = 12.5, -39 + 20 * D, 20, 20


def vb(r, c):
    return 10 if (r + c) % 3 == 0 else (50 if r < 6 else 20)


def rect_poly(x0, y0, px1, px2, py1, py2):
    pts = [(x0 + px1 * D, y0 - py1 * D), (x0 + px2 * D, y0 - py1 * D), (x0 + px2 * D, y0 - py2 * D), (x0 + px1 * D, y0 - py2 * D)]
    return {'type': 'Polygon', 'coordinates': [[list(p) for p in pts + pts[:1]]]}


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    base = {'legend': LEGEND, 'product_type': 'LandCover Map'}
    write_tif(src / 'SRC_a19__testburg_2019.tif', grid_a(2019), AX0, AY0, dict(base, algorithm_version='V1.0.0', product_version='V1.0.0', product_tile='S42E009',
              creation_time='2020-06-01 08:00:00.0', time_start='2019-01-01T00:00:00Z', time_end='2019-12-31T23:59:59Z',
              title='Test land cover product for year 2019'))
    write_tif(src / 'SRC_a20__testburg_2020.tif', grid_a(2020), AX0, AY0, dict(base, algorithm_version='V2.0.0', product_version='V2.0.0', product_tile='S42E009',
              creation_time='2021-03-05 10:00:00.0', time_start='2020-01-01T00:00:00Z', time_end='2020-12-31T23:59:59Z',
              title='Test land cover product for year 2020'))
    write_tif(src / 'SRC_b20__betabay_north_2020.tif', [[vb(r, c) for c in range(BW)] for r in range(BH)], BX0, BY0,
              dict(base, algorithm_version='V2.0.0', product_version='V2.0.0', product_tile='S39E012', creation_time='2021-03-05 10:00:00.0',
                   time_start='2020-01-01T00:00:00Z', time_end='2020-12-31T23:59:59Z', title='Test land cover product for year 2020'))
    fc = {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {'shapeName': 'City of Testburg'}, 'geometry': rect_poly(AX0, AY0, 5.3, 30.6, 4.2, 25.7)},
        {'type': 'Feature', 'properties': {'shapeName': 'Beta Bay'}, 'geometry': rect_poly(BX0, BY0, 2.0, 15.0, 3.0, 30.0)}]}
    (src / 'SRC_m1__municipalities.geojson').write_text(json.dumps(fc), encoding='utf-8')
    (src / 'SRC_m2__metadata.json').write_text(json.dumps({'boundaryYearRepresented': '2018', 'boundaryType': 'ADM2', 'boundaryCanonical': 'Local municipality',
                                                          'buildDate': 'Jan 3, 2022', 'sourceDataUpdateDate': 'Mon Oct 4 2021'}), encoding='utf-8')
    (src / 'SRC_m3__DERIVATION.json').write_text(json.dumps({'derivations': [
        {'key': 'testburg_2019', 'window': {'col_off': 100, 'row_off': 200, 'width': AW, 'height': AH}},
        {'key': 'testburg_2020', 'window': {'col_off': 100, 'row_off': 200, 'width': AW, 'height': AH}}]}), encoding='utf-8')
    (src / 'SRC_n1__ProductNotes.txt').write_text(
        'Test notes\n\n1. Editions\nA TIFF\'s creation timestamp records file production, rather than changing its reference year. Different classification '
        'algorithms were used for the two editions, so a change in map labels can reflect either the landscape or the method.\n\n'
        '2. Classification values\nThe native Map legend lists codes 10 Tree cover, 20 Shrubland, 30 Grassland. Codes identify classes; they are not probabilities or '
        'individual-object counts. Tree cover includes areas dominated by trees with cover of at least 10%; other surfaces can occur beneath the canopy. Built-up '
        'includes buildings, roads and other constructed surfaces; urban parks and sports grounds are not part of that class.\n\n'
        '3. Map and InputQuality\nThe distinct InputQuality product reports counts of observations and the percentage of invalid observations discarded. '
        'No InputQuality files are supplied here.\n', encoding='utf-8')
    (src / 'SRC_n2__ReadingGuide.md').write_text('Numerical convention: use native pixels selected by Rasterio/GDAL all_touched=False. Exclude nodata 0.\n',
                                                 encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(),
                    'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    conv = ('Select native cells by their centres within the supplied boundary, excluding nodata 0. Include water class 80 unless stated otherwise. '
            'Areas mean WGS84 geodesic cell areas. Round areas to 0.1 km² and shares to 0.01 percentage points.')
    ctx_a = 'Historical 2020 classification within the supplied City of Testburg boundary. ' + conv
    ctx_c = 'Compare supplied 2019 v100 and 2020 v200 windows within the same Testburg boundary. ' + conv
    ctx_b = 'Beta Bay: supplied 2018 boundary and 2020 S39E012 raster window. ' + conv
    ctx_g = 'Supplied rasters, source notes and boundary metadata. ' + conv
    qs = [('date', ctx_g, 'The TIFF was created in March 2021. Should the land-cover slide say 2021, or is that the wrong date?'),
          ('byear', ctx_g, 'The boundary metadata has a 2022 build date. Are these supposed to be 2022 boundaries?'),
          ('code', ctx_g, 'One of the mapped cells has value 30. Is that a 30% chance of grass?'),
          ('conf', ctx_g, 'Can we filter these map cells to keep only classifications with at least 80% confidence?'),
          ('road', ctx_g, 'Could the built-up cells give us the length of the road network?'),
          ('park', ctx_g, 'Could you tell us what share of residents can walk to a park in ten minutes?'),
          ('cap', ctx_a, 'Could you turn the Testburg tree-covered area into square metres per resident?'),
          ('cov', ctx_b, 'What percentage of the supplied Beta Bay boundary is actually covered by this northern tile? Use vector area for this coverage check.'),
          ('tile', ctx_b, 'If we keep the same 3-by-3-degree grid, which additional tile do we need to cover the missing piece of Beta Bay? Is the gap to the south?'),
          ('rect', ctx_a, 'These files are already cropped and named Testburg. Can I just count every cell in the rectangle for the municipal total?'),
          ('naive', ctx_a, 'My first script counted the tree cells and multiplied by 100 m². It gives roughly 0.03 km². Can you check?'),
          ('cells', ctx_a, 'How many Testburg cells are labelled Tree cover in the 2020 map? Someone used that as the number of trees.'),
          ('canopy', ctx_a, 'Is “measured canopy area” an okay label for the Tree cover total?'),
          ('hist', ctx_a, 'Can we still use the Tree cover area in a historical planning briefing? Suggest a defensible label.'),
          ('roof', ctx_a, 'Can we take the built-up area as the available roof area for a solar programme?'),
          ('water', ctx_a, 'I need two versions of the Testburg tree-cover percentage: one including mapped water in the total, and one excluding it.'),
          ('group', ctx_a, 'For this slide, use “open vegetation” to mean shrubland, grassland and herbaceous wetland. What area and share does that give us?'),
          ('green', ctx_a, 'How much of Testburg is green? I am not sure whether we count farms.'),
          ('mang', ctx_b, 'Does our mapped part of Beta Bay contain any Mangroves-class cells, or can I put zero in that column? Give the area to two decimal places.'),
          ('two', ctx_g, 'Could you give me the two mapped tree-cover shares side by side, Testburg and Beta Bay, and say whether this proves which city is greener?'),
          ('share', ctx_b, 'Just for the part of Beta Bay we do have: what area is labelled Built-up, and what percentage of the valid mapped area is that?'),
          ('trans', ctx_c, 'On the aligned maps, how many Testburg cells move from Tree cover to Grassland, and what area is that?'),
          ('align', ctx_c, 'Do the two Testburg crops need resampling before a cell-by-cell comparison?'),
          ('fair', ctx_c, 'Would it be fair to say the city gained that much actual tree cover in a year?'),
          ('gl', ctx_c, 'Separate newly tree-labelled cells from cells that stopped being tree-labelled. Does their balance match the net change in tree-labelled cells?'),
          ('diff', ctx_c, 'Across all classes, what share of the jointly valid Testburg cells has a different label in the newer map?'),
          ('ed', ctx_c, 'How much larger is the mapped Tree cover area in the 2020 edition than in the 2019 edition, in km² and as a percentage of the older figure?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, ctx, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps([m['Source_ID'] for m in man])])
    return data


def km(m2, d=1):
    return f'{m2 / 1e6:,.{d}f} km²'


def main():
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_worldcover for q in qs))
        g19, g20 = grid_a(2019), grid_a(2020)
        cell = {(r, c): a_cell(r) for r, c in INSIDE_A}

        def tot(grid, codes, cells=INSIDE_A):
            sel = [(r, c) for r, c in cells if grid[r][c] in codes]
            return len(sel), sum(a_cell(r) for r, c in sel)
        valid20 = [(r, c) for r, c in INSIDE_A if g20[r][c] != 0]
        vn, vA = tot(g20, set(range(1, 256)))
        tn, tA = tot(g20, {10})
        check('cells_inside_rule', len(INSIDE_A) == 22 * 26 and vn == 22 * 26 - 1)
        check('tiff_date', T['date'].startswith('No: testburg_2020.tif and betabay_north_2020.tif record creation_time 2021-03-05 10:00:00')
              and 'should say 2020' in T['date'])
        check('boundary_year', 'boundaryYearRepresented = 2018' in T['byear'] and 'Jan 3, 2022' in T['byear'])
        check('value_code', T['code'].startswith('No: 30 is the class code for Grassland'))
        check('confidence', T['conf'].startswith('No:') and 'No InputQuality files are supplied' in T['conf'])
        check('road_length', T['road'].startswith('No: Built-up (code 50)'))
        check('walk_park', T['park'].startswith('No:') and 'parks and sports grounds' in T['park'])
        check('per_resident', T['cap'].startswith('No:') and km(tA) in T['cap'])
        # Beta Bay : la limite va de la ligne 3 à la ligne 30, le raster s'arrête à la ligne 20 (39°S)
        bw = 13 * D
        whole = band_area(BY0 - 3 * D, BY0 - 30 * D, bw)
        inside = band_area(BY0 - 3 * D, BY0 - 20 * D, bw)
        check('vector_coverage', f'{100 * inside / whole:.2f}% of the boundary' in T['cov'] and km(whole - inside) in T['cov'])
        check('missing_tile', 'additional 2020 tile needed is S42E012' in T['tile'] and 'to the south' in T['tile'] and '39.0000°S' in T['tile'])
        check('rectangle', f'{AW * AH - 1:,} valid cells' in T['rect'] and f'{vn:,} cell centres' in T['rect'])
        check('naive_area', f'{tn:,} cells' in T['naive'] and km(tn * 100) in T['naive'] and km(tA) in T['naive'] and f'{tA / tn:.1f} m²' in T['naive'])
        check('tree_cells', f'{tn:,} cells with centres inside the City of Testburg boundary are labelled Tree cover in the 2020 v200 map' in T['cells'])
        check('canopy', T['canopy'].startswith('No:') and km(tA) in T['canopy'])
        check('historical', T['hist'].startswith('Yes') and f'{100 * tA / vA:.2f}%' in T['hist'] and '2018 City of Testburg boundary' in T['hist'])
        bn, bA = tot(g20, {50})
        check('builtup_roof', km(bA) in T['roof'] and f'{100 * bA / vA:.2f}%' in T['roof'] and 'not roof area' in T['roof'])
        wn, wA = tot(g20, {80})
        check('water_in_out', f'{100 * tA / vA:.2f}%' in T['water'] and f'{100 * tA / (vA - wA):.2f}%' in T['water'])
        gn, gA = tot(g20, {20, 30, 90})
        check('class_group', km(gA) in T['group'] and f'{100 * gA / vA:.2f}%' in T['group'])
        veg = tot(g20, {10, 20, 30, 90, 95, 100})[1]
        crop = tot(g20, {40})[1]
        check('how_green', km(veg) in T['green'] and km(crop) in T['green'] and km(veg + crop) in T['green'])
        check('class_absent', T['mang'].startswith('No: no cell inside the Beta Bay boundary is labelled Mangroves'))
        inside_b = [(r, c) for r in range(BH) for c in range(BW) if 3 <= r + 0.5 < 30 and 2 < c + 0.5 <= 15]
        b_valid = sum(band_area(BY0 - r * D, BY0 - (r + 1) * D, D) for r, c in inside_b)
        b_built = sum(band_area(BY0 - r * D, BY0 - (r + 1) * D, D) for r, c in inside_b if vb(r, c) == 50)
        b_tree = sum(band_area(BY0 - r * D, BY0 - (r + 1) * D, D) for r, c in inside_b if vb(r, c) == 10)
        check('class_area_share', km(b_built) in T['share'] and f'{100 * b_built / b_valid:.2f}%' in T['share'])
        check('two_shares', f'{100 * tA / vA:.2f}%' in T['two'] and f'{100 * b_tree / b_valid:.2f}%' in T['two'] and 'No:' in T['two']
              and f'{100 * inside / whole:.2f}% of its boundary area' in T['two'])
        joint = [(r, c) for r, c in INSIDE_A if g19[r][c] and g20[r][c]]
        tg = [(r, c) for r, c in joint if g19[r][c] == 10 and g20[r][c] == 30]
        check('transition', f'{len(tg):,} cells' in T['trans'] and km(sum(a_cell(r) for r, c in tg)) in T['trans'])
        check('alignment', T['align'].startswith('No resampling is needed') and 'col_off 100, row_off 200' in T['align'])
        t19n, t19A = tot(g19, {10})
        check('fair_gain', T['fair'].startswith('No:') and km(t19A) in T['fair'] and km(tA) in T['fair'])
        gain = [(r, c) for r, c in joint if g19[r][c] != 10 and g20[r][c] == 10]
        loss = [(r, c) for r, c in joint if g19[r][c] == 10 and g20[r][c] != 10]
        check('gains_losses', f'{len(gain):,} cells are newly labelled' in T['gl'] and f'{len(loss):,} cells stopped' in T['gl'] and 'because of nodata cells' in T['gl'])
        dn = sum(1 for r, c in joint if g19[r][c] != g20[r][c])
        check('different_share', f'{dn:,} of the {len(joint):,} jointly valid cells' in T['diff'] and f'{100 * dn / len(joint):.2f}%' in T['diff'])
        check('edition_change', km(tA) in T['ed'] and km(t19A) in T['ed'] and f'{100 * (tA - t19A) / t19A:.2f}%' in T['ed'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        miss = [k for k in T if not facts[k]]
        if miss:
            print('sans faits :', miss)
        del cell, valid20
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
