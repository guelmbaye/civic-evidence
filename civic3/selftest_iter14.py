"""Contrôles sans modèle de la famille « extrait RNB » (itération 14) sur des fichiers SYNTHÉTIQUES écrits ici : autre ville
(INSEE 99999), autres identifiants, liste de pages au lieu d'une liste plate, rectangles exacts en Lambert-93 ramenés en
WGS84 par la projection inverse (écrite ici, indépendante du sens direct de la famille), un trou, deux points sans contour,
une adresse partagée, des seuils et tarifs différents.
  python civic3\\selftest_iter14.py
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
import fam_rnb  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


# ---------------------------------------------------------------- Lambert-93 inverse (itération sur la latitude conforme)
A, RF = 6378137.0, 298.257222101
F_ = 1 / RF
E = math.sqrt(2 * F_ - F_ * F_)


def tsfn_classic(phi):
    s = math.sin(phi)
    return math.tan(math.pi / 4 - phi / 2) / ((1 - E * s) / (1 + E * s)) ** (E / 2)


def msfn(phi):
    return math.cos(phi) / math.sqrt(1 - (E * math.sin(phi)) ** 2)


P1, P2, P0, L0 = (math.radians(v) for v in (49.0, 44.0, 46.5, 3.0))
NN = (math.log(msfn(P1)) - math.log(msfn(P2))) / (math.log(tsfn_classic(P1)) - math.log(tsfn_classic(P2)))
FF = msfn(P1) / (NN * tsfn_classic(P1) ** NN)
RHO0 = A * FF * tsfn_classic(P0) ** NN


def inv(x, y):
    dx, dy = x - 700000.0, RHO0 - (y - 6600000.0)
    rho = math.hypot(dx, dy)
    th = math.atan2(dx, dy)
    t = (rho / (A * FF)) ** (1 / NN)
    phi = math.pi / 2 - 2 * math.atan(t)
    for _ in range(30):
        s = math.sin(phi)
        phi = math.pi / 2 - 2 * math.atan(t * ((1 - E * s) / (1 + E * s)) ** (E / 2))
    return math.degrees(th / NN + L0), math.degrees(phi)


BASE = (650000.0, 6860000.0)


def rect(x0, y0, w, h):
    pts = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h), (x0, y0)]
    return [list(inv(BASE[0] + x, BASE[1] + y)) for x, y in pts]


def point(x, y):
    return {'type': 'Point', 'coordinates': list(inv(BASE[0] + x, BASE[1] + y))}


def addr(aid, num, rep, street, ban=True, zipc='99001', src='BAN'):
    return {'id': aid, 'ban_id': ('b-' + aid) if ban else None, 'source': src, 'street_number': num, 'street_rep': rep, 'street': street,
            'city_name': 'Testville', 'city_zipcode': zipc, 'city_insee_code': '99999'}


def ext(src, eid, when='2024-03-01T10:00:00+00:00'):
    return {'id': eid, 'source': src, 'created_at': when, 'source_version': f'{src}_2022_01'}


# (identifiant, contour en mètres ou None, marqueur, adresses, références, parcelles, is_active)
B = [('TSTB00000001', [rect(0, 0, 40, 25)], (20, 12.5),
      [addr('99999_0001_00002', '2', None, 'Rue du Moulin'), addr('99999_0001_00004', '4', None, 'Rue du Moulin'),
       addr('99999_0001_00006', '6', '', 'rue du moulin', ban=False, src='bdnb')],
      [ext('bdnb', 'bdnb-bc-T1'), ext('bdtopo', 'BATIMENT000000T1', '2024-05-02T08:00:00+00:00')], [('99999000AB0001', 0.6), ('99999000AB0002', 0.35)], True),
     ('TSTB00000002', [rect(100, 0, 30, 20), rect(110, 5, 10, 5)], (115, 10),
      [addr('99999_0002_00010', '10', None, 'Rue des Essais', zipc='99002'), addr('99999_0002_00010_ter', '10', 'TER', 'Rue des Essais', zipc='99002')],
      [ext('bdnb', 'bdnb-bc-T2')], [('99999000AB0003', 1.0)], True),
     ('TSTB00000003', None, (300, 0), [], [ext('bdnb', 'bdnb-bc-T3')], [], True),
     ('TSTB00000004', [rect(0, 100, 12, 10)], (6, 105), [addr('99999_0003_00005', '5', None, 'Allée Commune')],
      [ext('bdnb', 'bdnb-bc-T4'), ext('bdtopo', 'BATIMENT000000T4')], [('99999000AB0004', 1.0)], True),
     ('TSTB00000005', [rect(27, 100, 8, 10)], (31, 105), [addr('99999_0003_00005', '5', None, 'Allée Commune')],
      [ext('bdnb', 'bdnb-bc-T5'), ext('bdtopo', 'BATIMENT000000T5')], [('99999000AB0005', 1.0)], False),
     ('TSTB00000006', [rect(500, 500, 50, 44)], (525, 522), [addr('IMB/99999/X/1', '7', '', 'avenue test', ban=False, zipc='', src='bdnb')],
      [ext('bdnb', 'bdnb-bc-T6'), ext('bdtopo', 'BATIMENT000000T6')], [('99999000AB0006', 0.3), ('99999000AB0007', 0.5), ('99999000AB0008', 0.2)], True),
     ('TSTB00000007', None, (0, -400), [], [ext('bdnb', 'bdnb-bc-T7')], [], True)]


def native(b, plots=False):
    bid, polys, mk, ads, exs, pl, act = b
    o = {'rnb_id': bid, 'status': 'constructed', 'point': point(*mk),
         'shape': {'type': 'MultiPolygon', 'coordinates': [polys]} if polys else point(*mk),
         'addresses': ads, 'ext_ids': exs, 'is_active': act}
    if plots:
        o['plots'] = [{'id': i, 'bdg_cover_ratio': r} for i, r in pl]
    o['validated_by'] = []
    return o


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    rec = [native(b) for b in B]
    (src / 'SRC_r1__Records.json').write_text(json.dumps([rec[:3], rec[3:6], rec[6:]]), encoding='utf-8')     # pages de résultats
    (src / 'SRC_d1__BuildingDetails.json').write_text(json.dumps([native(b, True) for b in B]), encoding='utf-8')
    fc = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'id': o['rnb_id'], 'geometry': o['shape'],
                                                     'properties': {k: v for k, v in o.items() if k != 'shape'}} for o in rec]}
    (src / 'SRC_g1__Buildings.geojson').write_text(json.dumps(fc), encoding='utf-8')
    col = {'publisher': 'Test', 'city_filter': {'insee_code': '99999', 'city_name': 'Testville'},
           'selection_method': 'Consecutive native API cursor prefix: 3 pages of 3 objects; acquisition stopped early.',
           'continuation_available': True, 'random_sample': False, 'city_complete': False, 'acquired_date': '2026-01-15'}
    (src / 'SRC_c1__Collection.json').write_text(json.dumps(col), encoding='utf-8')
    (src / 'SRC_s1__SourceGuide.txt').write_text(
        'Test guide. Join records by rnb_id. is_active concerns the RNB identifier; status describes physical state. '
        'ext_ids provides external reference identifiers, their source/version and the timestamp when each link was created. '
        'bdg_cover_ratio is the share of the building covered by that parcel, not the share of parcel area built on. '
        'These are not ownership or fiscal assignments; alignment can produce small intersections. '
        'No height, measured roof surface, occupancy or metered energy consumption is added.', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    qs = [('flat', 'If I independently flatten both addresses and ext_ids for TSTB00000002 and join those lists on its RNB ID, how many output rows do I get?'),
          ('owner', 'Can we identify the owner of TSTB00000006 from the parcel links in this package?'),
          ('srcs', 'For TSTB00000001, how many address links come from BAN and how many from bdnb? Also count the links with no ban_id.'),
          ('same', 'Are 10 and 10 TER Rue des Essais linked to the same RNB building? Give me the building and the two address IDs.'),
          ('pair', 'We can survey exactly two supplied buildings with known polygon footprints, with their combined area capped at 1,500 m². Which pair gives the greatest combined area?'),
          ('pts', 'Which buildings still need an outline before we can measure their footprints? I mean the records whose shape is only a point.'),
          ('act', 'Could we use is_active as if it meant “currently occupied”? What do that field and status tell us?'),
          ('big', 'Which supplied building has the largest measurable footprint, and how large is it in square metres?'),
          ('nobt', 'Which supplied buildings have a BDNB external reference but no BD Topo external reference? List the RNB IDs and give the count.'),
          ('plc', 'For TSTB00000006, how many parcel links were returned? Which parcel covers the largest share of its building geometry, and what percentage is that?'),
          ('crt', 'Someone used the created_at value on TSTB00000001’s BD Topo link as its construction date. What does that timestamp actually date?'),
          ('rad', 'Our hypothetical inspection zone is 120 metres from TSTB00000001’s marker, measured as straight lines in EPSG:2154. Which other supplied markers fall inside or on that limit?'),
          ('map', 'I am putting TSTB00000006 on a web map. What are its marker longitude and latitude in the supplied WGS84 record, and which field should I use for the outline?'),
          ('ref', 'I need to match TSTB00000004 to the supplied BD Topo reference. What external ID and source version are recorded?'),
          ('cnt', 'Before I import this extract, how many building records are there, and do any RNB IDs repeat?'),
          ('mean', 'What is the average footprint among buildings with a polygon? Please give the denominator as well as the mean.'),
          ('share', 'What percentage of the supplied buildings can we include in a polygon-footprint total, and how many would be left out?'),
          ('hole', 'The outline for TSTB00000002 has an internal hole. By how many square metres would its footprint be overstated if we filled that hole?'),
          ('dash', 'Can I label the dashboard “all buildings in Testville” using this download? What does the collection record actually support?'),
          ('bud', 'Suppose we visit every supplied building with more than one address link. Charge €100 per building plus €25 for each of its supplied address links. What budget?'),
          ('queue', 'I need separate cleanup queues: buildings with no address at all, and buildings that have an address but are missing at least one ban_id. How many go in each?'),
          ('pv', 'For an illustrative PV screen on TSTB00000006, treat 50% of its projected footprint as usable, install 0.15 kWp per usable square metre and assume 1,000 kWh per kWp each year.'),
          ('short', 'For a shortlist, keep supplied buildings with footprint area over 500 m², at least two address links and at least two parcel links. Which RNB IDs satisfy all three?'),
          ('near', 'Starting at the marker for TSTB00000004, which other supplied building marker is closest? Give the RNB ID and straight-line EPSG:2154 distance.'),
          ('gap', 'Compare TSTB00000001 with TSTB00000006: what is the marker-to-marker distance, and what is the shortest gap between their supplied building geometries?'),
          ('merge', 'Two requests mention 5 Allée Commune. Which RNB building IDs are linked to that address here, and is the shared address enough to merge them?'),
          ('ovl', 'For the two buildings linked to 5 Allée Commune, how far apart are their markers, and how much do their supplied footprints overlap?'),
          ('ha', 'Add up the footprint areas we can actually measure from this extract. What is the total in hectares, keeping any holes excluded?'),
          ('ppct', 'Roughly what percentage of TSTB00000001 lies on parcel 99999000AB0001? Does that number also tell us what percentage of the parcel is built on?'),
          ('psum', 'For a bookkeeping estimate on TSTB00000001, assume the returned parcel pieces do not overlap and use their ratios as given. What coverage percentage do they sum to, and how much of the projected footprint is left outside them?'),
          ('post', 'We will post one letter per distinct address ID in the supplied extract, at €1.50 per letter. What is the postage bill, and how much does deduplicating save?'),
          ('zip', 'Which nonblank postal codes appear in the supplied address links, and what commune INSEE code is recorded for those addresses?')]
    ctx = ('Supplied RNB Testville cohort and matching details. Planar geometry uses EPSG:2154 metres and unchanged source geometry. Counts and IDs are exact; '
           'round derived figures to two decimals, except hectares to five decimals.')
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps([m['Source_ID'] for m in man])])
    return data


def main():
    # projection : origine, point de référence (valeur de la bibliothèque de référence), aller-retour
    check('l93_origin', all(abs(a - b) < 1e-6 for a, b in zip(fam_rnb.l93(3.0, 46.5), (700000.0, 6600000.0))))
    check('l93_reference_point', all(abs(a - b) < 1e-6 for a, b in zip(fam_rnb.l93(2.35, 48.85), (652301.5648305281, 6861302.725899576))))
    rt = [fam_rnb.l93(*inv(x, y)) for x, y in [(650000.0, 6860000.0), (1050000.0, 6200000.0), (200000.0, 7100000.0)]]
    check('l93_round_trip', all(abs(a - x) < 1e-6 and abs(b - y) < 1e-6 for (a, b), (x, y) in zip(rt, [(650000.0, 6860000.0), (1050000.0, 6200000.0), (200000.0, 7100000.0)])))
    check('half_cent_rule', fam_rnb.n(12.3450000004) == '12.345' and fam_rnb.n(12.344) == '12.34' and fam_rnb.n(4002.49) == '4,002.49')
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_structure', all(run.family_of(q) is fam_rnb for q in qs))
        check('flatten_join', '2 × 1 = 2 rows' in T['flat'] and 'represent 1 building' in T['flat'])
        check('owner_no', T['owner'].startswith('No:') and '3 parcel links' in T['owner'] and '99999000AB0007, covers 50.00%' in T['owner'])
        check('address_sources', '3 address links: 2 from BAN and 1 from bdnb' in T['srcs'] and '1 of them has no ban_id (99999_0001_00006)' in T['srcs'])
        check('same_building', T['same'].startswith('Yes:') and 'TSTB00000002' in T['same'] and '99999_0002_00010_ter' in T['same'])
        check('pair_cap', 'TSTB00000001 (1,000.00 m²) and TSTB00000004 (120.00 m²), together 1,120.00 m²' in T['pair'])
        check('point_only', '2 of the 7 records' in T['pts'] and 'TSTB00000003 and TSTB00000007' in T['pts'])
        check('is_active', T['act'].startswith('No:') and '6 have is_active = true and 1 has is_active = false' in T['act'])
        check('largest', 'TSTB00000006 has the largest measurable footprint, 2,200.00 m²' in T['big'] and 'TSTB00000001 at 1,000.00 m²' in T['big'])
        check('bdnb_without_bdtopo', '3 supplied buildings' in T['nobt'] and 'TSTB00000002, TSTB00000003 and TSTB00000007' in T['nobt'])
        check('parcel_links', 'returns 3 parcel links' in T['plc'] and '99999000AB0007' in T['plc'] and '50.00%' in T['plc'])
        check('created_at', T['crt'].startswith('No: 2024-05-02T08:00:00+00:00') and 'no construction date' in T['crt'])
        d14 = math.hypot(20 - 6, 12.5 - 105)
        check('radius', '3 other supplied markers' in T['rad'] and f'TSTB00000004 ({d14:.2f} m)' in T['rad'] and 'TSTB00000005' in T['rad']
              and 'TSTB00000002' in T['rad'] and 'The next marker, TSTB00000003' in T['rad'])
        lon, lat = inv(BASE[0] + 525, BASE[1] + 522)
        check('web_map', f'longitude {lon!r}' in T['map'] and 'shape field (here a MultiPolygon)' in T['map'])
        check('ext_reference', 'BATIMENT000000T4, source_version bdtopo_2022_01' in T['ref'])
        check('record_count', '7 building records with 7 distinct RNB IDs' in T['cnt'] and 'no RNB ID repeats' in T['cnt'])
        check('mean', '3,950.00 m² / 5 buildings with a polygon = 790.00 m²' in T['mean'] and '564.29 m² over 7' in T['mean'])
        check('polygon_share', '5 of the 7 supplied buildings (71.43%)' in T['share'] and '2 would be left out' in T['share'])
        check('hole', 'by 50.00 m²' in T['hole'] and '600.00 m² filled against 550.00 m²' in T['hole'])
        check('collection', T['dash'].startswith('No:') and 'city_complete = false' in T['dash'] and '3 pages of 3 objects' in T['dash'] and 'Testville (INSEE 99999)' in T['dash'])
        check('visit_budget', '2 supplied buildings' in T['bud'] and '5 address links' in T['bud'] and '= €325' in T['bud'])
        check('cleanup', '2 buildings have no address link at all, and 2 other buildings' in T['queue'] and 'remaining 3 of the 7' in T['queue'])
        check('pv', '2,200.00 m²' in T['pv'] and '1,100.00 m²' in T['pv'] and '165.00 kWp' in T['pv'] and '165,000.00 kWh' in T['pv'])
        check('shortlist', T['short'].startswith('1 supplied building satisfies') and 'TSTB00000001 (1,000.00 m², 3 address links, 2 parcel links)' in T['short'])
        check('nearest', 'TSTB00000005, 25.00 m away' in T['near'])
        dm = math.hypot(525 - 20, 522 - 12.5)
        dg = math.hypot(500 - 40, 500 - 25)
        check('marker_gap', f'{dm:,.2f} m' in T['gap'] and f'{dg:,.2f} m' in T['gap'])
        check('shared_address', 'linked to 2 RNB buildings' in T['merge'] and 'TSTB00000004 and TSTB00000005' in T['merge'] and '120.00 m² and 80.00 m²' in T['merge']
              and '15.00 m apart' in T['merge'])
        check('overlap', 'markers are 25.00 m apart and the footprints overlap by 0.00 m²' in T['ovl'] and '15.00 m apart' in T['ovl'])
        check('hectares', '3,950.00 m²' in T['ha'] and '0.39500 ha' in T['ha'])
        check('parcel_share', 'About 60.00% of TSTB00000001 lies on parcel 99999000AB0001' in T['ppct'] and 'No:' in T['ppct'])
        check('ratio_sum', '95.00%' in T['psum'] and '= 50.00 m²' in T['psum'])
        check('postage', '8 address rows but 7 distinct address IDs' in T['post'] and '€10.50' in T['post'] and 'saves €1.50' in T['post'])
        check('postal_codes', '2 nonblank postal codes: 99001 (5 links) and 99002 (2 links)' in T['zip'] and '1 link has a blank' in T['zip'] and 'INSEE code 99999' in T['zip'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
        miss = [k for k in T if not facts[k]]
        if miss:
            print('sans faits :', miss)
            for k in miss:
                print('  ', by[k].text)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
