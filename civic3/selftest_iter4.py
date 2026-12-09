"""Contrôles sans modèle des familles « plan d'expériences en classeur » et « couches de points WFS » sur des jeux
SYNTHÉTIQUES écrits ici : autres noms de feuille, de champs et de couches, autres valeurs que ceux du concours.
Vérifie que les champs sont trouvés par le schéma et ses annotations, et que les conclusions suivent les données.
  python civic3\\selftest_iter4.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_grid  # noqa: E402
import fam_wfs  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def xlsx(path, sheet, header, rows, empty_rows=3):
    def ref(c, r):
        return f'{chr(65 + c)}{r}'
    body = '<row r="1">' + ''.join(f'<c r="{ref(i, 1)}" t="inlineStr"><is><t>{h}</t></is></c>' for i, h in enumerate(header)) + '</row>'
    for k, row in enumerate(rows, 2):
        body += f'<row r="{k}">' + ''.join(f'<c r="{ref(i, k)}"><v>{v}</v></c>' for i, v in enumerate(row)) + '</row>'
    last = len(rows) + 1 + empty_rows
    for k in range(len(rows) + 2, last + 1):
        body += f'<row r="{k}">' + ''.join(f'<c r="{ref(i, k)}" s="1"/>' for i in range(len(header))) + '</row>'
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {ns}><sheets><sheet name="{sheet}" sheetId="1" r:id="rId1"/><sheet name="Vide" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {ns}><dimension ref="A1:{ref(len(header) + 1, last)}"/><sheetData>{body}</sheetData></worksheet>')
        z.writestr('xl/worksheets/sheet2.xml', f'<worksheet {ns}><dimension ref="A1"/><sheetData/></worksheet>')


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    head = ['X1', 'X2', 'X3', 'Y1', 'Y2']
    rows = [(0.5, 1, 0, 10.125, 30), (0.5, 2, 0, 12, 28), (0.5, 1, 1, 14, 20), (0.5, 2, 1, 9, 31), (0.7, 1, 0, 20, 19), (0.7, 2, 0, 22, 40), (0.7, 1, 1, 8, 50), (0.7, 2, 1, 25, 18)]
    xlsx(src / 'SRC_w__Plan.xlsx', 'Essais', head, rows)
    with (src / 'SRC_c__plan.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows([(a, b, c, round(y1, 2), y2) for a, b, c, y1, y2 in rows])
    (src / 'SRC_m__Catalogue.json').write_text(json.dumps({'data': {'has_missing_values': 'no', 'variables': [
        {'name': h, 'description': d, 'units': None, 'type': 'Continuous'} for h, d in zip(head, ['Wall Ratio', 'Facing Code', 'Shading Mode', 'Winter Demand', 'Summer Demand'])],
        'additional_info': {'summary': 'Eight variants were simulated in a test rig.'}}}), encoding='utf-8')
    (src / 'SRC_g__Guide.txt').write_text('Synthetic guide. Do not silently overwrite one file with values from another. The data are simulation alternatives,not bills.\n', encoding='utf-8')

    def layer(typ, feats, street):
        doc = {'type': 'FeatureCollection', 'numberReturned': len(feats), 'timeStamp': '2030-01-01T00:00:00.000Z',
               'crs': {'type': 'name', 'properties': {'name': 'urn:ogc:def:crs:EPSG::32631'}},
               'features': [{'type': 'Feature', 'id': f'{typ}.{p["kennung"]}', 'geometry': {'type': 'Point', 'coordinates': xy}, 'properties': p} for xy, p in feats]}
        (src / f'SRC_{typ}__{typ}.geojson').write_text(json.dumps(doc), encoding='utf-8')
        fields = [('kennung', 'Technischer Schlüssel'), ('gat', 'Gattung'), ('gat_de', 'Gattung (Deutsch)'), ('pj', 'Pflanzjahr'), ('alt', 'Standalter'),
                  ('kd', 'Krone Durchmesser in m'), ('umf', 'Stamm Umfang in cm'), ('hoch', 'Baumhöhe in m')] + ([('weg', 'Straße')] if street else [])
        xsd = '<xsd:schema>' + ''.join(f'<xsd:element name="{n}" type="xsd:string"><xsd:annotation><xsd:documentation>{d}</xsd:documentation></xsd:annotation></xsd:element>'
                                       for n, d in fields) + f'<xsd:element name="geom" type="gml:PointPropertyType"/><xsd:element name="{typ}" substitutionGroup="gml:AbstractFeature"/></xsd:schema>'
        (src / f'SRC_{typ}x__{typ}.schema.xsd').write_text(xsd, encoding='utf-8')

    def p(k, gat, pj, alt, kd, **extra):
        return {'kennung': k, 'gat': gat, 'gat_de': None if gat == 'Ulmus' else 'x', 'pj': pj, 'alt': alt, 'kd': kd, 'umf': 50, 'hoch': 5, **extra}
    layer('wiese', [([500000.0, 0.0], p('K1', 'Ulmus', '2001', 29, 4)), ([500003.0, 4.0], p('K2', 'Ulmus', None, 0, 6)), ([500009.0, 0.0], p('K3', 'Alnus', '2022', 8, 2))], False)
    layer('gasse', [([500005.0, 0.0], p('G1', 'Alnus', '2010', 21, 2, weg='Ring')), ([500011.0, 2.0], p('G2', 'Ulmus', '2024', 6, 0, weg='Ring'))], True)

    man, test = [], []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    grid = ['SRC_w', 'SRC_c', 'SRC_m', 'SRC_g']
    wfs = ['SRC_wiese', 'SRC_wiesex', 'SRC_gasse', 'SRC_gassex', 'SRC_g']
    qs = [('g-cov', 'Which worksheet actually contains the data, and how many nonempty samples and data columns does it have?', grid),
          ('g-mean', 'What is mean Y1 for X2 = 1 versus X2 = 2? Give the sample count behind each mean.', grid),
          ('g-join', 'Join the files by all three features. How many feature tuples match, and how many Y1 and Y2 cells differ by more than 1e-9?', grid),
          ('g-pareto', 'Which workbook configurations are Pareto-optimal when minimising both Y1 and Y2? Give physical row numbers.', grid),
          ('g-alpha', 'Shortlist only worksheet rows 2 and 4. For a score αY1 + (1 − α)Y2 with lower scores preferred, at what α do they tie?', grid),
          ('g-unit', 'A chart labels Y1 and Y2 as litres per day. Do the catalogue variable definitions establish that unit?', grid),
          ('w-disc', 'Represent the crown of park tree K2 as a circle with its recorded diameter. What is the disc area in square metres?', wfs),
          ('w-rad', 'Centred on park tree K1, how many returned tree points lie within 5 metres, including the centre tree? Use both layers.', wfs),
          ('w-box', 'Keep only points with 500000 ≤ easting ≤ 500010 and 0 ≤ northing ≤ 10. How many park and street records remain, and how many records are removed?', wfs),
          ('w-genus', 'Which Latin genus is most common in the supplied records? Give its count and share.', wfs),
          ('w-lonlat', 'Which CRS do the native coordinates use, and what longitude and latitude should I plot for park tree K1?', wfs),
          ('w-age', 'For records where both fields are present, compare stored age with 2030 minus planting year. How many disagree?', wfs),
          ('w-gap', 'Treat the crowns of park tree K1 and street tree G1 as circles. Do those circles overlap, and what is the gap between their nearest edges?', wfs)]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, s in qs:
            w.writerow([qid, 'case', 'synthetic', text, '', json.dumps(s)])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        data = build(tmp)
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        text, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            text[q.qid] = core.draft_answer(facts[q.qid])
        check('families_detected_by_structure', run.family_of(by['g-cov']) is fam_grid and run.family_of(by['w-disc']) is fam_wfs)
        check('workbook_sheet_and_extent', 'worksheet Essais; Vide is empty' in text['g-cov'] and '8 nonempty samples' in text['g-cov'] and '5 data columns' in text['g-cov']
              and '3 rows below the table' in text['g-cov'])
        check('means_with_counts', 'Mean Y1 is 13.03 for X2 = 1 (4 rows) and 17.00 for X2 = 2 (4 rows)' in text['g-mean'])
        check('join_reports_the_one_differing_cell', '8 feature tuples match' in text['g-join'] and '1 Y1 cell differs' in text['g-join'] and 'D2 holds 10.125' in text['g-join']
              and '0 Y2 cells differ' in text['g-join'])
        check('pareto_front_from_data', '7 of the 8 workbook rows are Pareto-optimal' in text['g-pareto'] and 'row 7 ' not in text['g-pareto'] and 'row 8 (Y1 = 8, Y2 = 50)' in text['g-pareto'])
        check('alpha_tie_solved', 'tie at α = 0.72' in text['g-alpha'])
        check('unit_read_from_catalogue', text['g-unit'].startswith('No: the supplied catalogue describes Y1 as "Winter Demand"') and 'litres per day' in text['g-unit'])
        check('crown_field_found_by_annotation', f'kd = 6 m' in text['w-disc'] and core.rnd(math.pi * 9) in text['w-disc'])
        check('radius_count_includes_boundary', '3 returned tree points lie within 5 metres of park tree K1' in text['w-rad'] and '2 points lie exactly 5 metres away' in text['w-rad'])
        check('box_filter_inclusive', '3 park records remain (of 3) and 1 street records remain (of 2), 4 in total, and 1 record is removed' in text['w-box'])
        check('genus_field_found_by_annotation', 'Ulmus is the most common Latin genus (gat field): 3 of the 5' in text['w-genus'] and '60.00%' in text['w-genus'])
        check('utm_inverse', 'UTM zone 31N' in text['w-lonlat'] and 'longitude 3.000000, latitude 0.000000' in text['w-lonlat'])
        check('age_rule_uses_question_year', '4 records have both fields, and 1 of them disagree' in text['w-age'])
        check('gap_between_circles', 'No: the circles do not overlap' in text['w-gap'] and '5.00 − 3 = 2.00 m' in text['w-gap'])
        check('every_fact_names_a_source_and_locator', all(f.sid and f.locator for fs in facts.values() for f in fs))
        check('drafts_pass_their_own_checks', all(core.check_answer(text[k], by[k], facts[k])['ok'] for k in text if facts[k]))
        code_ = run.main(['--data', str(data), '--out-dir', str(tmp / 'out'), '--no-model'])
        summ = json.loads((tmp / 'out' / 'summary.json').read_text(encoding='utf-8'))
        check('runner_passes', code_ == 0 and summ['answered'] == 13 and summ['source_mismatch'] == 0)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
