"""Contrôles sans modèle des familles de l'itération 5 (NeTEx / horaires de gares, pages CityJSON, archives GTFS,
GeoJSON sans géométrie) sur des jeux SYNTHÉTIQUES écrits ici : autres gares, autres bâtiments, autres lignes et
horaires que ceux du concours. Vérifie aussi le garde-fou de taille du fichier.
  python civic3\\selftest_iter5.py
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_cityjson  # noqa: E402
import fam_gtfs  # noqa: E402
import fam_nullgeo  # noqa: E402
import fam_sncf  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


G = ['11111111-1111-1111-1111-11111111111' + str(i) for i in range(4)]
E = ['eeeeeeee-0000-0000-0000-00000000000' + str(i) for i in range(5)]


def netex(stops):
    body = ''
    for name, guid, eqs, quays in stops:
        eq = ''.join(f'<EquipmentPlace id="EP:{e}" version="any"><Centroid version="any"><Location><Longitude>{lon}</Longitude><Latitude>{lat}</Latitude></Location></Centroid>'
                     f'<placeEquipments><{t} id="{e}" version="any" status="active"><Name>{nm}</Name><Description>{d}</Description></{t}></placeEquipments></EquipmentPlace>'
                     for e, t, nm, d, lon, lat in eqs)
        qs = ''.join(f'<Quay id="Q:{q}" version="any"><Name>{q}</Name><Description>Same as station</Description><Centroid version="any"><Location>'
                     f'<Longitude>2.0</Longitude><Latitude>48.0</Latitude></Location></Centroid></Quay>' for q in quays)
        body += (f'<StopPlace id="FR:1:LMO:{guid}:LOC" version="any"><Name>{name}</Name><Centroid version="any"><Location><Longitude>2.0</Longitude><Latitude>48.0</Latitude>'
                 f'</Location></Centroid><AccessibilityAssessment id="A" version="any"><MobilityImpairedAccess>partial</MobilityImpairedAccess><limitations>'
                 f'<AccessibilityLimitation version="any"><WheelchairAccess>true</WheelchairAccess><StepFreeAccess>true</StepFreeAccess></AccessibilityLimitation>'
                 f'</limitations></AccessibilityAssessment>' + (f'<equipmentPlaces>{eq}</equipmentPlaces>' if eq else '') + (f'<quays>{qs}</quays>' if qs else '') + '</StopPlace>')
    return ('<?xml version="1.0" encoding="UTF-8"?><PublicationDelivery xmlns="http://www.netex.org.uk/netex"><PublicationTimestamp>2030-01-01T00:00:00Z</PublicationTimestamp>'
            f'<dataObjects><GeneralFrame id="F" version="1"><members>{body}</members></GeneralFrame></dataObjects></PublicationDelivery>')


def cube_page(bid, size, translate):
    s = size * 1000
    V = [[0, 0, 0], [s, 0, 0], [s, s, 0], [0, s, 0], [0, 0, s], [s, 0, s], [s, s, s], [0, s, s]]
    faces = [[[0, 3, 2, 1]], [[4, 5, 6, 7]], [[0, 1, 5, 4]], [[1, 2, 6, 5]], [[2, 3, 7, 6]], [[3, 0, 4, 7]]]
    geom = {'type': 'Solid', 'lod': '2.2', 'boundaries': [faces], 'semantics': {
        'surfaces': [{'type': 'GroundSurface'}, {'type': 'RoofSurface', 'b3_hellingshoek': 20.0, 'b3_azimut': 135.0}, {'type': 'WallSurface'}], 'values': [[0, 1, 2, 2, 2, 2]]}}
    g12 = dict(geom, lod='1.2')
    feat = {'type': 'CityJSONFeature', 'id': bid, 'vertices': V, 'CityObjects': {
        bid: {'type': 'Building', 'attributes': {'b3_h_nok': None, 'b3_n_nok': 0, 'b3_dak_type': 'horizontal', 'b3_h_dak_min': 3.0, 'b3_h_dak_max': 3.0,
                                                 'oorspronkelijkbouwjaar': 1931, 'tijdstipregistratie': '2031-02-05T10:00:00Z', 'b3_opp_dak_plat': size * size,
                                                 'b3_opp_dak_schuin': 0}, 'children': [bid + '-0']},
        bid + '-0': {'type': 'BuildingPart', 'parents': [bid], 'geometry': [g12, geom]}}}
    return feat


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    st_old = [('Alpha', G[0], [(E[0], 'LiftEquipment', 'LIFT 1', 'Voies 1 et 2', 2.0001, 48.0), (E[1], 'LiftEquipment', 'LIFT 2', 'Voies 3', 2.0, 48.0002)], ['Voie 1', 'Voie 3']),
              ('Beta', G[1], [(E[2], 'EscalatorEquipment', 'ESC 9', 'Hall', 2.0, 48.0)], []), ('Gamma', G[2], [], [])]
    st_new = [('Alpha', G[0], [(E[0], 'LiftEquipment', 'LIFT 1', 'Voies 1 et 2', 2.0001, 48.0), (E[1], 'LiftEquipment', 'LIFT 2', 'Voies 3', 2.0, 48.0002),
                               (E[3], 'LiftEquipment', 'LIFT 3', 'Voies 1', 2.0, 48.0), (E[4], 'LiftEquipment', 'LIFT 4', 'Voies 1', 2.0, 48.0)], ['Voie 1', 'Voie 3']),
              ('Beta', G[1], [], []), ('Gamma', G[2], [], []), ('Delta', G[3], [], [])]
    (src / 'SRC_n1__NeTEx_20300101.xml').write_text(netex(st_old), encoding='utf-8')
    (src / 'SRC_n2__NeTEx_20300115.xml').write_text(netex(st_new), encoding='utf-8')
    (src / 'SRC_st__stations.csv').write_text('Nom_Gare;Code_UIC;Id_Gare\n' + ''.join(f'{n};{i};{g}\n' for i, (n, g) in enumerate([('Alpha', G[0]), ('Beta', G[1]), ('Gamma', G[2])])), encoding='utf-8')
    (src / 'SRC_es__status.csv').write_text('Id_Gare;Id_equipement;Nom de l\'équipement;Localisation;Etat de fonctionnement\n'
                                            + ''.join(f'{G[0]};{e};x;y;{s}\n' for e, s in [(E[0], 'OK'), (E[1], 'KO'), (E[3], 'OK'), (E[4], 'OK')]), encoding='utf-8')
    (src / 'SRC_sm__meta.json').write_text(json.dumps({'fields': [{'label': 'Etat de fonctionnement'}], 'metas': {'default': {
        'description': '<p>Etat : OK : fonctionnel, KO : non fonctionnel , Inconnu : état inconnu</p><ul><li>n\'est pas contractuel</li></ul>', 'data_processed': '2030-01-02T00:00:00'}}}),
        encoding='utf-8')
    (src / 'SRC_sh__hours.csv').write_text('UIC;Gare;Jour de la semaine;Horaire en jour normal;Horaire en jour férié\n1;Alpha;Lundi;08:00-20:00;06:00-21:30\n1;Alpha;Dimanche;22:00-02:00;09:00-10:00\n',
                                           encoding='utf-8')
    pa = {'type': 'FeatureCollection', 'numberMatched': 9, 'numberReturned': 4, 'links': [{'rel': 'next', 'href': 'next-a'}],
          'metadata': {'type': 'CityJSON', 'version': '2.0', 'transform': {'scale': [0.001] * 3, 'translate': [100.0, 200.0, 0.0]}}, 'features': [cube_page('B1', 2, 0), cube_page('B2', 3, 0)]}
    pb = {'type': 'FeatureCollection', 'numberMatched': 7, 'numberReturned': 5, 'links': [{'rel': 'next', 'href': 'next-b'}],
          'metadata': {'type': 'CityJSON', 'version': '2.0', 'transform': {'scale': [0.001] * 3, 'translate': [500.0, 600.0, 0.0]}}, 'features': [cube_page('B2', 3, 0)]}
    (src / 'SRC_pa__page_a.json').write_text(json.dumps(pa), encoding='utf-8')
    (src / 'SRC_pb__page_b.json').write_text(json.dumps(pb), encoding='utf-8')

    def feed(path, agency, stops, routes, trips):
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('agency.txt', f'agency_id,agency_name\n{agency},{agency} BUS\n')
            z.writestr('calendar.txt', 'service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS,1,1,1,1,1,1,1,20300301,20300301\n')
            z.writestr('stops.txt', 'stop_id,stop_name,stop_lat,stop_lon\n' + ''.join(f'{i},{n},{la},{lo}\n' for i, n, la, lo in stops))
            z.writestr('routes.txt', 'route_id,agency_id,route_short_name\n' + ''.join(f'{r},{agency},{r}\n' for r in routes))
            z.writestr('trips.txt', 'route_id,service_id,trip_id\n' + ''.join(f'{r},S,{t}\n' for t, r, _ in trips))
            z.writestr('stop_times.txt', 'trip_id,arrival_time,departure_time,stop_id,stop_sequence,pickup_type,drop_off_type\n'
                       + ''.join(f'{t},{a},{a},{s},{k},0,0\n' for t, _, sts in trips for k, (s, a) in enumerate(sts, 1)))
    feed(src / 'SRC_ga__feed_a.zip', 'AA', [('H1', 'HUB ONE', 1, 1), ('H1R', 'HUB ONE', 1, 1), ('M1', 'MID TOWN', 2, 2), ('P1', 'PORT', 3, 3), ('X1', 'AIRPORT2', 4, 4)],
         ['R1', 'R2'], [('a1', 'R1', [('H1', '07:00:00'), ('M1', '07:40:00')]), ('a2', 'R2', [('H1R', '07:00:00'), ('M1', '07:35:00')]),
                        ('a3', 'R1', [('M1', '07:45:00'), ('X1', '08:05:00')]), ('a4', 'R1', [('M1', '07:50:00'), ('X1', '08:20:00')])])
    feed(src / 'SRC_gb__feed_b.zip', 'BB', [('P1', 'PORT', 3, 3), ('H2', 'HUB1', 1, 1)], ['R9'], [('b1', 'R9', [('P1', '06:00:00'), ('H2', '06:50:00')])])
    (src / 'SRC_cg__certs.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {'Name': 'Hall'}, 'geometry': None}] * 3}),
                                               encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    nx, cj = ['SRC_n2', 'SRC_es', 'SRC_sm'], ['SRC_pa', 'SRC_pb']
    gt = ['SRC_ga', 'SRC_gb']
    ctx_route = '1 March 2030, UTC. At most two bus legs: PORT → HUB ONE/HUB1 → MID TOWN. Allow at least five minutes between arrival and onward departure.'
    ctx_air = '1 March 2030, UTC. At most two bus legs: HUB ONE/HUB1 → MID TOWN → AIRPORT2. Allow at least eight minutes between interchange arrival and departure.'
    qs = [('s-match', 'Is the station CSV a one-to-one copy of the XML StopPlaces? Match by station GUID and say how many are shared and on only one side.', '', ['SRC_st', 'SRC_n2']),
          ('s-status', 'Alpha\'s "LIFT 2" is marked active in the XML. Is that enough to recommend it as a working lift?', '', nx),
          ('s-diff', 'How many equipment IDs were added, how many disappeared, and what is the net change?', '', ['SRC_n1', 'SRC_n2']),
          ('s-route', 'Alpha\'s WheelchairAccess flag is true. Can we promise an end-to-end step-free route to each quay?', '', ['SRC_n2', 'SRC_es']),
          ('s-hours', 'Alpha opens earlier on a listed holiday Monday. Does that mean it is open longer? Compare the interval lengths.', '', ['SRC_sh']),
          ('c-count', 'How many different buildings did we download across these two pages? The counters disagree.', '', cj),
          ('c-vol', 'Using the complete closed LoD 2.2 solid, what enclosed volume do the decoded coordinates give?', 'Focus building: B2.', cj),
          ('c-red', 'How much smaller is the focus building\'s LoD 2.2 mesh volume than its LoD 1.2 mesh volume?', 'Focus building: B1.', cj),
          ('c-roof', 'For the focus property, how much roof surface is in the detailed mesh? Does it agree with the flat and sloping roof-area attributes?', 'Focus building: B2.', cj),
          ('g-stops', 'My stop count is 7 after concatenating the files. How many different stop IDs, and is it the number of physical bus stops?', '1 March 2030.', gt),
          ('g-dates', 'All seven weekday flags are on. Can I use these timetables tomorrow as well?', '1 March 2030.', gt),
          ('g-early', 'I can leave PORT at 05:50. What is my earliest arrival at MID TOWN?', ctx_route, gt),
          ('g-conn', 'There is an R9 reaching HUB1 at 06:50 and an R2 leaving at 07:00, but no. Can I use that connection?', ctx_route.replace('five', 'fifteen'), gt),
          ('g-late', 'Suppose only the 07:00 R1 reaches MID TOWN five minutes late. Can I still reach AIRPORT2 by 08:30, and which connection should I use?', ctx_air, gt),
          ('n-map', 'Can we locate these buildings on a map from the GeoJSON file?', '', ['SRC_cg'])]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, ctx, s in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps(s)])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        data = build(tmp)
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        text, facts, fams = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            fams[q.qid] = fam
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            text[q.qid] = core.draft_answer(facts[q.qid])
        check('families_detected_by_structure', fams['s-match'] is fam_sncf and fams['c-vol'] is fam_cityjson and fams['g-early'] is fam_gtfs and fams['n-map'] is fam_nullgeo)
        check('guid_match', '3 GUIDs are shared, 1 occur only in the XML and 0 only in the CSV' in text['s-match'] and 'Delta' in text['s-match'])
        check('status_from_csv_not_xml', text['s-status'].startswith('No') and 'as KO' in text['s-status'] and 'every one of the 4 equipment items' in text['s-status'])
        check('edition_diff', '2 equipment IDs were added and 1 disappeared, so the net change is +1' in text['s-diff'])
        check('route_lifts_and_quays', 'marks 1 of the station\'s 4 lifts as not OK' in text['s-route'] and 'For Voie 3, the only lift' in text['s-route'])
        check('opening_lengths', 'a difference of 210 minutes' in text['s-hours'] and '12.00 hours' in text['s-hours'] and '15.50 hours' in text['s-hours']
              and text['s-hours'].startswith('Yes'))
        check('distinct_buildings_across_pages', 'We downloaded 2 different buildings' in text['c-count'] and 'numberMatched=9' in text['c-count'])
        check('cube_volume_decoded_per_page', 'enclose 27.0 m³' in text['c-vol'])
        check('same_volume_reduction_zero', '0.0 m³ smaller' in text['c-red'] and '0.0%' in text['c-red'])
        check('roof_area_vs_attributes', '9.0 m² of roof surface' in text['c-roof'] and 'Yes: it agrees' in text['c-roof'])
        check('stop_ids_and_locations', '7 concatenated rows represent 6 different stop IDs' in text['g-stops'] and '1 stop IDs appear in both archives' in text['g-stops'])
        check('calendar_one_day', text['g-dates'].startswith('No') and 'valid only for 1 March 2030' in text['g-dates'])
        check('two_leg_search_uses_name_group', 'earliest scheduled arrival is 07:35' in text['g-early'] and 'R9' in text['g-early'] and 'R2' in text['g-early'])
        check('transfer_rule_from_context', text['g-conn'].startswith('No') and 'only 10 minutes later' in text['g-conn'] and 'at least 15 minutes' in text['g-conn'])
        check('delay_breaks_connection', 'arriving at 08:20' in text['g-late'] and 'connection is lost' not in text['g-late'] or 'arriving at 08:05' in text['g-late'])
        check('null_geometry', '3 features and 0 usable geometries' in text['n-map'])
        check('every_fact_names_a_source_and_locator', all(f.sid and f.locator for fs in facts.values() for f in fs))
        check('drafts_pass_their_own_checks', all(core.check_answer(text[k], by[k], facts[k])['ok'] for k in text if facts[k]))
        blk = core.render_block('x', 'Answer.', [core.Fact('A ' * 200, 'SRC_x', 'here')])
        check('evidence_shortened_on_demand', len(core.shorten_evidence(blk, 60)) < 120 < len(blk) and '| here |' in core.shorten_evidence(blk, 60))
        old = core.SIZE_BUDGET
        core.SIZE_BUDGET = 1
        try:
            code_ = run.main(['--data', str(data), '--out-dir', str(tmp / 'out'), '--no-model'])
        finally:
            core.SIZE_BUDGET = old
        summ = json.loads((tmp / 'out' / 'summary.json').read_text(encoding='utf-8'))
        out = (tmp / 'out' / 'candidate_facts.md').read_text(encoding='utf-8')
        check('runner_passes_and_size_guard_applies', code_ == 0 and summ['answered'] == 15 and all(len(l.split(' | ', 2)[2]) <= 64 for l in out.splitlines() if l.startswith('- SRC')))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
