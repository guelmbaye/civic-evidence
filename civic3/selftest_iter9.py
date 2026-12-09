"""Contrôles sans modèle de la famille « registre et inventaire d'arbres » (itération 9) sur des fichiers SYNTHÉTIQUES écrits
ici : autres numéros d'arbre, autre rue, autres années, une couronne en nœud papillon. Les points de référence EPSG:2056 ont
été calculés à part avec pyproj (EPSG:4326 -> EPSG:2056, x/y).
  python civic3\\selftest_iter9.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_zurich  # noqa: E402
import run  # noqa: E402

RESULTS = []
REF = [((8.5400, 47.3700), (2683186.2855802407, 1247156.744091096)), ((8.5401, 47.3700), (2683193.8380345614, 1247156.850103815)),
       ((8.5400, 47.3709), (2683184.8812018144, 1247256.7979796669))]


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def pt(lon, lat):
    return {'type': 'Point', 'coordinates': [lon, lat]}


def square(lon, lat, d, bow=False):
    ring = [[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]
    if bow:
        ring = [[lon, lat], [lon + d, lat + d], [lon + d, lat], [lon, lat + d], [lon, lat]]
    return {'type': 'MultiPolygon', 'coordinates': [[ring]]}


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    reg, inv = [], []
    rows = [('AA-1', 8.5400, 47.3700, 1990, 'Strassenbaum', 'Strassenbaum', 'Hauptweg 5', 'Tilia', 'Eingemessen', 'Altstadt'),
            ('AA-2', 8.5401, 47.3700, 2005, 'Strassenbaum', 'Strassenbaum (A)', 'Hauptweg 5', 'Tilia', 'Unbekannte Qualität', 'Altstadt'),
            ('AA-3', 8.5400, 47.3709, None, 'Parkbaum', 'Grünanlage', 'Hauptweg 5', 'Acer', 'Bildschirmeingabe', 'Altstadt'),
            ('AA-4', 8.5500, 47.3800, 2012, 'Parkbaum', 'Grünanlage', 'Nebenweg 1', 'Acer', 'Eingemessen', 'ausserhalb Stadtgebiet'),
            ('AA-5', 8.5600, 47.3900, 1970, 'Parkbaum', 'Obst', None, 'Malus', 'Bildschirmeingabe', 'Altstadt')]
    for k, (bn, lon, lat, pj, kat, st, strasse, gat, gen, qu) in enumerate(rows, 1):
        reg.append({'type': 'Feature', 'id': f'kat.{k}', 'geometry': pt(lon, lat), 'properties': {
            'baumnummer': bn, 'pflanzjahr': pj, 'kategorie': kat, 'status': st, 'strasse': strasse, 'baumgattunglat': gat, 'genauigkeit': gen,
            'quartier': qu, 'geometrie_gdo': None, 'objectid': k, 'kronendurchmesser': 8 if k % 2 else 12, 'baumnamedeu': f'Baum {k}'}})
    for k, bn in enumerate(['BK_AA-1', 'BK_AA-2', 'BK_ZZ-9', 'TLM3D_EB-1', 'TLM3D_EB-2', 'TLM3D_EB-3'], 1):
        tl = bn.startswith('TLM3D_')
        inv.append({'type': 'Feature', 'id': f'inv.{k}', 'geometry': pt(8.54 + k / 1000, 47.37), 'properties': {
            'baumnummer': bn, 'pflanzjahr': None if tl or k == 3 else 2000, 'uuid_tlm3d': '{X}' if tl else None, 'x': 1.0, 'y': 2.0,
            'genauigkeit': 'TLM3D - Einzelbäume' if tl else 'Eingemessen', 'datenstand': '202301010000', 'objectid': k}})
    (src / 'SRC_rg__register.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'bbox': [8.5, 47.3, 8.6, 47.4], 'features': reg}), encoding='utf-8')
    (src / 'SRC_iv__inventory.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': inv}), encoding='utf-8')
    crowns = [{'type': 'Feature', 'geometry': square(8.5400, 47.3700, 0.0001), 'properties': {'baumnummer': 'AA-2', 'objectid': 1, 'objid': '7', 'geometrie_gdo': None}},
              {'type': 'Feature', 'geometry': square(8.5410, 47.3700, 0.0002), 'properties': {'baumnummer': 'AA-5', 'objectid': 2, 'objid': '8', 'geometrie_gdo': None}},
              {'type': 'Feature', 'geometry': square(8.5420, 47.3700, 0.0001, bow=True), 'properties': {'baumnummer': 'AA-4', 'objectid': 3, 'objid': '9', 'geometrie_gdo': None}}]
    (src / 'SRC_cr__crown-view.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'bbox': [8.5, 47.3, 8.6, 47.4], 'features': crowns}), encoding='utf-8')
    parts = [{'type': 'Feature', 'geometry': {'type': 'MultiPolygon', 'coordinates': [[[[8.54, 47.37, 400.0], [8.5401, 47.37, 400.0], [8.5401, 47.37, 403.25], [8.54, 47.37, 400.0]]]]},
              'properties': {'baumnummer': 'BK_AA-1', 'baumteil': 'Stamm', 'hoehe_baum_total': 15.0}}]
    (src / 'SRC_pt__parts.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': parts}), encoding='utf-8')
    (src / 'SRC_ht__count.xml').write_text('<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs" timeStamp="2030-01-01T00:00:00" numberOfFeatures="12"></wfs:FeatureCollection>',
                                           encoding='utf-8')
    meta_r = {'result': {'dateLastUpdated': '01.06.2030', 'updateInterval': ['woechentlich'], 'spatialRelationship': 'Teststadt',
                         'notes': 'Im Baumkataster werden alle städtischen Bäume im Strassenraum erfasst.\nErgänzt wird das Baumkataster durch private Bäume.',
                         'sszBemerkungen': 'Die Standortgenauigkeit beträgt <1cm bis 30cm.\nPrivate Bäume und Bäume in Grünanlagen sind meist mit 0.5 bis 2m erfasst.\n'
                                           'Die Kronendurchmesser im Baumkataster sind unvollständig und nur geschätzt. Bei Bäumen bei denen kein Kronendurchmesser '
                                           'vorhanden ist, wird ein Durchmesser von 8m verwendet.'}}
    meta_i = {'result': {'dateLastUpdated': '02.01.2023', 'updateInterval': ['jaehrlich'],
                         'notes': 'Stadtweites Bauminventar basierend auf dem Baumkataster von GSZ und dem Landschaftsmodell von swisstopo (TLM3D)\n'
                                  'Zu Baumstandorten auf Privatgrund sind bisher keinerlei Informationen vorhanden.',
                         'sszBemerkungen': 'Diese Geometrie wird in den Stamm und die Krone aufgeteilt.\n- Baumkataster von GSZ; Datenstand 2022\n- TLM3D; Datenstand 2020\n'}}
    (src / 'SRC_mr__register-meta.json').write_text(json.dumps(meta_r, ensure_ascii=False), encoding='utf-8')
    (src / 'SRC_mi__inventory-meta.json').write_text(json.dumps(meta_i, ensure_ascii=False), encoding='utf-8')
    (src / 'SRC_gd__Guide.txt').write_text('Register and inventory point files are frozen. Do not repair invalid geometries or silently drop them. Use native nulls without '
                                           'filling them. Count records, not inferred physical trees.\n', encoding='utf-8')
    # le chargeur ne lit les couches que si une source JSON dépasse 1 Mo : on ajoute une couche de remplissage hors rôle
    (src / 'SRC_zz__padding.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': None,
                                                             'properties': {'pad': 'x' * 100}}] * 12000}), encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    ctx = 'Frozen synthetic snapshots. Planar measures use EPSG:2056 metres, radius boundaries included.'
    qs = [('z-tot', 'The two point files have quite different totals. What are they?'),
          ('z-ns', 'How many inventory IDs come from each of its BK_ and TLM3D_ namespaces? Are they interchangeable?'),
          ('z-keys', 'For a string audit, remove exactly the leading BK_ from inventory IDs and compare those keys with register baumnummer values. How many keys occur only in the register and only in the inventory BK_ group?'),
          ('z-oid', 'A colleague joined the crown drawing to the register using objectid. Check objectid 1 in each.'),
          ('z-valid', 'Before unioning the supplied crown drawing, validate its 2D polygons in our projected system. Which tree’s geometry fails?'),
          ('z-area', 'Compare the supplied crown footprints for AA-2 and AA-5. Which has the largest planar area?'),
          ('z-rad', 'Suppose we review every register location within 100 m of AA-1, including the anchor. How many records are in that circle?'),
          ('z-near', 'Which other register entry is nearest to AA-1, and how far away is it?'),
          ('z-genus', 'Among register entries whose strasse is exactly Hauptweg 5, which native genus is most common?'),
          ('z-share', 'Among register entries whose strasse is exactly Hauptweg 5 and whose planting year is known, what share were planted in 2000 or later?'),
          ('z-out', 'If the brief says to exclude rows labelled ausserhalb Stadtgebiet, how many register records remain?'),
          ('z-street', 'Why do I get a different street-tree count from kategorie and status?'),
          ('z-uuid', 'Lots of inventory rows have an empty uuid_tlm3d. Are those invalid trees?'),
          ('z-noyear', 'How many inventory entries have no planting year? Would an unknown planting year mean newly planted trees?'),
          ('z-3d', 'For BK_AA-1, what vertical extent does the supplied Stamm geometry have?'),
          ('z-twice', 'The service reports 12 3D features but only 6 inventory points. Have we found twice as many trees in 3D?'),
          ('z-gdo', 'geometrie_gdo is empty all the way down the register. Have we lost all the tree locations?'),
          ('z-8m', 'An export shows an eight-metre crown diameter. Can I safely say someone measured an eight-metre crown there?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps([m['Source_ID'] for m in man])])
    return data


def main():
    check('lv95_matches_pyproj_reference', all(max(abs(a - b) for a, b in zip(fam_zurich.lv95(*ll), en)) < 1e-6 for ll, en in REF))
    d12 = math.hypot(REF[1][1][0] - REF[0][1][0], REF[1][1][1] - REF[0][1][1])
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_zurich for q in qs))
        check('totals', 'has 5 records and the inventory point file 6' in T['z-tot'] and 'older file (last updated 02.01.2023, against 01.06.2030' in T['z-tot'])
        check('namespaces', '3 BK_ IDs and 3 TLM3D_ IDs' in T['z-ns'])
        check('key_audit', '2 of them also occur' in T['z-keys'] and '3 keys occur only in the register and 1 only in the inventory BK_ group' in T['z-keys'])
        check('objectid_not_a_key', 'objectid 1 is not a valid match' in T['z-oid'] and 'AA-2 is register objectid 2' in T['z-oid'])
        check('bow_tie_detected', 'tree AA-4' in T['z-valid'] and 'should not be dropped quietly' in T['z-valid'])
        check('largest_crown', T['z-area'].startswith('AA-5 has the largest'))
        check('radius_counts_anchor', '2 register records lie within 100 m of AA-1' in T['z-rad'] and 'nearest one left out is 100.06 m away' in T['z-rad'])
        check('nearest_planar_lv95', f'is AA-2 (Baum 2), {d12:.2f} m away' in T['z-near'])
        check('street_genus', 'is Tilia, with 2 entries' in T['z-genus'])
        check('street_share_known_years', '1 of 2' in T['z-share'] and '50.00%' in T['z-share'])
        check('label_filter', 'leaves 4 of the 5' in T['z-out'] and 'not a boundary overlay' in T['z-out'])
        check('kategorie_vs_status', 'gives 2 register records and status = "Strassenbaum" gives 1' in T['z-street'])
        check('empty_uuid_is_register_part', '3 inventory rows have an empty uuid_tlm3d' in T['z-uuid'])
        check('inventory_missing_years', '4 of the 6 inventory entries have no planting year' in T['z-noyear'])
        check('stamm_extent', 'spans 3.25 m vertically' in T['z-3d'] and 'hoehe_baum_total is 15.0 m' in T['z-3d'])
        check('two_parts_per_tree', 'exactly 2 features per point' in T['z-twice'])
        check('locations_in_geometry', 'geometrie_gdo is null in 5 of the 5' in T['z-gdo'])
        check('default_crown_8m', 'Durchmesser von 8m' in T['z-8m'] and '3 of the 5 records have kronendurchmesser = 8' in T['z-8m'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
