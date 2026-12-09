"""Contrôles sans modèle de la famille « maquette IFC et classeur d'exigences » (itération 13) sur une maquette SYNTHÉTIQUE
écrite ici : STEP IFC2X3 en millimètres, site décalé de 5,00 m en Z, pièces boîtes en BRep à facettes (dont une tournée de
30° et une en L), propriétés AR_Ruum / Pset_SpaceCommon, toit contenu dans un niveau sans pièce, classeur d'exigences minimal.
  python civic3\\selftest_iter13.py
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
import fam_ifc  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


class W:
    def __init__(self):
        self.lines, self.n = [], 100

    def add(self, txt):
        self.n += 1
        self.lines.append(f'#{self.n}= {txt};')
        return self.n

    def pt(self, *c):
        return self.add('IFCCARTESIANPOINT((' + ','.join(f'{v:.6f}' for v in c) + '))')

    def dirn(self, *c):
        return self.add('IFCDIRECTION((' + ','.join(f'{v:.6f}' for v in c) + '))')

    def place(self, parent, x, y, z, ang=0.0):
        ap = self.add(f'IFCAXIS2PLACEMENT3D(#{self.pt(x, y, z)},#{self.dirn(0, 0, 1)},#{self.dirn(math.cos(ang), math.sin(ang), 0)})')
        return self.add(f'IFCLOCALPLACEMENT({"#" + str(parent) if parent else "$"},#{ap})')

    def prism(self, outline, h):
        """BRep à facettes d'un prisme droit sur un contour plan (sens trigonométrique)."""
        bot = [self.pt(x, y, 0) for x, y in outline]
        top = [self.pt(x, y, h) for x, y in outline]
        faces = []

        def face(ids):
            lp = self.add('IFCPOLYLOOP((' + ','.join(f'#{i}' for i in ids) + '))')
            b = self.add(f'IFCFACEOUTERBOUND(#{lp},.T.)')
            return self.add(f'IFCFACE((#{b}))')
        faces.append(face(bot[::-1]))
        faces.append(face(top))
        k = len(outline)
        for i in range(k):
            faces.append(face([bot[i], bot[(i + 1) % k], top[(i + 1) % k], top[i]]))
        sh = self.add('IFCCLOSEDSHELL((' + ','.join(f'#{f}' for f in faces) + '))')
        br = self.add(f'IFCFACETEDBREP(#{sh})')
        rep = self.add(f"IFCSHAPEREPRESENTATION(#50,'Body','Brep',(#{br}))")
        return self.add(f'IFCPRODUCTDEFINITIONSHAPE($,$,(#{rep}))')

    def pset(self, objs, name, props):
        ps = []
        for k, (t, v) in props.items():
            val = f"{t}('{v}')" if t == 'IFCLABEL' else f'{t}({v})'
            ps.append(self.add(f"IFCPROPERTYSINGLEVALUE('{k}',$,{val},$)"))
        s = self.add(f"IFCPROPERTYSET('g{self.n}',#12,'{name}',$,(" + ','.join(f'#{p}' for p in ps) + '))')
        self.add(f"IFCRELDEFINESBYPROPERTIES('r{self.n}',#12,$,$,(" + ','.join(f'#{o}' for o in objs) + f'),#{s})')


def build_ifc():
    w = W()
    site_lp = w.place(None, 1000000.0, 2000000.0, 5000.0)
    site = w.add(f"IFCSITE('s1',#12,'Site',$,$,#{site_lp},$,$,.ELEMENT.,$,$,$,$,$)")
    bld_lp = w.place(site_lp, 0, 0, 0)
    bld = w.add(f"IFCBUILDING('b1',#12,'Building',$,$,#{bld_lp},$,$,.ELEMENT.,$,$,$)")
    proj = w.add("IFCPROJECT('p1',#12,'Test m\\X2\\00E4\\X0\\ja',$,$,$,'Ehitusprojekt',(#49),#40)")
    w.add(f"IFCRELAGGREGATES('a0',#12,$,$,#{proj},(#{site}))")
    w.add(f"IFCRELAGGREGATES('a1',#12,$,$,#{site},(#{bld}))")
    sts = {}
    for nm, el in (('0.korrus', 0.0), ('1.korrus', 3000.0), ('Pööning', 6200.0)):
        lp = w.place(bld_lp, 0, 0, el)
        sts[nm] = (w.add(f"IFCBUILDINGSTOREY('st{nm}',#12,'{nm}',$,$,#{lp},$,$,.ELEMENT.,{el:.1f})"), lp)
    w.add(f"IFCRELAGGREGATES('a2',#12,$,$,#{bld},(" + ','.join(f'#{s}' for s, _ in sts.values()) + '))')
    spaces = {}
    spec = [('K-1', '0.korrus', [(0, 0), (12000, 0), (12000, 2000), (0, 2000)], math.radians(30), (0, 0), 'KORIDOR', 'Communication & Access', '24,0', '-', 'uus'),
            ('A-1', '0.korrus', [(0, 0), (5000, 0), (5000, 4000), (0, 4000)], 0.0, (20000, 0), 'TUBA', 'Residential and Recreation', '20,0', '7', 'tuba'),
            ('A-2', '0.korrus', [(0, 0), (3000, 0), (3000, 2000), (0, 2000)], 0.0, (25150, 0), 'WC', 'Residential and Recreation', '6-0', '7', 'wc'),
            ('B-9', '0.korrus', [(0, 0), (6000, 0), (6000, 3000), (3000, 3000), (3000, 6000), (0, 6000)], 0.0, (40000, 0), 'ESIK', 'Office', '27,0', '7', 'esik'),
            ('C-1', '1.korrus', [(0, 0), (4000, 0), (4000, 4000), (0, 4000)], 0.0, (20000, 0), 'TUBA', 'Residential and Recreation', '0.000', '8', 'tuba')]
    for nm, st, outline, ang, (x, y), long_, cat, area, flat, k115 in spec:
        lp = w.place(sts[st][1], x, y, 0, ang)
        shp = w.prism(outline, 2800.0)
        sid = w.add(f"IFCSPACE('sp{nm}',#12,'{nm}',$,$,#{lp},#{shp},'{long_}',.ELEMENT.,.INTERNAL.,$)")
        spaces[nm] = sid
        w.pset([sid], 'Pset_SpaceCommon', {'Category': ('IFCLABEL', cat)})
        w.pset([sid], 'AR_Ruum', {'115_Kategooria': ('IFCLABEL', k115), '120_Pindala': ('IFCLABEL', area), '125_Turvatsoon': ('IFCLABEL', 'Undefined'),
                                  '720_K\\X2\\00F6\\X0\\etav_pind': ('IFCBOOLEAN', '.T.' if nm != 'A-2' else '.F.'), '722_Eluruumi_number': ('IFCLABEL', flat)})
    for st in ('0.korrus', '1.korrus'):
        kids = [spaces[s[0]] for s in spec if s[1] == st]
        w.add(f"IFCRELAGGREGATES('ag{st}',#12,$,$,#{sts[st][0]},(" + ','.join(f'#{k}' for k in kids) + '))')
    roof = w.add(f"IFCROOF('rf',#12,'Roof',$,$,#{sts['Pööning'][1]},$,$,.FLAT_ROOF.)")
    w.add(f"IFCRELCONTAINEDINSPATIALSTRUCTURE('c1',#12,$,$,(#{roof}),#{sts['Pööning'][0]})")
    head = ["ISO-10303-21;", "HEADER;FILE_DESCRIPTION(('ViewDefinition [CoordinationView_V2.0]'),'2;1');", "FILE_NAME('t.ifc','2030-01-01',(''),(''),'','','');",
            "FILE_SCHEMA(('IFC2X3'));", 'ENDSEC;', 'DATA;', "#12= IFCOWNERHISTORY($,$,$,.ADDED.,$,$,$,0);",
            '#13= IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.);', '#14= IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.);', '#40= IFCUNITASSIGNMENT((#13,#14));',
            '#45= IFCCARTESIANPOINT((0.,0.,0.));', '#46= IFCAXIS2PLACEMENT3D(#45,$,$);', "#49= IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-5,#46,$);",
            "#50= IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#49,$,.MODEL_VIEW.,$);"]
    return '\n'.join(head + w.lines + ['ENDSEC;', 'END-ISO-10303-21;']) + '\n'


def write_xlsx(path, sheets):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        rels, sh = [], []
        for k, (name, rows) in enumerate(sheets.items(), 1):
            sh.append(f'<sheet name="{name}" sheetId="{k}" r:id="rId{k}"/>')
            rels.append(f'<Relationship Id="rId{k}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{k}.xml"/>')
            xml = ''.join(f'<row r="{r}">' + ''.join(f'<c r="{c}{r}" t="inlineStr"><is><t>{v}</t></is></c>' for c, v in cells.items()) + '</row>'
                          for r, cells in sorted(rows.items()))
            z.writestr(f'xl/worksheets/sheet{k}.xml', '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       f'<dimension ref="A1:L20"/><sheetData>{xml}</sheetData></worksheet>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + ''.join(sh) + '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + ''.join(rels) + '</Relationships>')


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_if__model.ifc').write_text(build_ifc(), encoding='latin-1')
    head = {'B': 'Omadus / Atribuut', 'C': 'IFC Property Set', 'D': 'IFC reference', 'E': 'Data Type', 'F': 'Näide', 'L': 'Selgitus'}
    write_xlsx(src / 'SRC_rq__requirements.xlsx', {'AR_Ruum': {
        3: head,
        4: {'B': '120_Pindala', 'C': 'Base Quantities', 'D': 'NetFloorArea', 'E': 'IfcAreaMeasure', 'F': '15', 'L': 'Ruumi netopindala'},
        5: {'B': '125_Turvatsoon', 'C': '-', 'D': '-', 'E': 'IfcLabel', 'F': 'Punane',
            'L': 'Ruumile omistatud turvatsoon vastavalt hoone turvakontseptsioonile. Täidetakse projekti käigus ja seda kontrollitakse.'},
        6: {'B': '720_Köetav-pind', 'C': '-', 'D': '-', 'E': 'IfcBoolean', 'F': '1', 'L': 'Kas tegemist on köetava pinnaga?'}}})
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    ctx = ('Supplied IFC and modelling-requirements workbook. Space IDs refer to IfcSpace.Name; flat labels to AR_Ruum.722_Eluruumi_number. Geometry in metres. '
           'Question-defined area-label sums use valid decimal-comma AR_Ruum.120_Pindala values as m²; invalid values remain invalid.')
    qs = [('charge', 'For a hypothetical budget, charge €10 per m² of corridor K-1’s modelled horizontal footprint. What is the charge, and is a €200 budget sufficient?'),
          ('bbox', 'For corridor K-1, would using its model-world axis-aligned bounding rectangle as floor area overstate the modelled horizontal footprint?'),
          ('touch', 'Do the horizontal body footprints of rooms A-1 and A-2 touch? Give their shortest planar separation in metres.'),
          ('lshape', 'For room B-9, compare its modelled horizontal body footprint with its reported custom-area label.'),
          ('repl', 'The footprint geometry of room A-2 appears close to 6 m². Does that authorise us to replace its reported “6-0” area label?'),
          ('z', 'What are the minimum and maximum model-world Z coordinates of room C-1’s body, in metres, and its vertical span?'),
          ('unit', '0.korrus has a declared elevation of zero, but room A-1’s body starts at model-world Z=5.00 m. Is that alone evidence of a unit error?'),
          ('flats', 'Does counting IfcSpace entities tell us the number of apartments? Give the space count and the number of distinct nonblank flat-label values.'),
          ('heat', 'For the supplied space inventory, how many spaces are marked heated, and how many are explicitly unheated?'),
          ('cats', 'How is the model’s IfcSpace inventory divided across the standard Pset_SpaceCommon.Category values?'),
          ('fsum', 'For flat label 7, also require the standard category “Residential and Recreation”. What is the sum, and what would the unfiltered selection include?'),
          ('fsel', 'I need the spaces assigned flat label 7. Which space names belong to that selection, including any entry that a room-name-prefix filter would miss?'),
          ('ssum', 'What is the sum for spaces aggregated by 0.korrus? Keep this separate from a certified net floor area.'),
          ('scomp', 'Can we produce a complete reported-area total for 1.korrus without repairing source values?'),
          ('sdiff', 'How far above 0.korrus is the declared Pööning level? Please give the difference in metres.'),
          ('storeys', 'The file contains three storey entities. How many actually have IfcSpace children through aggregation, and would an empty space list for Pööning prove there is no roof?'),
          ('custom', 'For space A-1, what do the model’s standard space category and its custom 115_Kategooria field each say?'),
          ('zone', 'The security-zone field for room A-1 says “Undefined”. Can we tell visitors that this room has unrestricted public access?'),
          ('phase', 'Could we describe this export as an as-built record? What project-phase label does the file actually supply?'),
          ('units', 'Which IFC schema and project length and area units does it declare? Should all area values be converted from square millimetres?'),
          ('names', 'Would exact property-name matching reliably join the workbook’s heated-area requirement to the export?'),
          ('example', 'A colleague copied 15 from the requirements sheet as the area of corridor K-1. Is that the corridor’s recorded area?'),
          ('nfa', 'Does the export actually supply that as a typed NetFloorArea quantity? Compare the required location/type with what the model contains.')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps([m['Source_ID'] for m in man])])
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
        check('family_detected_by_structure', all(run.family_of(q) is fam_ifc for q in qs))
        check('footprint_charge', 'footprint is 24.00 m²' in T['charge'] and '€240.00' in T['charge'] and T['charge'].count('No:') == 1)
        bw, bh = 12 * math.cos(math.radians(30)) + 2 * math.sin(math.radians(30)), 12 * math.sin(math.radians(30)) + 2 * math.cos(math.radians(30))
        check('rotated_bounding_rectangle', f'{bw * bh:,.2f} m²' in T['bbox'] and f'{100 * (bw * bh - 24) / 24:,.2f}%' in T['bbox'])
        check('footprint_separation', 'do not touch' in T['touch'] and 'separation is 0.15 m' in T['touch'])
        check('l_shaped_footprint', 'footprint is 27.00 m²' in T['lshape'] and '"27,0"' in T['lshape'])
        check('label_not_rewritten', T['repl'].startswith('No:') and '"6-0"' in T['repl'] and '6.00 m²' in T['repl'])
        check('z_range_world', 'Z = 8.00 m to Z = 10.80 m' in T['z'] and 'span of 2.80 m' in T['z'])
        check('site_offset_not_unit_error', T['unit'].startswith('No:') and 'site placement itself sits at Z = 5.00 m' in T['unit'])
        check('spaces_vs_flats', '5 IfcSpace entities but 2 distinct' in T['flats'])
        check('heated_counts', T['heat'].startswith('4 of the 5') and '1 are explicitly FALSE' in T['heat'])
        check('category_counts', '"Residential and Recreation" 3' in T['cats'] and '"Office" 1' in T['cats'])
        check('flat_category_sum', 'the sum is 20.00 m² over A-1 (20,0), A-2 (6-0)' in T['fsum'] and 'B-9 (ESIK, "Office", 27,0)' in T['fsum'] and '47.00 m²' in T['fsum'])
        check('flat_selection_prefix', '3 spaces carry flat label 7: A-1, A-2, B-9' in T['fsel'] and 'would miss A-1 (TUBA), A-2 (WC), B-9 (ESIK)' in T['fsel'])
        check('storey_sum', 'aggregated by 0.korrus is 71.00 m² from 3 valid' in T['ssum'] and 'A-2 ("6-0")' in T['ssum'])
        check('storey_incomplete', T['scomp'].startswith('No: 1.korrus aggregates 1 spaces; 0 have valid') and '"0.000"' in T['scomp'])
        check('storey_difference_mm', 'Pööning is 6.20 m above 0.korrus' in T['sdiff'])
        check('storeys_and_roof', '2 of the 3 storeys' in T['storeys'] and '1 IfcRoof' in T['storeys'])
        check('category_vs_custom', '"Residential and Recreation"' in T['custom'] and '"tuba"' in T['custom'])
        check('security_zone', T['zone'].startswith('No:') and 'turvakontseptsioonile' in T['zone'])
        check('phase_decoded', '"Ehitusprojekt"' in T['phase'] and 'Test mäja' in T['phase'])
        check('units_schema', 'IFC2X3' in T['units'] and 'millimetre' in T['units'] and 'square metre' in T['units'])
        check('name_mismatch', '"720_Köetav-pind"' in T['names'] and '"720_Köetav_pind"' in T['names'])
        check('requirement_example', T['example'].startswith('No: 15 is the example value') and '"24,0"' in T['example'])
        check('netfloorarea_missing', '"Base Quantities"' in T['nfa'] and '(found on 0)' in T['nfa'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        miss = [k for k in T if not facts[k]]
        if miss:
            print('sans faits :', miss)
        bad = [k for k in T if facts[k] and not core.check_answer(T[k], by[k], facts[k])['ok']]
        if bad:
            print('contrôles en échec :', bad)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
