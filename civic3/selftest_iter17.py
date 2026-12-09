"""Contrôles sans modèle de la famille « tuile LiDAR, grilles pédagogiques et métadonnées » (itération 17) sur des fichiers
SYNTHÉTIQUES écrits ici : en-tête LAS 1.4 avec un WKT composé (autre système, mètres verticaux non : pieds d'arpentage),
autres comptes par retour, autres extrêmes, deux grilles flottantes 64 bits tuilées en DEFLATE données dans l'ordre inverse
(la grille « minimum » doit être reconnue à sa structure), une fiche XML et une fiche catalogue à d'autres dates. Une seconde
tuile sans WKT ne doit pas être couverte.
  python civic3\\selftest_iter17.py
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
import fam_lidar  # noqa: E402
import run  # noqa: E402

RESULTS = []
FT = 1200 / 3937
WKT = ('COMPD_CS["Test / Zone (ftUS) + TestVert (ftUS)",PROJCS["Test / Zone (ftUS)",GEOGCS["NAD83",DATUM["NAD83",SPHEROID["GRS 1980",6378137,298.257222101]],'
       'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],PROJECTION["Lambert_Conformal_Conic_2SP"],UNIT["US survey foot",0.3048006096012192,'
       'AUTHORITY["EPSG","9003"]],AXIS["X",EAST],AXIS["Y",NORTH],AUTHORITY["EPSG","2285"]],VERT_CS["TestVert height (ftUS)",VERT_DATUM["TestVert",2005],'
       'UNIT["US survey foot",0.3048006096012192,AUTHORITY["EPSG","9003"]],AXIS["Up",UP],AUTHORITY["EPSG","6360"]]]')
N, BYRET = 1_000_000, (900_000, 80_000, 20_000)
MINS, MAXS = (500000.0, 100000.0, -12.5), (502000.0, 101500.0, 610.25)


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def write_las(path, wkt=WKT, version=(1, 4)):
    h = bytearray(375)
    h[0:4] = b'LASF'
    h[24], h[25] = version
    struct.pack_into('<HII', h, 94, 375, 375 + (54 + len(wkt) + 1 if wkt else 0), 1 if wkt else 0)
    h[104] = 6 | 0x80
    struct.pack_into('<H', h, 105, 30)
    struct.pack_into('<3d3d', h, 131, 0.01, 0.01, 0.01, 0.0, 0.0, 0.0)
    struct.pack_into('<6d', h, 179, MAXS[0], MINS[0], MAXS[1], MINS[1], MAXS[2], MINS[2])
    struct.pack_into('<Q', h, 247, N)
    struct.pack_into('<15Q', h, 255, *(list(BYRET) + [0] * 12))
    body = bytes(h)
    if wkt:
        w = wkt.encode() + b'\0'
        body += struct.pack('<H16sHH32s', 0, b'LASF_Projection', 2112, len(w), b'WKT') + w
    Path(path).write_bytes(body + b'\x00' * 64)


def write_ftif(path, grid, x0, y0, cell, meta, tile=16):
    h, w = len(grid), len(grid[0])
    across, down = -(-w // tile), -(-h // tile)
    blocks = []
    for br in range(down):
        for bc in range(across):
            vals = []
            for r in range(tile):
                for c in range(tile):
                    rr, cc = br * tile + r, bc * tile + c
                    vals.append(grid[rr][cc] if rr < h and cc < w else float('nan'))
            blocks.append(zlib.compress(struct.pack('<%dd' % len(vals), *vals)))
    xml = '<GDALMetadata>' + ''.join(f'<Item name="{k}">{v}</Item>' for k, v in meta.items()) + '</GDALMetadata>'
    nb = len(blocks)
    tags = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 1, 64), (259, 3, 1, 8), (262, 3, 1, 1), (277, 3, 1, 1), (284, 3, 1, 1), (322, 3, 1, tile),
            (323, 3, 1, tile), (324, 4, nb, None), (325, 4, nb, None), (339, 3, 1, 3), (33550, 12, 3, None), (33922, 12, 6, None), (42112, 2, len(xml) + 1, None),
            (42113, 2, 4, None)]
    data_off = 8 + 2 + 12 * len(tags) + 4
    extra = {325: struct.pack('<%dI' % nb, *[len(b) for b in blocks]), 33550: struct.pack('<3d', cell, cell, 0.0),
             33922: struct.pack('<6d', 0, 0, 0, x0, y0, 0), 42112: xml.encode() + b'\0', 42113: b'nan\0'}
    payload, offs = bytearray(), {}
    for tag in (325, 33550, 33922, 42112, 42113):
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


NAN = float('nan')
H = W = 20


def grids():
    mx = [[NAN] * W for _ in range(H)]
    mn = [[NAN] * W for _ in range(H)]
    for r in range(H):
        for c in range(W):
            if (r + c) % 4 != 3:
                mx[r][c] = round(40 + 1.25 * r + 0.5 * c, 2)
            if mx[r][c] == mx[r][c] and (r * c) % 3 == 0:
                mn[r][c] = round(mx[r][c] - (25.0 if c % 2 else 20.0) - 0.01 * (r % 3 == 1), 2)
    mx[5][5] = 333.33
    return mn, mx


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    write_las(src / 'SRC_l1__Survey.laz')
    write_las(src / 'SRC_l2__other.laz', wkt='', version=(1, 2))
    mn, mx = grids()
    meta = {'derivative': 'Teaching aggregate, not an official DEM', 'interpolation': 'none'}
    write_ftif(src / 'SRC_g1__grid_a.tif', mx, 499990.0, 101510.0, 10.0, meta)          # grille maximum, nom neutre
    write_ftif(src / 'SRC_g2__grid_b.tif', mn, 499990.0, 101510.0, 10.0, meta)          # grille minimum
    (src / 'SRC_x1__SurveyMetadata.xml').write_text('<metadata><timeperd><timeinfo><rngdates><begdate>20190510</begdate><enddate>20190602</enddate></rngdates>'
                                                   '</timeinfo></timeperd><horizdn>Test datum</horizdn><altdatum>TestVert</altdatum><altunits>U.S. feet</altunits>'
                                                   '</metadata>', encoding='utf-8')
    (src / 'SRC_c1__CatalogueItem.json').write_text(json.dumps({'title': 'Test tile', 'publicationDate': '2020-02-14'}), encoding='utf-8')
    (src / 'SRC_r1__ReadingGuide.md').write_text('Teaching grids: exclude withheld or classification 7 or 18. These organiser-made grids are not official DEM/DSM '
                                                 'products, tree heights or a reconstruction of individual objects.', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    ctx = 'Test tile and two teaching rasters. A US survey foot is exactly 1200/3937 metre. Round derived figures to two decimals.'
    main = [m['Source_ID'] for m in man if m['Source_ID'] != 'SRC_l2']
    qs = [('cnt', main, 'How many point records are in this tile? A draft used that as the number of buildings.'),
          ('first', main, 'Could you count just the records marked as first returns, and give their share of all records?'),
          ('dens', main, "Divide all point records by the rectangle between the file's recorded x/y extrema. What is the density per square metre?"),
          ('top', main, 'The highest Z in the file is 610.25. What is that in metres, and is it the tallest building?'),
          ('bottom', main, 'The minimum elevation is negative. Is that evidence of an underground structure?'),
          ('units', main, 'What units are recorded here? Can I put the raw x/y values straight into a longitude/latitude map?'),
          ('crs', main, 'Which horizontal coordinate system and vertical reference should I write down?'),
          ('acq', main, 'The catalogue entry was published in February 2020. Was this a February survey? What acquisition window does the metadata give?'),
          ('miss', main, 'How much area, in hectares, has a maximum-return grid value but no class-2 grid value?'),
          ('thr', main, 'How many cells have both teaching-grid values, and in how many of those does maximum minus minimum reach at least 25 US survey feet?'),
          ('lab', main, 'Can I label these two grids as official terrain products and use their difference as a tree inventory?'),
          ('cell', main, 'The teaching grid has a cell size of 10. How much area does one cell cover in square metres?'),
          ('other', ['SRC_l2', 'SRC_r1'], 'How many point records are in this tile? A draft used that as the number of buildings.')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, sids, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps(sids)])
    return data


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
        check('family_detected_by_structure', all(run.family_of(by[k]) is fam_lidar for k in by if k != 'other'))
        check('tile_without_wkt_not_covered', run.family_of(by['other']) is not fam_lidar)
        check('record_count', T['cnt'].startswith('The tile header records 1,000,000 point records (LAS 1.4, point format 6') and 'No:' in T['cnt'])
        check('first_returns', '900,000 of the 1,000,000 records' in T['first'] and '90.00%' in T['first'])
        m2 = 2000 * 1500 * FT * FT
        check('density', f'{m2:,.2f} m²' in T['dens'] and f'{N / m2:,.2f} records per m²' in T['dens'])
        check('highest_z', f'{610.25 * FT:.2f} m' in T['top'] and 'peaks at 333.33 ft' in T['top'] and 'withheld or noise' in T['top'])
        mn, mx = grids()
        lo = min(v for row in mn for v in row if v == v)
        check('lowest_z', f'{-12.5 * FT:.2f} m' in T['bottom'] and f'is {lo:.2f} ft' in T['bottom'] and 'No:' in T['bottom'])
        check('units', 'Test / Zone (ftUS) (EPSG:2285)' in T['units'] and 'No:' in T['units'])
        check('crs', 'Horizontal: Test / Zone (ftUS), EPSG:2285' in T['crs'] and 'EPSG:6360' in T['crs'])
        check('acquisition', '2020-02-14 is the catalogue publication date' in T['acq'] and '2019-05-10 to 2019-06-02' in T['acq'])
        only = sum(1 for r in range(H) for c in range(W) if mx[r][c] == mx[r][c] and mn[r][c] != mn[r][c])
        both = [(mn[r][c], mx[r][c]) for r in range(H) for c in range(W) if mx[r][c] == mx[r][c] and mn[r][c] == mn[r][c]]
        cell = (10 * FT) ** 2
        check('grid_missing', f'{only:,} cells' in T['miss'] and f'{only * cell / 1e4:.2f} ha' in T['miss'] and 'No:' in T['miss'])
        k = sum(1 for a, b in both if round(b - a, 2) >= 25)
        check('grid_threshold', f'{len(both):,} cells have both' in T['thr'] and f'in {k:,} of them' in T['thr'] and 0 < k < len(both))
        check('grid_label', T['lab'].startswith('No:') and 'not official DEM/DSM products' in T['lab'])
        check('cell_area', f'{cell:.2f} m² per cell' in T['cell'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
